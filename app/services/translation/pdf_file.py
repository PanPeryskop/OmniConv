import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import partial
from statistics import median

import numpy as np
import pymupdf
from PIL import Image

from .. import pdf_marks, pdf_scan
from ..pdf_changes import apply_page_ops
from ..pdf_collisions import is_upright, page_rules
from ..pdf_page import page_fonts, prepare_page, text_blocks
from . import pdf_fit
from .paragraphs import CLOSED, LINES, group_known, group_lines, owner_of
from .pdf_fonts import TranslationContext
from .reading import opened
from .segments import Content, make_segment, translations
from .tagged import Coded, Pair, Single, Text, cuts, plain, repair

HYPHENATED = re.compile(r'[^\W\d_]{2}[-‐\u00ad]$')
SYMBOLS = re.compile(r'symbol|cmsy|cmmi|cmex|msam|msbm|mathematica|cambriamath|wingding|dingbat', re.I)
RAISED = re.compile(r'[\d*†‡§()\[\],+−-]{1,6}')
LOOKS = ('f', 'c', 'b', 'i')
SAME_SIZE = 0.6
TOP, BOTTOM = 0.08, 0.92
PANEL = 0.9
WIDE = 0.3
SCAN_SIZES = 1.12
PLAIN = 0.4
SAME_SHADE = 36
EDGE_SHARE = 0.3
SIDE = 4
INTRUDED = 0.3
LEAST_CHARS = 4
YELLOW = (1, 0.93, 0.3)


@dataclass
class Unit:
    blocks: list
    coded: Coded
    key: str = ''


@dataclass
class Sheet:
    number: int
    blocks: list
    turned: list = field(default_factory=list)
    links: list = field(default_factory=list)


def inside(rect, box):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return rect.x0 <= x <= rect.x1 and rect.y0 <= y <= rect.y1


def words_of(block):
    return ' '.join(''.join(span['t'] for span in line['spans']).strip() for line in block['lines'])


def underlines(page):
    return [shape for shape in map(pdf_marks.thin_shape, page.get_cdrawings()) if shape]


def with_marks(block, links, rules):
    left, right = block['bbox'][0], block['bbox'][2]
    for line in block['lines']:
        size = max(span['s'] for span in line['spans'])
        base = line['bbox'][3]
        for span, rect in zip(line['spans'], line['rects']):
            link = next((number for number, link in enumerate(links) if inside(link['from'], rect)), None)
            under = next((rule for rule in rules if rule.rect.x0 <= rect[0] + 2 and rule.rect.x1 >= rect[2] - 2 - size * 0.4 and rule.rect.width <= max(right - left, 1) + size and base - size * 0.5 < rule.rect.y0 < base + size * 0.15), None)
            if link is not None:
                span['link'] = link
            if under:
                span['under'] = {'color': under.fill, 'thick': round(under.rect.height, 2)}


def sheet_of(page, ctx, known=None):
    prepare_page(page)
    turned = []
    blocks = text_blocks(page, page_fonts(page), ctx, turned, partial(group_known, known) if known else group_lines)
    links = [link for link in page.get_links() if link.get('uri') or link.get('page', -1) >= 0]
    rules = underlines(page)
    for block in blocks:
        with_marks(block, links, rules)
        size = Counter()
        for line in block['lines']:
            for span in line['spans']:
                size[span['s']] += len(span['t'].strip())
        block['size'] = size.most_common(1)[0][0]
        block['last'] = max(line['bbox'][3] for line in block['lines']) - block['size'] * 0.2 if len(block['lines']) > 1 else block['baseline']
        block['page'] = page.number
    even_scans([block for block in blocks if block['scan']])
    bold_scans(blocks, [group for group in known or () if group.get('bold')])
    align(blocks, page.rect.width)
    return Sheet(page.number, blocks, turned, links)


def even_scans(blocks):
    blocks, group = sorted(blocks, key=lambda block: block['size']), []
    for block in [*blocks, None]:
        if group and (block is None or block['size'] > group[0]['size'] * SCAN_SIZES):
            size = median(other['size'] for other in group for _ in other['lines'])
            for other in group:
                for line in other['lines']:
                    for span in line['spans']:
                        span['s'] = size
            for other in group:
                other['size'] = size
            group = []
        group.append(block)


