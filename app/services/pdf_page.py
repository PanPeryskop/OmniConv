import re
import statistics
from itertools import islice

import pymupdf

from . import pdf_scan

GENERIC_FONTS = {
    'sans': ('helv', 'hebo', 'heit', 'hebi'),
    'serif': ('tiro', 'tibo', 'tiit', 'tibi'),
    'mono': ('cour', 'cobo', 'coit', 'cobi'),
}
SUBSET_RE = re.compile(r'^[A-Z]{6}\+')
STYLE_RE = re.compile(r'[-,_ ]?(bold|black|heavy|semibold|demibold|italic|oblique|regular|roman|medium|book|mt|ps)+$', re.I)
BULLETS = set('\u2022\u25aa\u25e6\u25cf\u25cb\u25a0\u25a1\u2013-*\u00b7\u27a2\u2713\u2714\u25ba\u25b6\u27a4\u25c6\u25c7')
MARKUP_KINDS = ('highlight', 'underline', 'strikeout', 'squiggly')
MOVABLE_ANNOTS = {'FreeText', 'Square', 'Circle', 'Text', 'Stamp', 'FileAttachment'}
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
    return annot.rect if annot.type[1] in MOVABLE_ANNOTS else annot.bounds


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


def raw_lines(page):
    blocks = []
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        if block['type'] != 0:
            continue
        lines = []
        for line in block['lines']:
            for span in line['spans']:
                collapse_tracking(span)
            spans = [s for s in line['spans'] if s['text']]
            if not spans or not ''.join(s['text'] for s in spans).strip() or tuple(line['dir']) != (1.0, 0.0):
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


def inked_chars(line):
    return [c for span in line['spans'] for c in span['chars'] if not c['c'].isspace()]


def word_gaps(row):
    gaps = []
    previous = None
    for line in row:
        spaced = previous is not None
        for char in (c for span in line['spans'] for c in span['chars']):
            if char['c'].isspace():
                spaced = previous is not None
                continue
            if spaced:
                gaps.append(char['bbox'][0] - previous['bbox'][2])
            previous, spaced = char, False
    return gaps


def even_gaps(row):
    gaps = word_gaps(row)
    return bool(gaps) and min(gaps) > 0 and max(gaps) - min(gaps) < max(row[0]['spans'][0]['size'] * 0.12, min(gaps) * 0.05)


def row_edges(row):
    return inked_chars(row[0])[0]['bbox'][0], inked_chars(row[-1])[-1]['bbox'][2]


def baseline_rows(lines):
    rows = []
    for line in lines:
        last = rows[-1][-1] if rows else None
        size = line['spans'][0]['size']
        if last and not line['bullet'] and abs(line_baseline(line) - line_baseline(last)) < size * 0.05 \
                and abs(size - last['spans'][-1]['size']) < 0.6 and line['bbox'][0] > last['bbox'][2] - 0.5:
            rows[-1].append(line)
        else:
            rows.append([line])
    return rows


def follows(row, following):
    size = row[0]['spans'][0]['size']
    step = line_baseline(following[0]) - line_baseline(row[0])
    left, right = row_edges(row)
    next_left, next_right = row_edges(following)
    return size * 0.8 < step < size * 2.2 and abs(size - following[0]['spans'][0]['size']) < 0.6 \
        and not following[0]['bullet'] and abs(left - next_left) < size * 4 and next_right < right + 1


def next_column(row, following):
    return line_baseline(following[0]) < line_baseline(row[0]) and row_edges(following)[0] > row_edges(row)[1]


def wrapped_before(row, following):
    size = row[0]['spans'][0]['size']
    left, right = row_edges(row)
    gaps = word_gaps(row)
    word = []
    for char in (c for span in following[0]['spans'] for c in span['chars']):
        if char['c'].isspace():
            if word:
                break
            continue
        word.append(char)
    needed = word[-1]['bbox'][2] - word[0]['bbox'][0] + size * 0.28 * (len(gaps) + 1)
    return sum(gaps) < needed


def is_prose(row):
    return len(word_gaps(row)) >= 2 and even_gaps(row)


def same_edges(row, other):
    return all(abs(a - b) < 1 for a, b in zip(row_edges(row), row_edges(other)))


def neighbours(rows, index, step):
    at = index + step
    while 0 <= at < len(rows) and follows(*((rows[at], rows[at - step]) if step < 0 else (rows[at - step], rows[at]))):
        yield rows[at]
        at += step


