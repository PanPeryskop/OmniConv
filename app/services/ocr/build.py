import re
from collections import Counter
from dataclasses import replace
from statistics import median

import cv2

from ..pages import EDGE_KINDS, Block, Cell, Page, Reading, Span
from . import drawings, grids
from .creases import without_creases
from .formula import SIGNS, UNREAD
from .layout import area, shared
from .order import height_of, reading_groups, rows_of

KINDS = {
    'algorithm': 'code', 'display_formula': 'formula', 'doc_title': 'title', 'figure_title': 'caption', 'footer': 'footer', 'footnote': 'footnote',
    'equation': 'formula', 'header': 'header', 'number': 'page_number', 'paragraph_title': 'heading', 'seal': 'stamp', 'vision_footnote': 'footnote',
}
PICTURES = {'chart', 'footer_image', 'header_image', 'image', 'seal', 'display_formula'}
BULLET = re.compile(r'\s*([•·▪◦●■□○*]|[-–—])\s+(?=\S)')
NUMBER = re.compile(r'\s*(\d{1,3})([.)])\s+(?=\S)')
NUMERIC = re.compile(r'[^\w]*\d[\d\s.,:/%-]*\W*(?:zł|EUR|PLN|USD|GBP|CHF|szt|h|kg|m|cm|mm)?\W*')
LABEL = re.compile(r'(?=[^\W_a-ząćęłńóśźżäöüßáéíñú])[^\s:]+(?: [^\s:]+){0,2}:(?:\s|$)')
OUTLINE = re.compile(r'(\d{1,2}(?:\.\d{1,2})*)[.)]?\s')
HYPHENATED = re.compile(r'\w{2}[-‐\u00ad]$')
CHINESE = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')
BROKEN_NUMBER = re.compile(r'(?<=\d)∞|∞(?=\d)')
FEW_CHINESE = 0.03
MISREAD = 0.5
LIST_SIGNS = {'•', '·', '▪', '◦', '●', '■', '□', '○', '1.', '1)'}
TEXT_SIZE = 0.82
ENOUGH = 0.7
COVERS = 0.5
TOP, BOTTOM = 0.12, 0.86
PAPER = 0.85
BIG_LETTERS = 1.3
SAME_SIZE = 1.16
SHORT_LINE = 7


def without_strangers(items):
    signs = ''.join(item[0] for item in items)
    if not 0 < len(CHINESE.findall(signs)) <= max(3, len(signs) * FEW_CHINESE):
        return items
    kept = []
    for text, score, box in items:
        if CHINESE.search(text):
            text = text.translate(SIGNS)
            text, score = (' '.join(CHINESE.sub('', text).split()), min(score, MISREAD)) if CHINESE.search(text) else (text, score)
        if text:
            kept.append((text, score, box))
    return kept


def around(boxes):
    boxes = list(boxes)
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def owners(items, regions):
    found = {}
    for index, item in enumerate(items):
        shares = [(shared(item[2], region.box) / area(item[2]), -area(region.box), number) for number, region in enumerate(regions)]
        best = max(shares, default=(0, 0, 0))
        if best[0] >= COVERS:
            found[index] = best[2]
    return found


def unread_lines(items, boxes, regions):
    if not items:
        return []
    usual, pictures = median(height_of(item) for item in items), [region.box for region in regions if region.label in PICTURES]
    found = []
    for box in boxes:
        height = box[3] - box[1]
        read = any(shared(box, item[2]) > min(area(box), area(item[2])) * 0.3 for item in items)
        if not read and usual * 0.5 <= height <= usual * 2 and box[2] - box[0] > height * 2 and all(shared(box, picture) < area(box) * COVERS for picture in pictures):
            found.append((UNREAD, 0.0, tuple(box)))
    return found


def row_text(row):
    return ' '.join(item[0] for item in row)


def first_word_width(row):
    text, _, box = row[0]
    return (box[2] - box[0]) * len(text.split(' ')[0]) / max(1, len(text))


def one_under_another(rows):
    texts = [row_text(row) for row in rows]
    starts = [text.split()[0] for text in texts[1:]]
    return 3 <= len(rows) <= 8 and max(len(text.split()) for text in texts) <= SHORT_LINE and all(word[0].isupper() or word[0].isdigit() or word.endswith('.') for word in starts)