def bold_scans(blocks, known):
    for block in blocks:
        for line in block['lines']:
            if block['scan'] and owner_of(line, known) is not None:
                for span in line['spans']:
                    span['b'] = True


def align(blocks, width):
    single = [block for block in blocks if len(block['lines']) == 1]
    for block in single:
        x0, x1 = block['bbox'][0], block['bbox'][2]
        middle = (x0 + x1) / 2
        others = [other for other in blocks if other is not block]
        left = sum(abs(other['bbox'][0] - x0) < 1.5 for other in others)
        right = sum(abs(other['bbox'][2] - x1) < 1.5 for other in others)
        centre = sum(abs((other['bbox'][0] + other['bbox'][2]) / 2 - middle) < 1 for other in others)
        if block['lines'][0].get('marker'):
            block['align'] = 'left'
        elif abs(middle - width / 2) < 2 and left <= centre + 1 and x1 - x0 < width * 0.8:
            block['align'] = 'center'
        else:
            block['align'] = 'right' if right > max(left, centre) else 'center' if centre > max(left, right) else 'left'


def look_of(span):
    return (*(span.get(name) for name in LOOKS), round(span['s'], 1), span.get('link'), bool(span.get('under')))


def fixed(span, size):
    text = span['t'].strip()
    raised = abs(span['rise']) > size * 0.12 and span['s'] < size * 0.85
    return bool(text) and (raised and bool(RAISED.fullmatch(text)) or any(SYMBOLS.search(str(name)) for name in span.get('n') or ()))


def spans_of(blocks):
    for number, block in enumerate(blocks):
        lines = block['lines']
        for place, line in enumerate(lines):
            last_line = place == len(lines) - 1 and number == len(blocks) - 1
            text = ''.join(span['t'] for span in line['spans']).rstrip()
            following = None if last_line else (lines[place + 1] if place + 1 < len(lines) else blocks[number + 1]['lines'][0])
            starts = ''.join(span['t'] for span in following['spans']).lstrip()[:1] if following else ''
            cut = bool(following and HYPHENATED.search(text) and starts.islower())
            shown = [span for span in line['spans'] if span['t']]
            for index, span in enumerate(shown):
                words = span['t'].replace('\u00a0', ' ')
                if index == len(shown) - 1:
                    words = words.rstrip()
                    words = words[:-1] if cut else words if last_line else words + ' '
                yield span, words


def coded_of(blocks):
    size, weights = blocks[0]['size'], Counter()
    pieces = []
    for span, words in spans_of(blocks):
        weights[look_of(span)] += len(words.strip())
        if fixed(span, size):
            pieces.append([None, span, words])
        elif pieces and pieces[-1][0] is not None and (pieces[-1][0] == look_of(span) or not words.strip() and span.get('link') is None):
            pieces[-1][2] += words
        elif words:
            pieces.append([look_of(span), span, words])
    usual = weights.most_common(1)[0][0]
    base = next(span for block in blocks for line in block['lines'] for span in line['spans'] if look_of(span) == usual)
    nodes = []
    for look, span, words in pieces:
        if look is None:
            nodes += [Single({**span, 't': words.strip()}), Text(' ' if words.endswith(' ') else '')]
        elif look == usual or not words.strip():
            nodes.append(Text(words))
        else:
            head, tail = words[:len(words) - len(words.lstrip())], words[len(words.rstrip()):]
            nodes += [Text(head), Pair(span, [Text(words.strip())], kept=span.get('link') is not None), Text(tail)]
    return base, Coded(nodes)


def pattern(block):
    return re.sub(r'\d+', '#', words_of(block))


def edges(sheets, heights):
    found = Counter()
    for sheet in sheets:
        found.update({pattern(block) for block in sheet.blocks if at_edge(block, heights[sheet.number])})
    return {text for text, count in found.items() if count > 1}


def at_edge(block, height):
    return block['bbox'][3] < height * TOP or block['bbox'][1] > height * BOTTOM


def is_body(block, height, repeated):
    if at_edge(block, height) and (pattern(block) in repeated or len(words_of(block)) < 60):
        return False
    return sum(letter.isalpha() for letter in words_of(block)) >= LEAST_CHARS


