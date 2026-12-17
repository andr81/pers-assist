"""Read the decompressed Delphi payload of a MyTestXPro 11.0 quiz."""

import argparse
import json
import struct
from pathlib import Path


TYPES = {
    1: "single", 2: "multiple", 3: "true_false", 4: "order", 5: "matching",
    6: "number", 7: "text", 8: "image_point", 9: "letters", 10: "fill_blank",
}
CHOICE_SLOTS = 10
RVF_PREFIX = "-8 ".encode("utf-16le")


class FormatError(ValueError):
    pass


class Reader:
    def __init__(self, data, offset=0):
        self.data = data
        self.offset = offset

    def take(self, size):
        end = self.offset + size
        if size < 0 or end > len(self.data):
            raise FormatError(f"truncated field at {self.offset:#x} ({size} bytes)")
        value = self.data[self.offset:end]
        self.offset = end
        return value

    def read(self, fmt):
        codec = struct.Struct("<" + fmt)
        return codec.unpack(self.take(codec.size))

    def bounded_count(self, fmt, maximum):
        (value,) = self.read(fmt)
        if not 0 <= value <= maximum:
            raise FormatError(f"invalid count {value} at {self.offset:#x}")
        return value

    def string(self):
        (units,) = self.read("I")
        offset = self.offset
        try:
            return self.take(2 * units).decode("utf-16le")
        except UnicodeDecodeError as error:
            raise FormatError(f"invalid UTF-16 at {offset:#x}") from error

    def rvf(self):
        offset = self.offset
        value = self.string()
        if value and not value.startswith("-8 "):
            raise FormatError(f"expected RVF at {offset:#x}")
        return value


def read_group_header(reader):
    name = reader.string()
    description = reader.rvf()
    auxiliary = reader.string()
    count, draw, identifier, flag = reader.read("IiiB")
    if not name or not name.isprintable() or count > 10000 or not -1 <= draw <= count or flag > 1:
        raise FormatError(f"unrecognized group header at {reader.offset:#x}")
    return {
        "name": name, "description_rvf": description, "auxiliary": auxiliary,
        "id": identifier, "stored_count": count, "selection_raw": draw, "flag": flag,
    }


def read_header(reader):
    (declared_length,) = reader.read("I")
    if declared_length != len(reader.data) - 4:
        raise FormatError("payload length does not match the leading uint32")
    uid = reader.string()
    reader.take(16)  # Two Delphi TDateTime values.
    title, author = (reader.string() for _ in range(2))
    reader.string()  # Author contact address does not affect the quiz.
    description, instructions, notes = (reader.rvf() for _ in range(3))
    settings_start = reader.offset

    # Versions 11.0.0.40 through 11.0.0.55 place the grade table after
    # variable-length settings, including optional password hash strings.
    matches = []
    for offset in range(settings_start + 65, min(settings_start + 512, len(reader.data) - 4)):
        candidate = Reader(reader.data, offset)
        try:
            count = candidate.bounded_count("I", 20)
            if count == 0:
                continue
            grades = []
            previous_threshold = -1
            for expected_mark in range(1, count + 1):
                mark, threshold = candidate.read("II")
                label = candidate.string()
                if mark != expected_mark or threshold < previous_threshold or (label and not label.isprintable()):
                    raise FormatError("inconsistent grade table")
                grades.append({"mark": mark, "threshold": threshold, "label": label})
                previous_threshold = threshold

            for delta in (31, 33):
                groups = Reader(reader.data, candidate.offset + delta)
                try:
                    group_count = groups.bounded_count("I", 1000)
                    first_group = Reader(reader.data, groups.offset)
                    if group_count and read_group_header(first_group)["stored_count"]:
                        matches.append((grades, group_count, groups.offset))
                except FormatError:
                    continue
        except FormatError:
            continue

    if len(matches) != 1:
        raise FormatError(f"could not locate a unique grade/group table ({len(matches)} candidates)")
    grades, group_count, reader.offset = matches[0]
    (time_limit,) = struct.unpack_from("<I", reader.data, settings_start + 26)
    settings = {
        "uid": uid, "author": author, "description_rvf": description,
        "instructions_rvf": instructions, "notes_rvf": notes,
        "time_limit_seconds": time_limit, "grades": grades,
    }
    return title, settings, group_count