def broken_lines(rows):
    if one_under_another(rows):
        return [True] * (len(rows) - 1)
    widths = [row[-1][2][2] - row[0][2][0] for row in rows]
    letter = median(height_of(item) for row in rows for item in row) * 0.5
    room = [max(widths) - width > first_word_width(below) + letter * 3 or bool(LABEL.match(row_text(below))) for width, below in zip(widths, rows[1:])]
    if len(rows) <= 6 and sum(room) * 2 >= len(room):
        return [True] * len(room)
    return room if sum(room) * 3 >= len(room) else [False] * len(room)


def spans_of(rows, page_box, breaks=None):
    breaks = broken_lines(rows) if breaks is None else breaks
    spans = []
    for index, row in enumerate(rows):
        for place, (text, score, box) in enumerate(row):
            last_row, last = index == len(rows) - 1, place == len(row) - 1
            readings = []
            if last_row and last:
                glue = ''
            elif last and breaks[index]:
                glue = '\n'
            elif last and HYPHENATED.search(text) and rows[index + 1][0][0][:1].islower():
                readings, text, glue = [Reading(text, 'ocr', score)], text[:-1], ''
            else:
                glue = ' '
            spans.append(Span(text + glue, box=page_box(box), score=score, readings=readings))
    return spans


def marker_of(row):
    text = row_text(row)
    found = BULLET.match(text) or NUMBER.match(text)
    return found[0].strip() if found else ''


def item_starts(rows):
    starts = [0]
    first = previous = marker_of(rows[0])
    for index, row in enumerate(rows[1:], 1):
        marker = marker_of(row)
        if not first:
            if marker in LIST_SIGNS:
                starts.append(index)
                first = previous = marker
            continue
        follows = marker == first if not first[0].isdigit() else marker[-1:] == first[-1] and marker[:-1].isdigit() and int(marker[:-1]) == int(previous[:-1]) + 1
        if marker and follows:
            starts.append(index)
            previous = marker
    return starts


def without_marker(spans, marker):
    first = spans[0]
    rest = first.text.lstrip()[len(marker):].lstrip()
    if not rest and len(spans) > 1:
        return spans[1:]
    first.text = rest
    return spans


def text_block(rows, kind, page_box, score=None):
    items = [item for row in rows for item in row]
    return Block(
        '', kind, page_box(around(item[2] for item in items)), spans=spans_of(rows, page_box, None if kind not in ('heading', 'title') else [False] * (len(rows) - 1)),
        size=letter_size(items, page_box), score=score if score is not None else min(item[1] for item in items), marker=marker_of(rows[0]) if kind == 'paragraph' else '',
    )


def letter_size(items, page_box):
    heights = [box[3] - box[1] for box in (page_box(item[2]) for item in items)]
    return round(median(heights) * TEXT_SIZE * 2) / 2


def text_blocks(items, kind, page_box, score=None):
    rows = rows_of(items)
    starts = item_starts(rows) if kind == 'paragraph' else [0]
    return [text_block(rows[start:end], kind, page_box, score) for start, end in zip(starts, [*starts[1:], len(rows)])]


def plain_blocks(items, page_box):
    blocks = []
    for group in reading_groups(items):
        current, bottom, height = [], None, None
        for row in rows_of(group):
            box = around(item[2] for item in row)
            if bottom is not None and box[1] - bottom > max(box[3] - box[1], height) * 0.6:
                blocks += text_blocks(current, 'paragraph', page_box)
                current = []
            current += row
            bottom, height = box[3], box[3] - box[1]
        blocks += text_blocks(current, 'paragraph', page_box)
    return blocks


def guess_headings(blocks):
    sizes = [block.size for block in blocks for _ in range(len(block.text)) if block.kind == 'paragraph']
    usual = median(sizes) if sizes else 0
    for block in blocks:
        if block.size and block.size >= usual * BIG_LETTERS and len(block.spans) <= 2 and len(block.text) <= 120 and any(sign.isalpha() for sign in block.text):
            block.kind, block.marker = 'heading', ''


def cut(picture, box):
    height, width = picture.shape[:2]
    left, top, right, bottom = max(0, int(box[0])), max(0, int(box[1])), min(width, round(box[2])), min(height, round(box[3]))
    return picture[top:bottom, left:right], left, top


def words_with_places(text, box):
    letter = (box[2] - box[0]) / max(1, len(text))
    place = 0
    for word in text.split(' '):
        yield word, (box[0] + place * letter, box[1], box[0] + (place + len(word)) * letter, box[3])
        place += len(word) + 1