def goes_on(block, following, right):
    before, after = words_of(block).rstrip(), words_of(following).lstrip()
    if CLOSED.search(before) or abs(block['size'] - following['size']) > SAME_SIZE or following['lines'][0].get('marker'):
        return False
    first, second = block['lines'][-1]['spans'][-1], following['lines'][0]['spans'][0]
    if (first['b'], first['i']) != (second['b'], second['i']):
        return False
    full = right - block['lines'][-1]['bbox'][2] < block['size'] * 4
    return full and (after[:1].islower() or len(block['lines']) > 1 and len(following['lines']) > 1 and before[-1:] not in '%)')


def right_of(sheet, block):
    left, right = block['bbox'][0], block['bbox'][2]
    return max(other['bbox'][2] for other in sheet.blocks if other is block or abs(other['bbox'][0] - left) < 3 and other['bbox'][0] < right)


def joins(sheets, heights):
    repeated, following, previous = edges(sheets, heights), {}, None
    for sheet in sheets:
        body = [block for block in sheet.blocks if is_body(block, heights[sheet.number], repeated)]
        for place, block in enumerate(body):
            if previous is not None:
                owner, before = previous
                next_page = owner is not sheet and place == 0
                next_column = owner is sheet and len(before['lines']) > 1 and block['bbox'][1] < before['bbox'][1] and block['bbox'][0] > before['bbox'][2]
                if (next_page or next_column) and goes_on(before, block, right_of(owner, before)):
                    following[id(before)] = block
            previous = sheet, block
    return following


def known_lines(document):
    return json.loads(document.embfile_get(LINES)) if LINES in document.embfile_names() else {}


def units_of(document, ctx):
    sheets, known = [], known_lines(document)
    for page in document:
        sheets.append(sheet_of(page, ctx, known.get(str(page.number))))
        ctx.drawn.clear()
    heights = [page.rect.height for page in document]
    following, seen, units = joins(sheets, heights), set(), []
    for sheet in sheets:
        for block in sheet.blocks:
            if id(block) in seen:
                continue
            chain = [block]
            while id(chain[-1]) in following:
                chain.append(following[id(chain[-1])])
            seen.update(map(id, chain))
            base, coded = coded_of(chain)
            for part in chain:
                part['base'] = base
            units.append(Unit(chain, coded))
    return sheets, units


def spot_of(block, page):
    return {'page': block['page'] + 1, 'box': tuple(block['bbox']), 'size': (page.rect.width, page.rect.height)}


def read(document):
    ctx = TranslationContext(document)
    sheets, units = units_of(document, ctx)
    segments = []
    for number, unit in enumerate(units):
        first = unit.blocks[0]
        segment = make_segment(f'p{first["page"]}', number, unit.coded, number=number + 1, place=str(first['page'] + 1))
        segment.spot, unit.key = spot_of(first, document[first['page']]), segment.key
        segments.append(segment)
    for index, (_level, title, *_rest) in enumerate(document.get_toc(simple=False)):
        segments.append(make_segment('toc', index, Coded([Text(title)]), kind='bookmark', number=len(segments) + 1))
    return ctx, sheets, units, segments


def extract(path, _options=None):
    with opened(path) as document:
        _ctx, sheets, _units, segments = read(document)
        turned = sum(len(sheet.turned) for sheet in sheets)
        signed = document.get_sigflags() > 0
    notes = [('note_translate_turned', turned), ('note_translate_signature', int(signed))]
    return Content([segment for segment in segments if plain(segment.source).strip() or segment.kept], [note for note in notes if note[1]])


def shared_out(text, blocks):
    if len(blocks) == 1:
        return [text]
    weights = [len(words_of(block)) for block in blocks]
    size, total, begin, parts, done = len(plain(text)), sum(weights), 0, [], 0
    for weight in weights[:-1]:
        done += weight
        places = [place for place in cuts(text) if place[1] > begin]
        at = min(places, key=lambda place: abs(place[0] - size * done / total))[1] if places else len(text)
        parts.append(text[begin:at])
        begin = at
    return [*parts, text[begin:]]


