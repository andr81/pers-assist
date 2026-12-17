"""Convert text-mode RVF (TRichView) blocks from MyTestXPro into small HTML fragments.

Supported: text items with styles (bold/italic/underline/colour/background),
paragraph breaks, TEdit controls (fill-in-the-blank, correct value in Text),
embedded pictures (saved to files by the caller-supplied callback).
"""
import binascii
import html
import re

from dfm import parse_coll, parse_tpf0

DELPHI_COLORS = {
    'clBlack': '#000', 'clMaroon': '#800000', 'clGreen': '#008000', 'clOlive': '#808000',
    'clNavy': '#000080', 'clPurple': '#800080', 'clTeal': '#008080', 'clGray': '#808080',
    'clSilver': '#c0c0c0', 'clRed': '#e53935', 'clLime': '#2e7d32', 'clYellow': '#fff176',
    'clBlue': '#1e66f5', 'clFuchsia': '#c2185b', 'clAqua': '#00acc1', 'clWhite': '#fff',
}

HEADER = re.compile(r'(-?\d+) (-?\d+) (-?\d+) (-?\d+) (-?\d+) (-?\d+)(.*)')


def color(v):
    if v is None or v in ('clNone', 'clWindowText', 'clWindow', 'clDefault'):
        return None
    if isinstance(v, int):
        if v < 0:
            return None
        r, g, b = v & 255, (v >> 8) & 255, (v >> 16) & 255
        return f'#{r:02x}{g:02x}{b:02x}'
    return DELPHI_COLORS.get(v)


def parse_blocks(s):
    lines = s.split('\r\n')
    items, text_styles = [], []
    i = 0
    while i < len(lines):
        m = HEADER.fullmatch(lines[i])
        if not m:
            i += 1
            continue
        h = [int(x) for x in m.groups()[:6]]
        cnt = h[1]
        data = lines[i + 1:i + 1 + cnt]
        if h[0] == -9 and m.group(7).strip() == '1' and len(data) >= 2:
            try:
                text_styles = parse_coll(data[1])
            except Exception:
                text_styles = []
        items.append((h, data, m.group(7)))
        i += 1 + cnt
    return items, text_styles


def unhex_utf16(x):
    try:
        return binascii.unhexlify(x).decode('utf-16le')
    except Exception:
        return None


def style_attrs(st):
    css, tags = [], []
    fs = st.get('Style') or set()
    if 'fsBold' in fs:
        tags.append('b')
    if 'fsItalic' in fs:
        tags.append('i')
    if 'fsUnderline' in fs:
        tags.append('u')
    c = color(st.get('Color'))
    if c and c not in ('#000', '#000000'):
        css.append(f'color:{c}')
    bc = color(st.get('BackColor'))
    if bc and bc not in ('#fff', '#ffffff'):
        css.append(f'background:{bc}')
    return tags, css


def rvf_to_html(s, save_picture=None):
    """Return (html, blanks) where blanks = [correct text of each TEdit in order]."""
    items, styles = parse_blocks(s)
    paras, cur, blanks = [], [], []

    def flush():
        if cur:
            paras.append(''.join(cur))
            cur.clear()

    for h, data, rest in items:
        st_no, _cnt, para = h[0], h[1], h[2]
        if st_no == -9:
            continue
        if para != -1:
            flush()
        if st_no >= 0:
            text = ''.join(t for t in (unhex_utf16(x) for x in data) if t is not None)
            if not text:
                continue
            frag = html.escape(text).replace('\n', '<br>')
            st = styles[st_no] if st_no < len(styles) else {}
            tags, css = style_attrs(st)
            for t in tags:
                frag = f'<{t}>{frag}</{t}>'
            if css:
                frag = f'<span style="{";".join(css)}">{frag}</span>'
            cur.append(frag)
        elif st_no == -5:  # control, MyTestX uses TEdit for blanks
            ctl = next((x for x in data if x.startswith('5450463')), None)
            if ctl:
                cls, _name, props = parse_tpf0(ctl)
                if cls == 'TEdit':
                    blanks.append(str(props.get('Text', '')).strip())
                    cur.append(f'<input class="blank" data-i="{len(blanks) - 1}" autocomplete="off">')
                elif cls == 'TComboBox':
                    opts = [str(x) for x in props.get('Items.Strings') or []]
                    text = str(props.get('Text', ''))
                    correct = opts.index(text) if text in opts else props.get('ItemIndex')
                    if not opts or not isinstance(correct, int) or not 0 <= correct < len(opts):
                        raise ValueError(f'TComboBox without a valid answer: {props}')
                    blanks.append({'options': opts, 'correct': correct})
                    options = ''.join(f'<option value="{k}">{html.escape(o)}</option>' for k, o in enumerate(opts))
                    cur.append(f'<select class="blank" data-i="{len(blanks) - 1}"><option value="">…</option>{options}</select>')
                else:
                    raise ValueError(f'unsupported control {cls}')
        elif st_no == -3:  # picture
            hexdata = next((x for x in data if re.fullmatch(r'[0-9A-F]{40,}', x)), None)
            cls = next((x for x in data if x.startswith('T')), '')
            if hexdata and save_picture:
                src = save_picture(bytes.fromhex(hexdata), cls)
                if src:
                    cur.append(f'<img src="{src}" alt="">')
        elif st_no in (-1, -2):  # break / separator
            cur.append('<br>')
    flush()
    paras = [p for p in paras if re.sub(r'<[^>]+>|\s|&nbsp;', '', p) or '<input' in p or '<img' in p]
    return ''.join(f'<p>{p}</p>' for p in paras), blanks


def rvf_to_text(s):
    h, _ = rvf_to_html(s)
    h = re.sub(r'<input[^>]*>', '___', h).replace('</p>', '\n')
    return html.unescape(re.sub(r'<[^>]+>', '', h)).strip()