def split_by_columns(item, edges):
    text, score, box = item
    height = box[3] - box[1]
    inner = [edge for edge in edges if box[0] + height * 0.6 < edge < box[2] - height * 0.6]
    if not inner or ' ' not in text:
        return [item]
    groups = {}
    for word, place in words_with_places(text, box):
        groups.setdefault(sum((place[0] + place[2]) / 2 > edge for edge in inner), []).append((word, place))
    return [(' '.join(word for word, _ in group), score, around(place for _, place in group)) for _, group in sorted(groups.items())]


def cell_align(box, items, column):
    left, _, right, _ = around(item[2] for item in items)
    before, after, width = left - box[0], box[2] - right, box[2] - box[0]
    if width <= 0 or before < width * 0.12:
        return ''
    if after < before * 0.45:
        return 'right'
    return 'center' if abs(before - after) < width * 0.12 else 'right' if column and after < before * 0.7 else ''


def middle_of(item):
    return (item[2][1] + item[2][3]) / 2


def apart(items):
    rows = rows_of(items)
    return len(rows) == 1 and all(after[2][0] - before[2][2] > height_of(before) * 0.5 for before, after in zip(rows[0], rows[0][1:]))


def matched_rows(cells, held):
    for row in {cell.row for cell in cells}:
        line = sorted((cell for cell in cells if cell.row == row), key=lambda cell: cell.column)
        single = [cell for cell in line if cell.row_span == 1]
        if not single or all(held[cell.row, cell.column] for cell in line):
            continue
        top, bottom = single[0].box[1], single[0].box[3]
        found = [(place, item) for place, items in held.items() for item in items if top <= middle_of(item) <= bottom]
        if len(found) != len(line) or not apart([item for _, item in found]):
            continue
        for place, item in found:
            held[place].remove(item)
        for cell, (_, item) in zip(line, sorted(found, key=lambda entry: entry[1][2][0])):
            held[cell.row, cell.column].append(item)


def parted_cells(cells, held):
    starts = {cell.column: cell.box[0] for cell in cells}
    made = []
    for cell in cells:
        items, count = held[cell.row, cell.column], cell.column_span
        columns = range(cell.column, cell.column + count)
        if count == 1 or cell.row_span > 1 or len(items) != count or not apart(items) or any(column not in starts for column in columns):
            made.append(cell)
            continue
        ends = [*(starts[column] for column in columns[1:]), cell.box[2]]
        for column, end, item in zip(columns, ends, sorted(items, key=lambda item: item[2][0])):
            made.append(replace(cell, column=column, column_span=1, box=(starts[column], cell.box[1], end, cell.box[3])))
            held[cell.row, column] = [item]
    return made


def table_block(cells, items, page_box, score):
    boxes = {(cell.row, cell.column): cell.box for cell in cells}
    held = {place: [] for place in boxes}
    edges = sorted({cell.box[0] for cell in cells} - {min(cell.box[0] for cell in cells)})
    for item in items:
        for part in split_by_columns(item, [edge for edge in edges if crossed(part_row(item, cells), edge)]):
            held[max(boxes, key=lambda place: closeness(part[2], boxes[place]))].append(part)
    matched_rows(cells, held)
    cells = parted_cells(cells, held)
    heads = header_rows(cells, held)
    made = []
    for cell in sorted(cells, key=lambda cell: (cell.row, cell.column)):
        inside = held[cell.row, cell.column]
        blocks = []
        if inside:
            block = text_block(rows_of(inside), 'paragraph', page_box)
            block.marker = ''
            block.align = cell_align(cell.box, inside, cell.column)
            blocks = [block]
        made.append(Cell(cell.row, cell.column, cell.row_span, cell.column_span, cell.row < heads, blocks, page_box(cell.box)))
    align_columns(made)
    even_sizes(made)
    return Block('', 'table', page_box(around(boxes.values())), cells=made, score=score)


def part_row(item, cells):
    return [cell for cell in cells if cell.box[1] <= middle_of(item) <= cell.box[3]]


def crossed(cells, edge):
    return any(abs(cell.box[0] - edge) < 1 for cell in cells)


def closeness(box, place):
    overlap = shared(box, place)
    if overlap:
        return overlap
    across = max(place[0] - box[2], box[0] - place[2], 0)
    down = max(place[1] - box[3], box[1] - place[3], 0)
    return -(across + down)


