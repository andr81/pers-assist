"""Build the static IPSC quiz site from MyTestXPro one-file EXE tests.

    python3 -I extract/build.py --train test_uchebny.2019.exe [--exam test_exam1.2019.exe \
        --exam-path <secret>] --out site

EXE -> RCData/TEST (outer XOR) -> MTX (inner XOR + zlib) -> Delphi payload ->
parse_mtx (records) -> rvf2html (texts) -> site/{index.html, data/, <secret>/, img/}.
"""
import argparse
import hashlib
import html
import json
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from parse_mtx import parse_mtx  # noqa: E402
from rvf2html import rvf_to_html, rvf_to_text  # noqa: E402

MTX_MAGIC = b'MyTestX\0\0\0'


def resource(exe, rtype=10, name='TEST'):
    d = exe
    pe = struct.unpack_from('<I', d, 0x3C)[0]
    nsec = struct.unpack_from('<H', d, pe + 6)[0]
    opt = struct.unpack_from('<H', d, pe + 20)[0]
    sec = pe + 24 + opt
    for i in range(nsec):
        if d[sec + i * 40:sec + i * 40 + 8].rstrip(b'\0') == b'.rsrc':
            va, raw = struct.unpack_from('<I', d, sec + i * 40 + 12)[0], struct.unpack_from('<I', d, sec + i * 40 + 20)[0]
            break
    else:
        raise ValueError('no .rsrc')

    def nm(o):
        n = struct.unpack_from('<H', d, raw + o)[0]
        return d[raw + o + 2:raw + o + 2 + 2 * n].decode('utf-16le')

    def entries(o):
        nn, ni = struct.unpack_from('<HH', d, raw + o + 12)
        for k in range(nn + ni):
            n, t = struct.unpack_from('<II', d, raw + o + 16 + k * 8)
            yield (nm(n & 0x7FFFFFFF) if n & 0x80000000 else n), t

    for key, t in entries(0):
        if key != rtype:
            continue
        for key2, t2 in entries(t & 0x7FFFFFFF):
            if key2 != name:
                continue
            for _lang, t3 in entries(t2 & 0x7FFFFFFF):
                rva, size = struct.unpack_from('<II', d, raw + t3)
                off = rva - va + raw
                return d[off:off + size]
    raise ValueError('RCData TEST not found')


def xor_feedback(data, state, a, b):
    out = bytearray(len(data))
    for i, c in enumerate(data):
        p = c ^ state
        out[i] = p
        state = ((state + p) * a + b) & 0xFF
    return bytes(out)


def exe_to_payload(path):
    blob = resource(Path(path).read_bytes())
    mtx = None
    seed = blob[0] ^ MTX_MAGIC[0]  # outer key differs per file; recover it from the known MTX magic
    for a in range(256):
        for b in range(256):
            if xor_feedback(blob[:10], seed, a, b) == MTX_MAGIC:
                mtx = xor_feedback(blob, seed, a, b)
                break
        if mtx:
            break
    if not mtx:
        raise ValueError('outer key not found')
    inner = xor_feedback(mtx[24:], mtx[24], 0xD0, 0x1D)
    z = inner.find(b'\x78\x01')
    return zlib.decompress(inner[z:])


def image_store(payload):
    pat = re.compile(rb'((?:[0-9A-F-]\x00){36}\.\x00(?:[a-z]\x00){3})')
    store = {}
    for m in pat.finditer(payload):
        size = struct.unpack_from('<I', payload, m.end())[0]
        body = payload[m.end() + 4:m.end() + 4 + size]
        if size and body[:3] == b'\xff\xd8\xff':
            store[m.group(1).decode('utf-16le')] = body
    return store


def strip_p(h):
    return re.sub(r'</?p>', ' ', h).strip()


