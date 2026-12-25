from dataclasses import dataclass, field as made

import cv2
import numpy
import pymupdf

from .fields import Field
from .layout import BOXES, FILL_RE, inside, page_lines, read_pieces

ZOOM = 3.0
LIGHT = 246
BIG = 0.35
SMALL = 24
LOW, SHORT = 9, 5
FREE_ROOM = 8.5
TALLEST = 420
COMB_GAP = 6
COMB_CELLS = 3
TICK = (2.5, 14)
TICK_STEP = (7, 22)
WIDEST_LINE = 0.72
CROWDED, UNDERLINED = 0.5, 0.35
UNEVEN = 1.4
UNITS = {'zl', 'z1', 'zt', 'z', 'zł', 'gr', '%', 'pln', 'eur', 'm2', 'm²', 'ha', ',', 'zł,', 'gr,', '€', 'usd', 'szt', 'szt.'}


@dataclass
class Sheet:
    width: float
    height: float
    pieces: list
    across: list
    down: list
    gray: object
    fills: list = made(default_factory=list)
    boxes: list = made(default_factory=list)
    light: int = LIGHT


def add_segment(across, down, one, two):
    if abs(one.y - two.y) < 0.8 and abs(one.x - two.x) > 1.5:
        across.append((min(one.x, two.x), one.y, max(one.x, two.x)))
    elif abs(one.x - two.x) < 0.8 and abs(one.y - two.y) > 1.5:
        down.append((one.x, min(one.y, two.y), max(one.y, two.y)))


def add_box(across, down, box):
    if box.height <= 1.6 and box.width > 1.5:
        across.append((box.x0, (box.y0 + box.y1) / 2, box.x1))
    elif box.width <= 1.6 and box.height > 1.5:
        down.append(((box.x0 + box.x1) / 2, box.y0, box.y1))
    else:
        across += [(box.x0, box.y0, box.x1), (box.x0, box.y1, box.x1)]
        down += [(box.x0, box.y0, box.y1), (box.x1, box.y0, box.y1)]


def drawn_lines(page):
    across, down = [], []
    for drawing in page.get_drawings():
        color, fill = drawing.get('color'), drawing.get('fill')
        if color is None and fill and min(fill) > 0.97:
            continue
        for item in drawing['items']:
            if item[0] == 'l':
                add_segment(across, down, item[1], item[2])
            elif item[0] == 're' and (color is not None or fill):
                add_box(across, down, pymupdf.Rect(item[1]).normalize())
            elif item[0] == 'qu':
                add_box(across, down, item[1].rect)
    return across, down


def blanks_in(lines):
    fills, boxes = [], []
    for chars in lines:
        text = ''.join(char.text for char in chars)
        for match in FILL_RE.finditer(text):
            blank = [char.rect for char in chars[match.start():match.end()] if not char.text.isspace()]
            area = pymupdf.Rect(blank[0])
            for rect in blank:
                area |= rect
            if area.width >= 14:
                fills.append((area, match.group()))
        boxes += [char.rect for char in chars if char.text in BOXES]
    return fills, boxes


def gray_of(page):
    picture = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), colorspace=pymupdf.csGRAY, annots=False)
    return numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.stride)[:, :picture.width]


def sheet_of(page):
    across, down = drawn_lines(page)
    fills, boxes = blanks_in(page_lines(page))
    return Sheet(page.rect.width, page.rect.height, read_pieces(page), across, down, gray_of(page), fills, boxes)


