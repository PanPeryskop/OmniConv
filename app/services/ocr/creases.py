from dataclasses import replace
from statistics import median

import cv2
import numpy

REACH = 0.012
STRIP = 6
INSET = 0.2
REAL_LINE = 24
FAINT = 0.25


def line_depth(gray, x, rows):
    reach = max(6, round(gray.shape[1] * REACH))
    left, right = max(0, round(x) - reach), min(gray.shape[1], round(x) + reach + 1)
    if right - left < 7:
        return 0.0
    depths = []
    for top, bottom in rows:
        inset = (bottom - top) * INSET
        for y in range(round(top + inset), round(bottom - inset) - STRIP + 1, STRIP):
            profile = gray[y:y + STRIP, left:right].mean(axis=0)
            if len(profile) == right - left:
                at = 2 + int(profile[2:-2].argmin())
                sides = numpy.median(profile[:at - 1]), numpy.median(profile[at + 2:])
                depths.append(min(sides) - float(profile[at]))
    return median(depths) if depths else 0.0


def edges_of(cells):
    edges = {}
    for cell in cells:
        edges.setdefault(cell.column, []).append((cell.box[0], cell.box[1], cell.box[3]))
        edges.setdefault(cell.column + cell.column_span, []).append((cell.box[2], cell.box[1], cell.box[3]))
    return {column: (median(x for x, _, _ in found), sorted({(top, bottom) for _, top, bottom in found})) for column, found in edges.items()}


def depths_of(picture, cells):
    gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY) if picture.ndim == 3 else picture
    return {column: line_depth(gray, x, rows) for column, (x, rows) in edges_of(cells).items()}


def is_crease(edge, depths):
    last = max(depths)
    inside = [depth for column, depth in depths.items() if column not in (0, edge, last)]
    others = inside or [depths[0], depths[last]]
    return 0 < edge < last and min(others) >= REAL_LINE and depths[edge] < min(others) * FAINT


def without_edge(cells, edge):
    made = []
    for cell in cells:
        if cell.column + cell.column_span == edge:
            after = next((other for other in cells if other.column == edge and other.row == cell.row), None)
            if after is None or after.row_span != cell.row_span:
                return None
            made.append(replace(cell, column_span=cell.column_span + after.column_span - 1, box=(*cell.box[:2], after.box[2], cell.box[3])))
        elif cell.column < edge < cell.column + cell.column_span:
            made.append(replace(cell, column_span=cell.column_span - 1))
        elif cell.column > edge:
            made.append(replace(cell, column=cell.column - 1))
        elif cell.column < edge:
            made.append(cell)
    return made


def empty_columns(cells, items):
    last = max(cell.column + cell.column_span for cell in cells)
    for column in range(last):
        own = [cell for cell in cells if cell.column == column and cell.column_span == 1]
        middles = [((item[2][0] + item[2][2]) / 2, (item[2][1] + item[2][3]) / 2) for item in items]
        if own and not any(cell.box[0] <= x <= cell.box[2] and cell.box[1] <= y <= cell.box[3] for cell in own for x, y in middles):
            yield column


def without_creases(picture, cells, items):
    while len({cell.column for cell in cells}) > 2:
        depths = depths_of(picture, cells)
        found = [edge for column in empty_columns(cells, items) for edge in (column, column + 1) if is_crease(edge, depths)]
        merged = without_edge(cells, min(found, key=depths.get)) if found else None
        if not merged:
            break
        cells = merged
    return cells