def convert(data, img_url):
    groups, questions = [], []
    for gi, g in enumerate(data['groups']):
        gid = f'g{gi + 1}'
        groups.append({'id': gid, 'name': g['name'], 'pick': None if g['selection_raw'] < 0 else g['selection_raw']})
        for q in g['questions']:
            qhtml, _ = rvf_to_html(q['rvf_question'])
            item = {
                'id': hashlib.md5(json.dumps([q['rvf_question'], q['answers'], q['extra'].get('rvf_with_blanks'),
                                              q['extra'].get('image_resource'), q['extra'].get('polygons')],
                                             ensure_ascii=False).encode()).hexdigest()[:10],
                'group': gid, 'html': qhtml, 'text': rvf_to_text(q['rvf_question']),
            }
            img = q['extra'].get('image_resource')
            t = q['type']
            if img and t != 'image_point':
                item['images'] = [img_url(img)]
            if t in ('single', 'multiple', 'true_false'):
                item['type'] = {'single': 'single', 'multiple': 'multi', 'true_false': 'truefalse'}[t]
                item['answers'] = [{'html': rvf_to_html(a['rvf'])[0], 'correct': bool(a['correct'])} for a in q['answers']]
            elif t == 'order':
                item['type'] = 'order'
                item['answers'] = [{'html': rvf_to_html(a['rvf'])[0], 'order': a['order']} for a in q['answers']]
            elif t == 'matching':
                item['type'] = 'match'
                right = q['extra']['right_options']
                slots = [i for i, r in enumerate(right, start=1) if r]
                item['options'] = [rvf_to_text(right[i - 1]) for i in slots]
                item['answers'] = [{'html': rvf_to_html(a['rvf'])[0], 'pair': slots.index(a['pair'])} for a in q['answers']]
            elif t == 'text':
                item['type'] = 'text'
                item['accept'] = [x.strip() for x in q['answers'][0]['value'].splitlines() if x.strip()]
            elif t == 'number':
                item['type'] = 'number'
                a = q['answers'][0]
                item['accept'] = [a['value']]
                item['tolerance'] = a['tolerance']
            elif t == 'fill_blank':
                item['type'] = 'fill'
                bh, blanks = rvf_to_html(q['extra']['rvf_with_blanks'])
                item['html'] = qhtml + bh
                item['blanks'] = blanks
                item['text'] = (item['text'] + ' ' + rvf_to_text(q['extra']['rvf_with_blanks'])).strip()
            elif t == 'image_point':
                item['type'] = 'point'
                item['img'] = img_url(img)
                item['polygons'] = q['extra']['polygons']
            else:
                raise ValueError(f'unsupported type {t}')
            for k in ('html', 'text'):  # the desktop app showed pictures top-right; here they sit under the question
                item[k] = re.sub(r'([Кк]артинка) справа вверху', r'\1 под вопросом', item[k])
            if not item['text']:
                item['text'] = re.sub(r'<[^>]+>', ' ', item['html']).strip()
            questions.append(item)
    ids = [q['id'] for q in questions]
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate question ids')
    for q in questions:
        if q['type'] == 'fill' and not q['blanks']:
            raise ValueError(f"fill question {q['id']} has no blanks")
    st = data['settings']
    pass_pct = next((g['threshold'] for g in st['grades'] if g['label'].lower().startswith('зач')), None)
    return {
        'id': st['uid'],
        'title': 'Тест по правилам IPSC · Пистолет',
        'subtitle': 'Версия 1.2019 · 309 вопросов',
        'credit': 'Тест БФПС (Региональный директорат IPSC в Беларуси). Составитель Е. А. Ловцов, редактор Э. Ч. Наркевич. '
                  'Веб-версия сделана из учебной программы MyTestXPro для подготовки курсантов.',
        'settings': {'count': st['selection_count'], 'time': st['time_limit_seconds'], 'passPercent': pass_pct},
        'groups': groups, 'questions': questions,
    }


def md_inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = re.sub(r'`(.+?)`', r'<code>\1</code>', s)
    s = re.sub(r'\[(.+?)\]\((.+?)\)', r'<a href="\2">\1</a>', s)
    return re.sub(r'(?<!")(https?://[^\s<)]+[^\s<).,])', r'<a href="\1">\1</a>', s)


