import re
from dataclasses import replace
from statistics import median

import cv2

from .creases import REAL_LINE, line_depth
from .order import height_of

NUMBER = re.compile(r'[^\w]{0,2}\d[\d\s.,:/%-]*[^\w]{0,2}')
CHANGE = re.compile(r'\s+|(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)')
INSIDE = 0.3
NEAR_CHARACTERS = 2.5
SAME_LINE = 0.5
WIDE_GAP = 1.0
FEWEST = 2
STEP = 12


def middle(item):
    return (item[2][1] + item[2][3]) / 2


def center(item):
    return (item[2][0] + item[2][2]) / 2


def gray_of(picture):
    return cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY) if picture.ndim == 3 else picture


def inside(items, box):
    return [item for item in items if box[0] <= center(item) <= box[2] and box[1] <= middle(item) <= box[3]]


def divided(item, edge):
    text, score, (x0, y0, x1, y1) = item
    wanted = len(text) * (edge - x0) / (x1 - x0)
    cuts = [found.span() for found in CHANGE.finditer(text) if 0 < found.start() and found.end() < len(text)]
    start, end = min(cuts, key=lambda cut: abs(sum(cut) / 2 - wanted) + (cut[0] == cut[1] and text[cut[0] - 1].isalpha()), default=(0, 0))
    if not end or abs((start + end) / 2 - wanted) > NEAR_CHARACTERS:
        return [item]
    return [(text[:start], score, (x0, y0, edge, y1)), (text[end:], score, (edge, y0, x1, y1))]


def parted_items(picture, cells, items):
    gray, made = gray_of(picture), []
    for item in items:
        margin = height_of(item) * INSIDE
        row = [cell for cell in cells if cell.box[1] <= middle(item) <= cell.box[3]]
        edges = [cell.box[0] for cell in row if item[2][0] + margin < cell.box[0] < item[2][2] - margin]
        parts = [item]
        for edge in sorted(edges):
            if len(parts[-1][0]) > 1 and line_depth(gray, edge, [(item[2][1], item[2][3])]) >= REAL_LINE:
                parts[-1:] = divided(parts[-1], edge)
        made += parts
    return made


def ruled_between_rows(picture, cells):
    turned = cv2.transpose(gray_of(picture))
    last = max(cell.row + cell.row_span for cell in cells)
    for row in range(2, last):
        starts = [cell for cell in cells if cell.row == row]
        if starts and all(line_depth(turned, cell.box[1], [(cell.box[0], cell.box[2])]) >= REAL_LINE for cell in starts):
            return True
    return False


def ruled_between_columns(picture, cells):
    gray = gray_of(picture)
    edges = {cell.column: cell.box[0] for cell in cells if cell.column}
    rows = sorted({(cell.box[1], cell.box[3]) for cell in cells if cell.row})
    return any(line_depth(gray, edge, rows) >= REAL_LINE for edge in edges.values())


def row_starts(first, second):
    numbers = next((lines for lines in (second, first) if len(lines) >= FEWEST and all(NUMBER.fullmatch(item[0].strip()) for item in lines)), None)
    if not numbers:
        return []
    others = first if numbers is second else second
    starts = [middle(item) for item in numbers]
    for item in others:
        near = min((abs(middle(item) - middle(number)) for number in numbers))
        if near > height_of(item) * SAME_LINE and not item[0][:1].islower():
            starts.append(middle(item))
    return sorted(starts)


def slant(starts, items):
    return median(min((middle(item) - start for item in items), key=abs) for start in starts) if items else 0


def several_rows(line, items):
    line = sorted(line, key=lambda cell: cell.column)
    held = [sorted(inside(items, cell.box), key=middle) for cell in line]
    starts = row_starts(*held[:2])
    if len(starts) < FEWEST or any(after - before < height_of(held[0][0] if held[0] else held[1][0]) * SAME_LINE for before, after in zip(starts, starts[1:])):
        return [line]
    half, made = median(after - before for before, after in zip(starts, starts[1:])) / 2, []
    shifts = [slant(starts, own) for own in held]
    for number, start in enumerate(starts):
        row = []
        for cell, shift in zip(line, shifts):
            top = cell.box[1] if not number else start + shift - half * 0.8
            bottom = cell.box[3] if number == len(starts) - 1 else starts[number + 1] + shift - half * 0.8
            row.append(replace(cell, row=cell.row + number, box=(cell.box[0], top, cell.box[2], bottom)))
        made.append(row)
    return made


def more_rows(picture, cells, items):
    columns = {cell.column for cell in cells}
    if len(columns) < 2 or any(cell.row_span > 1 or cell.column_span > 1 for cell in cells) or ruled_between_rows(picture, cells) or ruled_between_columns(picture, cells):
        return cells
    made, added = [], 0
    for row in sorted({cell.row for cell in cells}):
        line = [replace(cell, row=row + added) for cell in cells if cell.row == row]
        rows = several_rows(line, items) if len(line) == len(columns) else [line]
        made += [cell for part in rows for cell in part]
        added += len(rows) - 1
    return made


def column_gap(cells, items):
    pairs = []
    for cell in cells:
        own = sorted(inside(items, cell.box), key=center)
        if len(own) < 2:
            continue
        before, after = own[0], own[-1]
        if len(own) > 2 or abs(middle(before) - middle(after)) > height_of(before) * SAME_LINE or after[2][0] - before[2][2] < height_of(before) * WIDE_GAP or not all(NUMBER.fullmatch(item[0].strip()) for item in own):
            return None
        pairs.append((before[2][2], after[2][0]))
    if len(pairs) < FEWEST:
        return None
    left, right = max(end for end, _ in pairs), min(start for _, start in pairs)
    return (left, right) if left < right else None


def line_inside(gray, left, right, rows):
    found = [(line_depth(gray, x, rows), x) for x in range(round(left) - STEP, round(right) + STEP, STEP)]
    depth, x = max(found, key=lambda entry: entry[0], default=(0, 0))
    return x if depth >= REAL_LINE else None


def split_column(cells, column, edge, items):
    made = []
    for cell in cells:
        if cell.column > column:
            made.append(replace(cell, column=cell.column + 1))
        elif cell.column + cell.column_span <= column:
            made.append(cell)
        elif cell.column_span > 1 or any(item[2][0] + height_of(item) * INSIDE < edge < item[2][2] - height_of(item) * INSIDE for item in inside(items, cell.box)):
            made.append(replace(cell, column_span=cell.column_span + 1))
        else:
            made += [replace(cell, box=(*cell.box[:2], edge, cell.box[3])), replace(cell, column=column + 1, box=(edge, *cell.box[1:]))]
    return made


def more_columns(picture, cells, items):
    gray, column = gray_of(picture), 0
    while column < max(cell.column + cell.column_span for cell in cells):
        own = [cell for cell in cells if cell.column == column and cell.column_span == 1]
        gap = column_gap(own, items)
        if gap:
            edge = line_inside(gray, *gap, [(cell.box[1], cell.box[3]) for cell in own]) or sum(gap) / 2
            cells = split_column(cells, column, edge, items)
        column += 1
    return cells


def finer(picture, cells, items):
    return more_columns(picture, more_rows(picture, cells, items), items)