def header_rows(cells, held):
    def numeric(cell):
        text = ' '.join(item[0] for item in held[cell.row, cell.column])
        return bool(NUMERIC.fullmatch(text))

    rows = max(cell.row + cell.row_span for cell in cells)
    first = [cell for cell in cells if cell.row == 0]
    heads = max(cell.row_span for cell in first)
    if any(numeric(cell) for cell in first) or not any(numeric(cell) for cell in cells if cell.row >= heads):
        return 0
    return heads if heads < rows else 0


def align_columns(cells):
    columns = {}
    for cell in cells:
        if cell.column_span == 1 and not cell.header and cell.blocks:
            columns.setdefault(cell.column, []).append(cell.blocks[0])
    for blocks in columns.values():
        common = Counter(block.align for block in blocks).most_common(1)[0][0]
        for block in blocks:
            block.align = common


def even_sizes(cells):
    blocks = [block for cell in cells for block in cell.blocks]
    size = median(block.size for block in blocks) if blocks else None
    for block in blocks:
        block.size = size


def place_edges(blocks, height):
    body = [block for block in blocks if block.kind not in EDGE_KINDS and block.box]
    first, last = min((block.box[1] for block in body), default=height), max((block.box[3] for block in body), default=0)
    for block in blocks:
        if block.kind not in EDGE_KINDS:
            continue
        slack = (block.box[3] - block.box[1]) * 0.3
        above = block.box[3] <= min(first + slack, height * TOP)
        below = block.box[1] >= max(last - slack, height * BOTTOM)
        if block.kind == 'header' and not above or block.kind != 'header' and not (below or block.kind == 'page_number' and above):
            block.kind = 'paragraph'


def with_orphans(blocks, orphans):
    for orphan in sorted(orphans, key=lambda block: (block.box[1], block.box[0])):
        middle = (orphan.box[1] + orphan.box[3]) / 2
        spot = 0
        for index, block in enumerate(blocks):
            beside = min(block.box[2], orphan.box[2]) > max(block.box[0], orphan.box[0])
            if beside and block.box[3] <= middle or block.box[1] <= middle <= block.box[3] and block.box[2] <= orphan.box[0]:
                spot = index + 1
        blocks.insert(spot, orphan)
    return blocks


def list_items(blocks):
    index = 0
    while index < len(blocks):
        marker = blocks[index].marker if blocks[index].kind == 'paragraph' else ''
        end = index + 1
        while marker and end < len(blocks) and blocks[end].kind == 'paragraph' and blocks[end].marker and same_list(blocks[end - 1].marker, blocks[end].marker):
            end += 1
        if marker and (end - index > 1 or marker == '•'):
            for block in blocks[index:end]:
                block.kind, block.list_kind = 'list_item', 'number' if marker[0].isdigit() else 'bullet'
                block.spans = without_marker(block.spans, block.marker)
            size = median(block.size for block in blocks[index:end])
            for block in blocks[index:end]:
                block.size = size
        elif marker:
            blocks[index].marker = ''
        index = end


def same_list(one, two):
    if one[0].isdigit() and two[0].isdigit():
        return one[-1] == two[-1] and int(two[:-1]) == int(one[:-1]) + 1
    return one == two


def neighbours(block, blocks):
    return [other for other in blocks if other is not block and other.box and min(other.box[3], block.box[3]) > max(other.box[1], block.box[1])
            and (other.box[0] >= block.box[2] or other.box[2] <= block.box[0])]


def align_blocks(blocks, width):
    placed = [block for block in blocks if block.box and block.kind not in EDGE_KINDS]
    if not placed:
        return
    page = around(block.box for block in placed)
    narrow = [block for block in placed if neighbours(block, placed)]
    for block in blocks:
        if not block.box or block.cells or block.kind == 'list_item':
            continue
        left, right = (0, width) if block.kind in EDGE_KINDS else (page[0], page[2])
        if block in narrow or any(min(block.box[2], other.box[2]) - max(block.box[0], other.box[0]) > (block.box[2] - block.box[0]) * 0.5 and other.box[2] - other.box[0] < width * 0.6 for other in narrow) and block.box[2] - block.box[0] < width * 0.6:
            column = [other.box for other in narrow if min(block.box[2], other.box[2]) > max(block.box[0], other.box[0])]
            left, right = min([block.box[0], *(box[0] for box in column)]), max([block.box[2], *(box[2] for box in column)])
        before, after, room = block.box[0] - left, right - block.box[2], right - left
        if before > room * 0.06 and abs(before - after) < room * 0.04:
            block.align = 'center'
        elif before > room * 0.3 and (page[2] - block.box[2] if block.kind in EDGE_KINDS else after) < room * 0.02:
            block.align = 'right'


