import math
import re
import statistics

import pymupdf

from . import pdf_scan
from .pdf_lines import join_justified, line_baseline

GENERIC_FONTS = {
    'sans': ('helv', 'hebo', 'heit', 'hebi'),
    'serif': ('tiro', 'tibo', 'tiit', 'tibi'),
    'mono': ('cour', 'cobo', 'coit', 'cobi'),
}
SUBSET_RE = re.compile(r'^[A-Z]{6}\+')
STYLE_RE = re.compile(r'[-,_ ]?(bold|black|heavy|semibold|demibold|italic|oblique|regular|roman|medium|book|mt|ps)+$', re.I)
BULLETS = set('\u2022\u25aa\u25e6\u25cf\u25cb\u25a0\u25a1\u2013-*\u00b7\u27a2\u2713\u2714\u25ba\u25b6\u27a4\u25c6\u25c7')
MARKUP_KINDS = ('highlight', 'underline', 'strikeout', 'squiggly')
FRAMED_ANNOTS = {'FreeText', 'Square', 'Circle', 'Text', 'Stamp', 'FileAttachment'}
SHAPE_ANNOTS = {'Square', 'Circle', 'Line', 'Ink', 'PolyLine', 'Polygon'}
FILLED_ANNOTS = {'Square', 'Circle', 'Polygon'}
COLORED_ANNOTS = SHAPE_ANNOTS | {'Highlight', 'Underline', 'StrikeOut', 'Squiggly'}
DRAWN_ANNOTS = {'Line': 'L', 'Ink': 'InkList', 'PolyLine': 'Vertices', 'Polygon': 'Vertices'}
MOVABLE_ANNOTS = FRAMED_ANNOTS | set(DRAWN_ANNOTS)
WIDGET_TYPES = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: 'text',
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: 'checkbox',
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: 'radio',
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: 'combo',
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: 'list',
}
KEEP_GRAPHICS = dict(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def hex_color(value):
    if isinstance(value, (list, tuple)):
        value = (round(value[0] * 255) << 16) + (round(value[1] * 255) << 8) + round(value[2] * 255)
    return f'#{int(value or 0) & 0xFFFFFF:06x}'


def rgb(value, default=(0, 0, 0)):
    if not value or not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        return default
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def rect_of(value):
    return pymupdf.Rect(*[float(v) for v in value[:4]])


def bare_name(name):
    return SUBSET_RE.sub('', name or '')


def family_of(name):
    return STYLE_RE.sub('', bare_name(name)).lower()


def style_of(name, flags=0):
    lower = bare_name(name).lower()
    bold = bool(flags & 16) or any(w in lower for w in ('bold', 'black', 'heavy', 'semibold', 'demibold'))
    italic = bool(flags & 2) or 'italic' in lower or 'oblique' in lower
    return bold, italic


def kind_of(name, flags=0):
    lower = bare_name(name).lower()
    if flags & 8 or any(w in lower for w in ('mono', 'courier', 'consol', 'code')):
        return 'mono'
    if 'sans' in lower:
        return 'sans'
    if flags & 4 or any(w in lower for w in ('times', 'serif', 'georgia', 'garamond', 'cambria', 'roman', 'book')) and 'sans' not in lower:
        return 'serif'
    return 'sans'


def prepare_page(page):
    if page.rotation:
        page.remove_rotation()


def page_fonts(page):
    return [(bare_name(basefont), xref, bool(SUBSET_RE.match(basefont))) for xref, _e, _t, basefont, *_ in page.get_fonts(full=True) if xref and basefont]


def font_key(name):
    return re.sub(r'(?<=.)regular$', '', re.sub(r'[^a-z0-9]', '', bare_name(name).lower()))


def font_lookup(fonts):
    lookup = {}
    for name, xref, _subset in fonts:
        lookup.setdefault(font_key(name), xref)
    return lookup


def is_bullet(spans):
    if len(spans) < 2:
        return False
    text = spans[0]['text'].strip()
    return len(text) == 1 and (0xF000 <= ord(text) <= 0xF0FF or text in BULLETS)


def line_break_after(line, next_line, right):
    text = ''.join(s['text'] for s in line['spans']).rstrip()
    if not next_line or not text or next_line['bullet'] or all(kind_of(s['font'], s['flags']) == 'mono' for s in line['spans']):
        return True
    first = next(iter(''.join(s['text'] for s in next_line['spans']).split()), '')
    size = max(s['size'] for s in next_line['spans'])
    return right - line['bbox'][2] > len(first) * size * 0.55 + size * 0.5


def guess_align(lines, bbox, page_width):
    if len(lines) < 2:
        centered = abs((bbox.x0 + bbox.x1) / 2 - page_width / 2) < page_width * 0.03
        if centered and bbox.width < page_width * 0.85:
            return 'center'
        return 'right' if page_width - bbox.x1 < bbox.x0 * 0.5 else 'left'
    if any(l.get('justified') for l in lines):
        return 'justify'
    lefts = [l['bbox'][0] - bbox.x0 for l in lines]
    rights = [bbox.x1 - l['bbox'][2] for l in lines]
    if max(lefts) < 2:
        return 'justify' if len(lines) > 2 and max(rights[:-1]) < 2 else 'left'
    if max(rights) < 2:
        return 'right'
    if all(abs(a - b) < 3 for a, b in zip(lefts, rights)):
        return 'center'
    return 'left'


def annot_frame(annot):
    return annot.rect if annot.type[1] in FRAMED_ANNOTS else annot.bounds


def collapse_tracking(span):
    chars = span['chars']
    text = ''.join(c['c'] for c in chars)
    letters = [c for c in text if not c.isspace()]
    if len(letters) < 4 or not re.fullmatch(r'(?:\S {1,3})+\S? *', text):
        span['text'] = text
        return
    kept = []
    tracked = any(char['c'] == ' ' and char.get('synthetic') for char in chars)
    for i, char in enumerate(chars):
        if char['c'] != ' ':
            kept.append(char)
            continue
        typed = tracked and not char.get('synthetic')
        doubled = i + 1 < len(chars) and chars[i + 1]['c'] == ' '
        if (typed or doubled) and (not kept or kept[-1]['c'] != ' '):
            kept.append(char)
    span['chars'] = kept
    span['text'] = ''.join(c['c'] for c in kept)


def add_turned(turned, line, spans, block):
    text = ''.join(s['text'] for s in spans)
    last = turned[-1] if turned else None
    angle = round(math.degrees(math.atan2(-line['dir'][1], line['dir'][0])))
    if last and last['block'] == block and last['angle'] == angle:
        last['text'] += '\n' + text.strip()
        last['bbox'] |= pymupdf.Rect(line['bbox'])
    else:
        turned.append({'block': block, 'angle': angle, 'text': text.strip(), 'bbox': pymupdf.Rect(line['bbox'])})


def raw_lines(page, turned=None):
    blocks = []
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        if block['type'] != 0:
            continue
        lines = []
        for line in block['lines']:
            for span in line['spans']:
                collapse_tracking(span)
            spans = [s for s in line['spans'] if s['text']]
            if not spans or not ''.join(s['text'] for s in spans).strip():
                continue
            if tuple(line['dir']) != (1.0, 0.0):
                if turned is not None:
                    add_turned(turned, line, spans, block['number'])
                continue
            bullet = is_bullet(spans)
            if bullet:
                spans = spans[1:]
                while spans and not spans[0]['text'].strip():
                    spans = spans[1:]
            if spans:
                bbox = pymupdf.Rect(spans[0]['bbox'])
                for span in spans[1:]:
                    bbox |= pymupdf.Rect(span['bbox'])
                lines.append({'bbox': tuple(bbox), 'spans': spans, 'bullet': bullet})
        if lines:
            blocks.append(lines)
    return blocks


def aligned(line, first, last):
    x0, x1 = line['bbox'][0], line['bbox'][2]
    if abs(x0 - first['bbox'][0]) < 2 or abs(x0 - last['bbox'][0]) < 2 or abs(x1 - last['bbox'][2]) < 2:
        return True
    return abs((x0 + x1) / 2 - (last['bbox'][0] + last['bbox'][2]) / 2) < 3


def group_paragraphs(blocks):
    paragraphs = []
    for lines in blocks:
        for line in lines:
            prev = paragraphs[-1] if paragraphs else None
            if prev and not line['bullet']:
                last = prev[-1]
                size = line['spans'][0]['size']
                gap = line['bbox'][1] - last['bbox'][3]
                if aligned(line, prev[0], last) and abs(size - last['spans'][-1]['size']) < 0.6 and -size * 0.3 < gap < size * 0.7:
                    prev.append(line)
                    continue
            paragraphs.append([line])
    return paragraphs


def absorb_shadows(blocks):
    kept = []
    for block in blocks:
        key = ''.join(s['t'] for l in block['lines'] for s in l['spans']).strip()
        twin = next((i for i, k in enumerate(kept) if k['key'] == key and abs(k['bbox'][0] - block['bbox'][0]) < 4 and abs(k['bbox'][1] - block['bbox'][1]) < 4), None)
        block['key'] = key
        block['extra'] = []
        if twin is None:
            kept.append(block)
            continue
        other = kept[twin]
        block['extra'] = other['extra'] + [r for l in other['lines'] for r in l['rects']]
        kept[twin] = block
    for block in kept:
        del block['key']
    return kept


def letter_spacing(span, font):
    chars = span['chars']
    if not font or len(chars) < 3:
        return 0.0
    gaps = []
    for char, following in zip(chars, chars[1:]):
        if char['c'].isspace() or following['c'].isspace() or not font.has_glyph(ord(char['c'])):
            continue
        gaps.append(following['origin'][0] - char['origin'][0] - font.glyph_advance(ord(char['c'])) * span['size'])
    if len(gaps) < 2:
        return 0.0
    spacing = statistics.median(gaps)
    return round(spacing, 3) if abs(spacing) > span['size'] * 0.02 else 0.0


def text_blocks(page, fonts, ctx, turned=None, group=group_paragraphs):
    lookup = {name: ctx.stable_font(xref) for name, xref in font_lookup(fonts).items()}
    kinds, names = {}, {}
    for xref in set(lookup.values()) - {0}:
        profile = ctx.profile(xref)
        kinds[xref] = profile['kind'] if profile else None
        names[xref] = ctx.web_names(xref)
    result = []
    paragraphs = group(join_justified(page, raw_lines(page, turned)))
    scanned = [all(s.get('alpha', 255) == 0 for l in lines for s in l['spans']) for lines in paragraphs]
    pixels = pdf_scan.raster(page) if any(scanned) else None
    scan_font = ctx.scan_font(page, pixels) if pixels is not None else None
    for lines in paragraphs:
        bbox = pymupdf.Rect(lines[0]['bbox'])
        for line in lines[1:]:
            bbox |= pymupdf.Rect(line['bbox'])
        baselines = [line_baseline(l) for l in lines]
        size = statistics.median(s['size'] for l in lines for s in l['spans'])
        deltas = [b - a for a, b in zip(baselines, baselines[1:]) if b - a > size * 0.5]
        scan = all(s.get('alpha', 255) == 0 for l in lines for s in l['spans'])
        align = guess_align(lines, bbox, page.rect.width)
        scan_color = pdf_scan.ink_color(pdf_scan.crop(pixels, bbox)) if scan else None
        out_lines = []
        for i, line in enumerate(lines):
            spans = []
            for s in line['spans']:
                bold, italic = style_of(s['font'], s['flags'])
                xref = 0 if scan else lookup.get(font_key(s['font']), 0)
                rise = baselines[i] - s['origin'][1]
                spans.append({
                    't': s['text'], 's': round(size if scan else s['size'], 2), 'c': (scan_color or '#000000') if scan else hex_color(s['color']),
                    'b': bold and not scan, 'i': italic and not scan, 'f': xref,
                    'k': (scan_font[1] if scan_font else 'serif') if scan else kinds.get(xref) or kind_of(s['font'], s['flags']),
                    'n': ([scan_font[0]] if scan_font else []) if scan else names.get(xref, []),
                    'lib': scan_font[0] if scan and scan_font else '',
                    'cs': 0.0 if scan or align == 'justify' else letter_spacing(s, ctx.program(xref)[0] if xref else None),
                    'rise': round(rise, 2) if abs(rise) > 0.5 and not scan else 0.0,
                })
            out_lines.append({
                'bbox': [round(v, 2) for v in line['bbox']],
                'brk': line_break_after(line, lines[i + 1] if i + 1 < len(lines) else None, bbox.x1),
                'spans': spans,
                'rects': [[round(v, 2) for v in s['bbox']] for s in line['spans']],
                **({'marker': line['marker'][0]} if line.get('marker') else {}),
            })
        result.append({
            'bbox': [round(v, 2) for v in bbox],
            'scan': scan,
            'baseline': round(baselines[0], 2),
            'lh': round(min(deltas) / size, 3) if deltas else 1.2,
            'align': align,
            'lines': out_lines,
        })
    return absorb_shadows(result)


INK_CACHE = {}
INK_CACHE_LIMIT = 20000


def glyph_has_ink(font, digest, char):
    key = (digest, char)
    if key not in INK_CACHE:
        if len(INK_CACHE) >= INK_CACHE_LIMIT:
            INK_CACHE.clear()
        with pymupdf.open() as doc:
            page = doc.new_page(width=40, height=40)
            writer = pymupdf.TextWriter(page.rect)
            writer.append((8, 30), char, font=font, fontsize=24)
            writer.write_text(page)
            INK_CACHE[key] = min(page.get_pixmap(alpha=False).samples) < 160
    return INK_CACHE[key]


def used_chars(page):
    lookup = font_lookup(page_fonts(page))
    chars = {}
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                xref = lookup.get(font_key(span['font']))
                if xref:
                    chars.setdefault(xref, set()).update(c['c'] for c in span['chars'])
    return chars