def runs_of(unit, block, text, first):
    base, looks, runs = block['base'], [], []

    def add(words, look):
        if words:
            shown = {key: value for key, value in look.items() if key in ('s', 'c', 'b', 'i', 'f', 'k', 'n', 'lib', 'cs', 'rise', 'link', 'under')}
            runs.append({'t': words, **shown})

    for kind, value in unit.coded.events(text):
        if kind == 'open':
            looks.append(value.payload)
        elif kind == 'close':
            looks.pop()
        elif kind == 'single':
            add(value['t'], value)
        else:
            add(value.replace('\n', ' '), looks[-1] if looks else base)
    if runs and not first:
        runs[0]['t'] = runs[0]['t'].lstrip()
    if runs:
        runs[-1]['t'] = runs[-1]['t'].rstrip()
    return [run for run in runs if run['t']]


def changed_blocks(ctx, units, segments):
    known, changed = translations(segments), defaultdict(list)
    for unit in units:
        segment = known.get(unit.key)
        if not segment:
            continue
        if segment.target == segment.source:
            for block in unit.blocks:
                block.update(marked=segment.marked, runs=None)
                changed[block['page']].append(block)
            continue
        text = repair(unit.coded.source, segment.target, unit.coded.kept)
        for number, (block, part) in enumerate(zip(unit.blocks, shared_out(text, unit.blocks))):
            block.update(marked=segment.marked, runs=runs_of(unit, block, part, not number), key=segment.key)
            ctx.need(block['runs'])
            changed[block['page']].append(block)
    return changed


def in_cells(blocks, rules):
    walls = [rule for rule in rules if is_upright(rule)]
    for block in blocks:
        x0, y0, x1, y1 = block['bbox']
        beside = [rule for rule in walls if rule.y0 <= (y0 + y1) / 2 <= rule.y1]
        left, right = max((rule.x1 for rule in beside if rule.x1 <= x0 + 1), default=None), min((rule.x0 for rule in beside if rule.x0 >= x1 - 1), default=None)
        if len(block['lines']) > 1 or left is None or right is None:
            continue
        before, after = x0 - left, right - x1
        if min(before, after) > block['size'] * 0.8 and abs(before - after) < (right - left) * 0.05:
            block['align'] = 'center'
        elif block['align'] == 'left' and before > after * 2 and before > block['size'] * 2:
            block['align'] = 'right'


def panels_of(page, drawings):
    found = []
    for drawing in drawings:
        if 'f' in drawing['type'] and drawing.get('fill') and min(drawing['fill']) < 0.995:
            for item in drawing['items']:
                box = pymupdf.Rect(item[1]).normalize() if item[0] == 're' else None
                if box and min(box.width, box.height) > 8 and box.get_area() < page.rect.get_area() * PANEL:
                    found.append(box)
    return found


def column_of(block, blocks, width):
    x0, x1 = block['bbox'][0], block['bbox'][2]
    near = [other['bbox'][2] for other in blocks if (len(other['lines']) > 2 or len(other['lines']) > 1 and (other is block or other['bbox'][2] - other['bbox'][0] > width * WIDE)) and other['bbox'][0] - 2 < x0 < other['bbox'][2] and abs(other['bbox'][0] - x0) < block['size'] * 3]
    if not near:
        return None
    return max(x1, max(near))


def still_there(page, sheet, changed):
    for block in sheet.blocks:
        for line in block['lines']:
            if line.get('marker'):
                box = pymupdf.Rect(line['marker'])
                yield pymupdf.Rect(box.x0, box.y0, min(box.x1, line['bbox'][0] - 0.5), box.y1)
    for item in sheet.turned:
        yield pymupdf.Rect(item['bbox'])
    for widget in page.widgets():
        yield pymupdf.Rect(widget.rect)
    boxes = [pymupdf.Rect(block['bbox']) for block in changed]
    for info in page.get_image_info():
        box = pymupdf.Rect(info['bbox']) & page.rect
        if not box.is_empty and not any(pdf_fit.overlaps((box.x0, box.x1), (own.x0, own.x1)) and pdf_fit.overlaps((box.y0, box.y1), (own.y0, own.y1)) for own in boxes):
            yield box


def ground_of(pixels, box):
    x0, y0, x1, y1 = (max(0, int(value * pdf_scan.ZOOM)) for value in box)
    part = np.asarray(pixels[y0:y1, x0:x1], dtype=np.int16)
    return (part, np.median(part, axis=(0, 1))) if part.size else (None, None)