def column_count(blocks, width):
    wide = [block for block in blocks if block.kind == 'paragraph' and block.box and block.box[2] - block.box[0] > width * 0.2 and len(block.spans) >= 3]
    most = 1
    for block in wide:
        starts = []
        for other in sorted(neighbours(block, wide), key=lambda other: other.box[0]):
            if not starts or other.box[0] > starts[-1] + width * 0.1:
                starts.append(other.box[0])
        most = max(most, 1 + len(starts))
    return most


def build_page(number, items, regions, picture, frame, store, read_table, partial=False, equations=None, drawn=False):
    (width, height), page_box = frame.sheet()[0], frame.on_page
    items = without_strangers(items)
    if equations:
        items, regions = equations.settled(items, regions)
    owned = owners(items, regions)
    if items and not partial and len(owned) < len(items) * ENOUGH:
        regions, owned = [], {}
    blocks = []
    for index, region in enumerate(regions):
        lines = [items[place] for place, owner in owned.items() if owner == index]
        kind = KINDS.get(region.label, 'paragraph')
        if region.label == 'table' and lines:
            cells = read_table(picture, region.box)
            if cells:
                cells = grids.finer(picture, without_creases(picture, cells, lines), lines)
                lines = grids.parted_items(picture, cells, lines)
                lines = equations.in_cells(lines, cells) if equations else lines
                blocks.append(table_block(cells, lines, page_box, region.score))
                continue
        if region.label in PICTURES and not (lines and area(region.box) > PAPER * picture.shape[0] * picture.shape[1]):
            shown = picture_block(number, index, region, picture, frame, store)
            blocks.append(shown)
            kind = 'paragraph'
            if drawn and shown.picture and drawings.is_drawing(region, lines, picture):
                drawings.labelled(shown, lines)
                continue
        if lines:
            blocks += text_blocks(lines, kind, page_box)
    loose = [item for place, item in enumerate(items) if place not in owned]
    blocks = with_orphans(blocks, plain_blocks(loose, page_box)) if regions else plain_blocks(loose, page_box)
    if partial or not regions:
        guess_headings(blocks)
    place_edges(blocks, height)
    list_items(blocks)
    align_blocks(blocks, width)
    for order, block in enumerate(blocks):
        block.id, block.order = f'p{number}-b{order}', order
        for place, cell in enumerate(block.cells):
            for part, inner in enumerate(cell.blocks):
                inner.id, inner.parent = f'{block.id}-c{place}-{part}', block.id
    page = Page(number, width, height, to_source=frame.page_to_source(), columns=column_count(blocks, width), blocks=blocks)
    if equations:
        equations.settle(page, store)
    return page


def picture_block(number, index, region, picture, frame, store):
    piece = frame.piece(region.box)
    piece = cut(picture, region.box)[0] if piece is None else piece
    name = ''
    if min(piece.shape[:2]) >= 4:
        name = store.add_picture(f'p{number}-r{index}.jpg', cv2.imencode('.jpg', piece, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes())
    kind = KINDS.get(region.label, 'picture')
    return Block('', kind, frame.on_page(region.box), picture=name, score=region.score)


def heading_levels(document):
    headings = [block for _, block in document.blocks() if block.kind == 'heading' and block.size]
    first = 2 if any(block.kind == 'title' for _, block in document.blocks()) else 1
    level, limit = first - 1, None
    for block in sorted(headings, key=lambda block: -block.size):
        if limit is None or block.size * SAME_SIZE < limit:
            level, limit = level + 1, block.size
        block.level = min(level, 6)
    depths = {}
    for block in headings:
        found = OUTLINE.match(block.text)
        if found:
            depths.setdefault(found[1].count('.'), []).append(block)
    for blocks in depths.values():
        common = min(block.level for block in blocks)
        for block in blocks:
            block.level = common
    for _, block in document.blocks():
        if block.kind == 'title':
            block.level = 1
