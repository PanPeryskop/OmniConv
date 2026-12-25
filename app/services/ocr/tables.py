from dataclasses import dataclass, replace

import cv2

from . import strips
from .build import cut
from .models import page_models

SMALLEST = 12
RULED = 0.6
DARKER = 40
SAME_EDGE = 0.04


@dataclass
class Place:
    row: int
    column: int
    row_span: int
    column_span: int
    box: tuple


def places_in(piece):
    if min(piece.shape[:2]) < SMALLEST:
        return []
    with page_models.busy:
        table = page_models.tables().read(piece.copy())
    if table.n_rows < 2 or table.n_cols < 2:
        return []
    return [Place(cell.row, cell.col, cell.row_span, cell.col_span, tuple(cell.box)) for cell in table.cells]


def shifted(places, across, down, rows=0):
    return [replace(place, row=place.row + rows, box=(place.box[0] + across, place.box[1] + down, place.box[2] + across, place.box[3] + down)) for place in places]


def row_cuts(piece):
    length = round(piece.shape[1] * strips.SHAPE)
    gray = cv2.cvtColor(piece, cv2.COLOR_BGR2GRAY)
    ruled, ink = (gray < float(gray.max()) - DARKER).mean(axis=1) > RULED, strips.ink_along(piece, True)
    cuts, start = [], 0
    while len(ink) - start > length:
        first, last = start + int(length * strips.EARLIEST), start + length
        lines = [y for y in range(first, last) if ruled[y]]
        start = lines[-1] if lines else strips.quiet_place(ink, first, last)[0]
        cuts.append(start)
    return cuts


def column_edges(places):
    return [min(place.box[0] for place in places if place.column == column) for column in sorted({place.column for place in places})]


def long_table(piece):
    edges = [0, *row_cuts(piece), len(piece)]
    parts = [places_in(piece[top:bottom]) for top, bottom in zip(edges, edges[1:])]
    if not all(parts):
        return []
    starts, slack = [column_edges(places) for places in parts], piece.shape[1] * SAME_EDGE
    if any(len(other) != len(starts[0]) or any(abs(one - two) > slack for one, two in zip(other, starts[0])) for other in starts):
        return []
    ends, made, rows = [*starts[0], piece.shape[1]], [], 0
    for top, places in zip(edges, parts):
        level = [replace(place, box=(ends[place.column], place.box[1], ends[place.column + place.column_span], place.box[3])) for place in places]
        made += shifted(level, 0, top, rows)
        rows += max(place.row + place.row_span for place in places)
    return made


def read_table(picture, box):
    if not page_models.reads_tables():
        return []
    piece, left, top = cut(picture, box)
    long = picture.shape[0] >= picture.shape[1] * strips.LONG and piece.shape[0] > picture.shape[1] * strips.SHAPE
    return shifted(long and long_table(piece) or places_in(piece), left, top)