def read_choices(reader, type_id, extra):
    slots = [reader.rvf() for _ in range(CHOICE_SLOTS)]
    key = reader.read(f"{CHOICE_SLOTS}i")
    answers = []
    for index, (rvf, value) in enumerate(zip(slots, key), start=1):
        if not rvf:
            continue
        answer = {"rvf": rvf, "slot": index}
        if type_id in (1, 2, 3):
            answer["correct"] = value == 1
        elif type_id == 4:
            answer["order"] = value if value > 0 else None
        else:
            answer["pair"] = value if value > 0 else None
        answers.append(answer)
    if type_id == 5:
        extra["right_options"] = [reader.rvf() for _ in range(CHOICE_SLOTS)]
    return answers


def read_input(reader, type_id):
    count = reader.bounded_count("B", 100)
    answers = []
    for _ in range(count):
        field = reader.string()
        if type_id == 6:
            value, tolerance = reader.read("dd")
            answers.append({"label": field, "value": value, "tolerance": tolerance})
        else:
            raw_value = reader.string()
            flags = list(reader.read("BB"))
            answers.append({"label": field, "value": raw_value, "flags": flags})
    return answers


def read_question(reader):
    offset = reader.offset
    (type_id,) = reader.read("B")
    if type_id not in TYPES:
        raise FormatError(f"unknown type {type_id} at {offset:#x}")
    label = reader.string()
    rvf_offset = reader.offset
    question = reader.rvf()
    strings = [reader.string() for _ in range(6)]
    metadata = reader.take(14)
    extra = {"offset": offset, "rvf_offset": rvf_offset, "type_id": type_id, "label": label}
    if type_id == 10 and reader.data[reader.offset + 4:reader.offset + 10] == RVF_PREFIX:
        # A demo with a rich object in the prompt embeds a second RVF here.
        extra["auxiliary_rvf"] = reader.rvf()
        metadata += reader.take(3)
    else:
        metadata += reader.take(7)
    if any(strings[:4]):
        extra["additional_rvf_fields"] = strings[:4]
    if strings[4]:
        extra["image_resource"] = strings[4]
    if strings[5]:
        extra["other_resource"] = strings[5]
    extra["metadata_hex"] = metadata.hex()

    answers = []
    if type_id <= 5:
        answers = read_choices(reader, type_id, extra)
        trailer_size = 5
    elif type_id in (6, 7):
        answers = read_input(reader, type_id)
        trailer_size = 6
    elif type_id == 8:
        count = reader.bounded_count("I", 100)
        polygons = []
        for _ in range(count):
            vertices = reader.bounded_count("I", 10000)
            polygons.append([reader.read("ii") for _ in range(vertices)])
        extra["polygons"] = polygons
        trailer_size = 5
    elif type_id == 9:
        answers = [{"value": reader.string()}]
        trailer_size = 5
    else:
        extra["rvf_with_blanks"] = reader.rvf()
        trailer_size = 6

    extra["trailer_hex"] = reader.take(trailer_size).hex()
    return {"type": TYPES[type_id], "rvf_question": question, "answers": answers, "extra": extra}


def parse_mtx(data):
    reader = Reader(data)
    title, settings, group_count = read_header(reader)
    groups = []
    for _ in range(group_count):
        group = read_group_header(reader)
        try:
            group["questions"] = [read_question(reader) for _ in range(group["stored_count"])]
        except FormatError as error:
            raise FormatError(f"group {group['name']!r}: {error}") from error
        groups.append(group)

    settings["stored_question_count"] = sum(group["stored_count"] for group in groups)
    settings["selection_count"] = sum(
        group["stored_count"] if group["selection_raw"] == -1 else group["selection_raw"]
        for group in groups
    )
    settings["trailing_data_offset"] = reader.offset
    return {"title": title, "settings": settings, "groups": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        result = parse_mtx(args.payload.read_bytes())
        rendered = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