def anchored(rows, index):
    for step in (-1, 1):
        for other in neighbours(rows, index, step):
            if len(other) > 1 and not even_gaps(other):
                return False
            if is_prose(other) and same_edges(rows[index], other):
                return True
    return False


def is_justified(rows, index):
    row = rows[index]
    following = rows[index + 1] if index + 1 < len(rows) else None
    if not even_gaps(row):
        return False
    if following is None:
        return is_prose(row) and max(word_gaps(row)) < row[0]['spans'][0]['size'] * 2.5 and anchored(rows, index)
    if next_column(row, following):
        return is_prose(row) and wrapped_before(row, following) and anchored(rows, index)
    if not follows(row, following) or not wrapped_before(row, following):
        return False
    if any(len(other) > 1 and not even_gaps(other) for step in (-1, 1) for other in islice(neighbours(rows, index, step), 1)):
        return False
    return anchored(rows, index) or len(word_gaps(row)) > 1 and any(same_edges(row, other) and is_prose(other) for other in rows if other is not row)


def same_style(a, b):
    return all(a.get(key) == b.get(key) for key in ('font', 'size', 'flags', 'color', 'alpha')) and abs(a['origin'][1] - b['origin'][1]) < 0.1


def joined_line(row):
    spans = []
    for line in row:
        if spans and not spans[-1]['text'][-1:].isspace() and not line['spans'][0]['text'][:1].isspace():
            last = spans[-1]['chars'][-1]
            x0, y0, x1, y1 = last['bbox']
            space = {'c': ' ', 'origin': (x1, last['origin'][1]), 'bbox': (x1, y0, line['bbox'][0], y1), 'synthetic': True}
            spans[-1] = dict(spans[-1], chars=[*spans[-1]['chars'], space], text=spans[-1]['text'] + ' ')
        for span in line['spans']:
            if spans and same_style(spans[-1], span):
                last = spans[-1]
                spans[-1] = dict(last, chars=last['chars'] + span['chars'], text=last['text'] + span['text'], bbox=tuple(pymupdf.Rect(last['bbox']) | pymupdf.Rect(span['bbox'])))
            else:
                spans.append(span)
    bbox = pymupdf.Rect(row[0]['bbox'])
    for line in row[1:]:
        bbox |= pymupdf.Rect(line['bbox'])
    return {'bbox': tuple(bbox), 'spans': spans, 'bullet': row[0]['bullet'], 'justified': True}


def crossed_by_rule(row, rules):
    y = (row[0]['bbox'][1] + row[0]['bbox'][3]) / 2
    return any(a['bbox'][2] - 1 < x < b['bbox'][0] + 1 and y0 <= y <= y1 for a, b in zip(row, row[1:]) for x, y0, y1 in rules)


def upright_rules(page):
    rules = []
    for drawing in page.get_cdrawings():
        for item in drawing['items']:
            if item[0] == 'l' and abs(item[1][0] - item[2][0]) < 0.5:
                rules.append((item[1][0], *sorted((item[1][1], item[2][1]))))
            elif item[0] == 're':
                x0, y0, x1, y1 = item[1][:4]
                rules.extend((x, min(y0, y1), max(y0, y1)) for x in (x0, x1))
    return rules


def join_justified(page, blocks):
    rules = None
    joined = []
    for lines in blocks:
        rows = baseline_rows(lines)
        result = []
        for index, row in enumerate(rows):
            if len(row) > 1 and is_justified(rows, index):
                rules = upright_rules(page) if rules is None else rules
                if not crossed_by_rule(row, rules):
                    result.append(joined_line(row))
                    continue
            result.extend(row)
        joined.append(result)
    return joined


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


def line_baseline(line):
    return max(line['spans'], key=lambda s: s['size'])['origin'][1]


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


def text_blocks(page, fonts, ctx):
    lookup = {name: ctx.stable_font(xref) for name, xref in font_lookup(fonts).items()}
    kinds, names = {}, {}
    for xref in set(lookup.values()) - {0}:
        profile = ctx.profile(xref)
        kinds[xref] = profile['kind'] if profile else None
        names[xref] = ctx.web_names(xref)
    result = []
    paragraphs = group_paragraphs(join_justified(page, raw_lines(page)))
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