def md_to_html(text):
    """Tiny Markdown subset used by cheatsheet.md: #/## headings, **bold** lines, - and 1. lists, paragraphs."""
    out, lst = [], None
    for line in text.splitlines():
        m = re.match(r'(\d+\.|-) (.*)', line)
        kind = ('ol' if m.group(1)[0].isdigit() else 'ul') if m else None
        if lst and kind != lst:
            out.append(f'</{lst}>')
            lst = None
        if m:
            if not lst:
                out.append(f'<{kind}>')
                lst = kind
            out.append(f'<li>{md_inline(m.group(2))}</li>')
        elif line.startswith('## '):
            out.append(f'<h2>{md_inline(line[3:])}</h2>')
        elif line.startswith('# '):
            out.append(f'<h1>{md_inline(line[2:])}</h1>')
        elif re.fullmatch(r'\*\*[^*]+\*\*', line.strip()):
            out.append(f'<h3>{md_inline(line.strip()[2:-2])}</h3>')
        elif line.strip():
            out.append(f'<p>{md_inline(line)}</p>')
    if lst:
        out.append(f'</{lst}>')
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--train', required=True)
    ap.add_argument('--exam', help='exam exe; omit to build without the exam page')
    ap.add_argument('--exam-path')
    ap.add_argument('--out', default='site')
    ap.add_argument('--web', default=str(HERE.parent / 'web'))
    args = ap.parse_args()
    if args.exam and not args.exam_path:
        ap.error('--exam needs --exam-path')
    out, web = Path(args.out), Path(args.web)
    if out.exists():
        shutil.rmtree(out)
    (out / 'img').mkdir(parents=True)
    (out / 'data').mkdir()
    tmpl = (web / 'index.html').read_text()
    shutil.copy(web / 'robots.txt', out / 'robots.txt')
    cs = md_to_html((web / 'cheatsheet.md').read_text())
    (out / 'cheatsheet.html').write_text((web / 'cheatsheet.html').read_text().replace('<!--CONTENT-->', cs))
    used = {}
    # relative image paths, so the site also works under a sub-path (GitHub Pages /<repo>/)
    prefix = {'train': 'img/', 'exam': '../img/'}
    kinds = [('train', args.train)] + ([('exam', args.exam)] if args.exam else [])

    for kind, exe in kinds:
        def img_url(name):
            used[name] = True
            return prefix[kind] + name

        payload = exe_to_payload(exe)
        data = parse_mtx(payload)
        test = convert(data, img_url)
        test['mode'] = kind
        test['short'] = 'Учебный' if kind == 'train' else 'Экзамен'
        if kind == 'exam':
            test['subtitle'] = 'Экзаменационный вариант · 30 вопросов · 20 минут'
        store = image_store(payload)
        for name in used:
            if not (out / 'img' / name).exists():
                (out / 'img' / name).write_bytes(store[name])
                # recompress for phones, keep pixel size (image-point polygons use it)
                subprocess.run(['sips', '-s', 'formatOptions', '72', str(out / 'img' / name)], capture_output=True)
        db = {'tests': [test]}
        if kind == 'train':
            (out / 'data' / 'questions.json').write_text(json.dumps(db, ensure_ascii=False, separators=(',', ':')))
            (out / 'index.html').write_text(tmpl.replace(
                '<meta name="data" content="data/questions.json">',
                '<meta name="data" content="data/questions.json">\n<meta name="cheatsheet" content="cheatsheet.html">'))
        else:
            (out / args.exam_path).mkdir()
            (out / args.exam_path / 'questions.json').write_text(json.dumps(db, ensure_ascii=False, separators=(',', ':')))
            page = tmpl.replace('content="data/questions.json"', 'content="questions.json"')
            page = page.replace('<title>Тест по правилам IPSC</title>', '<title>Экзамен по правилам IPSC</title>')
            (out / args.exam_path / 'index.html').write_text(page)
        print(kind, len(test['questions']), 'questions', test['settings'])
    print('images', len(used), sum(p.stat().st_size for p in (out / 'img').iterdir()) // 1024, 'KB')


if __name__ == '__main__':
    main()