def evenness(part, ground):
    return float((np.abs(part - ground).max(axis=2) < SAME_SHADE).mean())


def intruded(part, ground):
    away = part - ground
    far = np.abs(away).max(axis=2) > pdf_scan.INK_DISTANCE
    if not far.any():
        return False
    ink = np.median(away[:, part.shape[1] // 5:part.shape[1] * 4 // 5 + 1][far[:, part.shape[1] // 5:part.shape[1] * 4 // 5 + 1]], axis=0)
    if not np.isfinite(ink).all() or not ink.any():
        return False
    along = np.clip((away @ ink) / (ink @ ink), 0, 1)[..., None] * ink
    foreign = np.abs(away - along).max(axis=2) > pdf_scan.INK_DISTANCE
    return max(float(foreign[:, :SIDE].mean()), float(foreign[:, -SIDE:].mean())) > INTRUDED


def simple(pixels, block):
    for line in block['lines']:
        part, ground = ground_of(pixels, line['bbox'])
        if part is not None and (evenness(part, ground) <= PLAIN or intruded(part, ground)):
            return False
    return True


def on_plain(page, blocks):
    if not any(block['scan'] for block in blocks):
        return blocks
    pixels = pdf_scan.raster(page)
    return [block for block in blocks if not block['scan'] or simple(pixels, block)]


def reach(strips, ground):
    other = (np.abs(strips.astype(np.int16) - ground).max(axis=2) > SAME_SHADE).mean(axis=1) > EDGE_SHARE
    return int(np.argmax(other)) if other.any() else len(other)


def open_ground(pixels, block):
    box = block['bbox']
    part, ground = ground_of(pixels, box)
    if part is None:
        return None
    zoom, (x0, y0, x1, y1) = pdf_scan.ZOOM, (max(0, int(value * pdf_scan.ZOOM)) for value in box)
    left, right = reach(pixels[y0:y1, :x0][:, ::-1].swapaxes(0, 1), ground), reach(pixels[y0:y1, x1:].swapaxes(0, 1), ground)
    up, down = reach(pixels[:y0, x0:x1][::-1], ground), reach(pixels[y1:, x0:x1], ground)
    return pymupdf.Rect(box[0] - left / zoom, box[1] - up / zoom, box[2] + right / zoom, box[3] + down / zoom)


def scan_panels(page, blocks):
    if not any(block['scan'] for block in blocks):
        return {}
    pixels = pdf_scan.raster(page)
    found = {id(block): open_ground(pixels, block) for block in blocks if block['scan']}
    return {name: panel for name, panel in found.items() if panel}


def planned(ctx, page, sheet, changed):
    drawings = ctx.drawings(page)
    rules, panels, own_panels = page_rules(drawings), panels_of(page, drawings), scan_panels(page, changed)
    in_cells(changed, rules)
    picker = ctx.picker(page)
    fixed_boxes = [box for box in still_there(page, sheet, changed) if not box.is_empty]
    boxes = {id(block): [pymupdf.Rect(line['bbox']) for line in block['lines']] for block in sheet.blocks}
    waiting = [block for block in changed if block.get('runs')]
    fits, tokens = {}, {id(block): pdf_fit.tokens_of(block, picker) for block in waiting}
    waiting = [block for block in waiting if any(token and not token['space'] for token in tokens[id(block)])]

    def fit(block, most):
        obstacles = fixed_boxes + [box for other in sheet.blocks if other is not block for box in boxes[id(other)]]
        rooms = pdf_fit.places(block, page.rect, obstacles, rules, [*panels, *filter(None, [own_panels.get(id(block))])], column_of(block, sheet.blocks, page.rect.width))
        found = None
        if block['scan'] and len(block['lines']) == 1:
            found = pdf_fit.best(page, block, tokens[id(block)], [replace(room, bottom=block['last'] + block['size'] * pdf_fit.BELOW) for room in rooms], most)
        if found is None or found.scale < pdf_fit.SMALL:
            found = pdf_fit.best(page, block, tokens[id(block)], rooms, most)
        fits[id(block)] = found
        boxes[id(block)] = pdf_fit.taken(block, found.layout)

    for block in sorted(waiting, key=lambda block: (block['bbox'][1], block['bbox'][0])):
        fit(block, 1.0)
    same = defaultdict(list)
    for block in waiting:
        if len(block['lines']) > 1:
            same[round(block['size'], 1)].append(block)
    for blocks in same.values():
        common = max(pdf_fit.READABLE, min(fits[id(block)].scale for block in blocks))
        for block in blocks:
            if fits[id(block)].scale > common + 0.01:
                fit(block, common)
    return waiting, fits


def tight(path, segments, _options=None):
    found = {}
    with opened(path) as document:
        ctx, sheets, units, _segments = read(document)
        for number, blocks in changed_blocks(ctx, units, segments).items():
            page = document[number]
            prepare_page(page)
            waiting, fits = planned(ctx, page, sheets[number], blocks)
            for block in waiting:
                scale = fits[id(block)].scale
                if scale < pdf_fit.READABLE - 0.005:
                    share = (scale / pdf_fit.READABLE) ** (2 if len(fits[id(block)].layout['lines']) > 1 else 1)
                    found[block['key']] = min(share, found.get(block['key'], 1))
            ctx.drawn.pop(number, None)
    return found


def operation(block, fit, number):
    scale, top = fit.scale, block['bbox'][1]
    runs = [{**run, 's': run['s'] * scale, 'cs': run.get('cs', 0) * scale, 'rise': run.get('rise', 0) * scale} for run in block['runs']]
    return {
        'type': 'text', 'g': 1, 'page': number, 'remove': [*(rect for line in block['lines'] for rect in line['rects']), *block.get('extra', ())], 'runs': runs,
        'rect': [fit.room.left, top, fit.room.right, fit.room.bottom], 'lh': fit.height, 'align': block['align'], 'baseline': top + (block['baseline'] - top) * scale,
    }


def parts_of(block, fit, name):
    found = []
    align_to = block['align']
    for line, last, baseline in fit.layout['lines']:
        while line and line[-1]['space']:
            line = line[:-1]
        used, spaces = sum(token['width'] for token in line), sum(1 for token in line if token['space'])
        spare = fit.layout['width'] - used
        x = fit.layout['rect'].x0 + {'right': spare, 'center': spare / 2}.get(align_to, 0)
        extra = spare / spaces if align_to == 'justify' and not last and spaces else 0
        current = None
        for token in line:
            width, value = token['width'] + (extra if token['space'] else 0), token['run'].get(name)
            if value is not None:
                box = pymupdf.Rect(x, baseline - token['size'] * 0.8, x + width, baseline + token['size'] * 0.22)
                if current and current[0] == value:
                    current[1] |= box
                else:
                    current = [value, box, baseline, token['size']]
                    found.append(current)
            else:
                current = None
            x += width
    return found


def without_links(page, links):
    for link in links:
        page.delete_link(link)


def marks_again(page, sheet, waiting, fits, carried):
    for block, own in zip(waiting, carried):
        for number, box, _baseline, _size in parts_of(block, fits[id(block)], 'link'):
            link = sheet.links[number]
            page.insert_link({key: value for key, value in link.items() if key not in ('xref', 'id')} | {'from': box})
        if not own:
            for under, box, baseline, size in parts_of(block, fits[id(block)], 'under'):
                y = baseline + size * 0.12
                page.draw_rect(pymupdf.Rect(box.x0, y, box.x1, y + max(0.3, under['thick'])), color=None, fill=under['color'], overlay=True)


def highlighted(page, blocks, fits):
    for block in blocks:
        if not block.get('marked'):
            continue
        fit = fits.get(id(block))
        boxes = pdf_fit.taken(block, fit.layout) if fit else [pymupdf.Rect(line['bbox']) for line in block['lines']]
        note = page.add_highlight_annot([box.quad for box in boxes])
        note.set_colors(stroke=YELLOW)
        note.update()


def change_page(ctx, document, sheet, blocks, mark):
    page = document[sheet.number]
    prepare_page(page)
    plain_ones = on_plain(page, blocks)
    busy, blocks = len(blocks) - len(plain_ones), plain_ones
    waiting, fits = planned(ctx, page, sheet, blocks)
    if waiting:
        used = {span['link'] for block in waiting for line in block['lines'] for span in line['spans'] if 'link' in span}
        present = page.get_links()
        without_links(page, [link for link in present if any(link['from'] == sheet.links[number]['from'] for number in used)])
        page = apply_page_ops(ctx, document.reload_page(page), [operation(block, fits[id(block)], sheet.number) for block in waiting])
        carried = [ctx.written.get((sheet.number, index), {}).get('rules') for index in range(len(waiting))]
        marks_again(page, sheet, waiting, fits, carried)
    if mark:
        highlighted(page, blocks, fits)
    ctx.drawn.pop(sheet.number, None)
    for store in (ctx.written, ctx.chars, ctx.fonts, ctx.overflow, ctx.shrunk):
        for name in [name for name in store if (name[0] if isinstance(name, tuple) else name) == sheet.number]:
            del store[name]
    return sum(fits[id(block)].scale < pdf_fit.READABLE - 0.005 for block in waiting), busy


def side_by_side(source, made):
    paired = pymupdf.open()
    for number, page in enumerate(made):
        left, right = source[number], page
        prepare_page(left)
        width, height = left.rect.width, max(left.rect.height, right.rect.height)
        sheet = paired.new_page(width=width + right.rect.width, height=height)
        for old, document, shift in ((left, source, 0), (right, made, width)):
            box = pymupdf.Rect(shift, 0, shift + old.rect.width, old.rect.height)
            sheet.show_pdf_page(box, document, number)
            for link in old.get_links():
                if link.get('uri') or link.get('page', -1) >= 0:
                    sheet.insert_link({key: value for key, value in link.items() if key not in ('xref', 'id')} | {'from': link['from'] + (shift, 0, shift, 0)})
        sheet.draw_line((width, 0), (width, height), color=(0.75, 0.75, 0.75), width=0.5)
    contents = made.get_toc()
    if contents:
        paired.set_toc(contents)
    paired.set_metadata({key: value for key, value in (made.metadata or {}).items() if key in ('title', 'author', 'subject', 'keywords')})
    return paired


def pictures_of(document):
    for page in document:
        info = max(page.get_image_info(), key=lambda info: pymupdf.Rect(info['bbox']).get_area())
        box = pymupdf.Rect(info['bbox'])
        pixels = page.get_pixmap(matrix=pymupdf.Matrix(info['width'] / box.width, info['height'] / box.height), clip=box, alpha=False)
        yield Image.frombytes('RGB', (pixels.width, pixels.height), pixels.samples)


def save_picture(document, target):
    first, *rest = pictures_of(document)
    kind = Image.registered_extensions()[f'.{target.rsplit(".", 1)[-1].lower()}']
    first.save(target, kind, **({'quality': 92} if kind in ('JPEG', 'WEBP') else {}), **({'save_all': True, 'append_images': rest} if rest and kind == 'TIFF' else {}))


def translated_contents(document, known):
    for index, (_level, title, *_rest) in enumerate(document.get_toc(simple=False)):
        segment = known.get(make_segment('toc', index, Coded([Text(title)])).key)
        if segment:
            document.set_toc_item(index, title=plain(segment.target, segment.literals))


def apply(path, segments, target, options=None):
    small, busy, options = 0, 0, options or {}
    as_picture = bool(options.get('picture'))
    with opened(path) as document:
        ctx, sheets, units, _segments = read(document)
        changed = changed_blocks(ctx, units, segments)
        for number in sorted(changed):
            found = change_page(ctx, document, sheets[number], changed[number], not as_picture)
            small, busy = small + found[0], busy + found[1]
        translated_contents(document, translations(segments))
        if LINES in document.embfile_names():
            document.embfile_del(LINES)
        if as_picture:
            save_picture(document, target)
        else:
            document.subset_fonts()
            if options.get('form', 'same') == 'same':
                document.save(target, garbage=3, deflate=True, use_objstms=1)
            else:
                document.bake(widgets=False)
                with opened(path) as source, side_by_side(source, document) as paired:
                    paired.save(target, garbage=3, deflate=True, use_objstms=1)
    return [note for note in (('note_translate_small', small), ('note_translate_busy', busy)) if note[1]]