def closed_cells(sheet):
    width, height = int(sheet.width * ZOOM) + 2, int(sheet.height * ZOOM) + 2
    mask = numpy.zeros((height, width), numpy.uint8)
    for x0, y, x1 in sheet.across:
        cv2.line(mask, (round(x0 * ZOOM), round(y * ZOOM)), (round(x1 * ZOOM), round(y * ZOOM)), 255, 2)
    for x, y0, y1 in sheet.down:
        cv2.line(mask, (round(x * ZOOM), round(y0 * ZOOM)), (round(x * ZOOM), round(y1 * ZOOM)), 255, 2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, numpy.ones((4, 4), numpy.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(255 - mask, connectivity=4)
    for x, y, across, down, area in stats[1:count]:
        if across * down and area / (across * down) >= 0.9 and min(across, down) >= SHORT * ZOOM and across * down <= BIG * width * height:
            yield pymupdf.Rect(x / ZOOM, y / ZOOM, (x + across) / ZOOM, (y + down) / ZOOM)


def is_light(sheet, area):
    part = sheet.gray[int(area.y0 * ZOOM) + 3:int(area.y1 * ZOOM) - 3, int(area.x0 * ZOOM) + 3:int(area.x1 * ZOOM) - 3]
    return bool(part.size) and float(numpy.median(part)) >= sheet.light


def as_field(kind, area, cells=0, cell=None):
    return Field('', kind, rect=tuple(area), cells=cells, area=tuple(cell) if cell else ())


def small_fields(cells):
    cells, used, found = sorted(cells, key=lambda area: (round(area.y0 / 3), area.x0)), set(), []
    for index, cell in enumerate(cells):
        if index in used:
            continue
        run = [index]
        for other in range(index + 1, len(cells)):
            last, area = cells[run[-1]], cells[other]
            if other not in used and abs(area.y0 - last.y0) < 2 and abs(area.height - last.height) < 2 and -1 < area.x0 - last.x1 < COMB_GAP:
                run.append(other)
        used |= set(run)
        if len(run) >= COMB_CELLS:
            area = pymupdf.Rect(cell)
            for number in run:
                area |= cells[number]
            found.append(as_field('text', area, len(run)))
            continue
        used -= set(run[1:])
        if 0.7 < cell.width / cell.height < 1.4 and cell.width <= 18:
            found.append(as_field('check', cell))
        elif cell.height >= LOW and cell.width >= 14:
            found.append(as_field('text', cell, cell=cell))
    return found


def cell_fields(sheet, cells, found):
    made = []
    for cell in cells:
        texts = [piece for piece in sheet.pieces if inside(piece, cell)]
        if cell.height < LOW or any((area & cell).get_area() > 0.5 * area.get_area() for area, _ in sheet.fills) or any(pymupdf.Rect(item.rect) in cell for item in found):
            continue
        if any((box & cell).get_area() > 0.5 * box.get_area() for box in sheet.boxes):
            continue
        if not texts:
            if cell.width >= 16 and cell.height < TALLEST:
                made.append(as_field('text', cell, cell=cell))
            continue
        units = [piece for piece in texts if piece.text.casefold() in UNITS and piece.rect.x0 > (cell.x0 + cell.x1) / 2]
        right = min((piece.rect.x0 for piece in units), default=cell.x1 - 1)
        bottom = max((piece.rect.y1 for piece in texts if piece not in units), default=cell.y1)
        words = sum(len(piece.text.split()) for piece in texts)
        if cell.y1 - bottom >= FREE_ROOM and cell.width >= 25 and words <= 30:
            made.append(as_field('text', pymupdf.Rect(cell.x0 + 1, bottom, right, cell.y1), cell=cell))
        elif len(texts) == 1 and texts[0].text.casefold() in UNITS and cell.width >= 35:
            made.append(as_field('text', pymupdf.Rect(cell.x0 + 1, cell.y0, texts[0].rect.x0, cell.y1), cell=cell))
    return made


def overlap(one, two):
    both = pymupdf.Rect(one) & pymupdf.Rect(two)
    return 0 if both.is_empty else both.get_area()


def even(places):
    steps = [after - before for before, after in zip(places, places[1:], strict=False)]
    return max(steps) < UNEVEN * min(steps)


def comb_runs(sheet):
    rows = {}
    for x, top, bottom in sheet.down:
        if TICK[0] <= bottom - top <= TICK[1]:
            rows.setdefault(round(bottom / 2), []).append((x, bottom))
    for row in rows.values():
        places = sorted({round(x, 1) for x, _ in row})
        run = places[:1]
        for x in [*places[1:], float('inf')]:
            if TICK_STEP[0] <= x - run[-1] <= TICK_STEP[1]:
                run.append(x)
            elif x - run[-1] >= 2:
                if len(run) >= COMB_CELLS and even(run):
                    yield pymupdf.Rect(run[0], row[0][1] - 13, run[-1], row[0][1]), len(run) - 1
                run = [x]


def comb_fields(sheet, found):
    for area, cells in comb_runs(sheet):
        size = area.get_area()
        taken = any(item.cells and overlap(item.rect, area) > 0.3 * size or item.kind == 'check' and overlap(item.rect, area) > 0.3 * size for item in found)
        if taken or written_over(sheet, area) or covered(sheet, area):
            continue
        under = [item for item in found if item.kind == 'text' and overlap(item.rect, area) > 0.4 * size]
        found[:] = [item for item in found if item not in under]
        found.append(as_field('text', area, cells, pymupdf.Rect(under[0].area) if under and under[0].area else None))


def written_over(sheet, area):
    return any(overlap(piece.rect, area) > 0.45 * piece.rect.get_area() for piece in sheet.pieces)


def covered(sheet, area, share=CROWDED):
    return sum(overlap(piece.rect, area) for piece in sheet.pieces) > share * area.get_area()


def fill_fields(sheet):
    for area, text in sheet.fills:
        if written_over(sheet, area + (0, -8, 0, 0)):
            continue
        cells = text.count('|') - 1 if '|' in text else text.count('\u2534') + 1 if '\u2534' in text else 0
        yield as_field('text', pymupdf.Rect(area.x0, area.y1 - max(12, area.height), area.x1, area.y1), max(0, cells))


def is_box_edge(sheet, x0, y, x1):
    sides = [(x, top, bottom) for x, top, bottom in sheet.down if abs(x - x0) < 2 or abs(x - x1) < 2]
    if any(top < y - 3 and bottom > y - 2 for _, top, bottom in sides):
        return True
    return all(any(abs(x - end) < 2 and abs(top - y) < 3 and bottom > y + 8 for x, top, bottom in sides) for end in (x0, x1))


def underline_fields(sheet, found):
    merged = []
    for x0, y, x1 in sorted(sheet.across, key=lambda line: (round(line[1]), line[0])):
        if merged and abs(merged[-1][1] - y) < 1 and x0 - merged[-1][2] < 3:
            merged[-1][2] = max(merged[-1][2], x1)
        else:
            merged.append([x0, y, x1])
    for x0, y, x1 in merged:
        area = pymupdf.Rect(x0, y - 13, x1, y)
        if not 25 <= x1 - x0 <= WIDEST_LINE * sheet.width or y < 20:
            continue
        if any((pymupdf.Rect(item.rect) + (-2, -2, 2, 2)).intersects(area) for item in found):
            continue
        if is_box_edge(sheet, x0, y, x1) or written_over(sheet, area + (0, 2, 0, -1)) or covered(sheet, area, UNDERLINED):
            continue
        yield as_field('text', area)


def find_fields(sheet):
    light = [cell for cell in closed_cells(sheet) if is_light(sheet, cell)]
    small = [cell for cell in light if cell.width <= SMALL and cell.height <= SMALL and not any(inside(piece, cell) for piece in sheet.pieces)]
    found = small_fields(small)
    found += cell_fields(sheet, [cell for cell in light if cell not in small], found)
    comb_fields(sheet, found)
    found += fill_fields(sheet)
    found += list(underline_fields(sheet, found))
    found += [as_field('check', box) for box in sheet.boxes]
    kept = []
    for item in found:
        if not any(overlap(other.rect, item.rect) > 0.7 * pymupdf.Rect(item.rect).get_area() for other in kept):
            kept.append(item)
    return kept
