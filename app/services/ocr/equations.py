import re
from dataclasses import dataclass, replace
from operator import itemgetter
from statistics import median

import cv2
import numpy

from ..formulas.signs import RAISED
from ..pages import Span
from . import formula
from .layout import area, shared

EQUATION = 'equation'
FIRST_MARK = 0xE000
MARKS = re.compile('[\ue000-\uf8ff]')
INSIDE = 0.55
first = itemgetter(0)
MARGIN = 4
LINE_BOX = 1.4
ROW_SLACK = 0.35
TEXTS = {'text', 'paragraph_title', 'content', 'figure_title'}
LONGEST_LINE = 90
RUBBLE = re.compile(r'\d∞|∞\d|\(\)')
EMPTY = re.compile(r'\(\)')
RAW_MATH = re.compile(r'[=+()/∞^]')
PACKING = re.compile(r'[\s()/]')
SHORT_NUMBER = re.compile(r'\d{1,3}')
RAISED_SIGNS = re.compile(f'[{"".join(chr(code) for code in RAISED.values())}]')
MATH = re.compile(r'[=+−≤≥<>≈·×√∑∏^/|]|-')
CLOSING = re.compile(r'[,.;:!?)\]]')


@dataclass
class Equation:
    text: str
    outline: str
    score: float
    box: tuple
    piece: numpy.ndarray


def crop_box(box, picture, margin=MARGIN):
    height, width = picture.shape[:2]
    return max(0, round(box[0]) - margin), max(0, round(box[1]) - margin), min(width, round(box[2]) + margin), min(height, round(box[3]) + margin)


def bands(ink, letter):
    rows = numpy.flatnonzero(ink.any(axis=1))
    if not len(rows):
        return []
    breaks = numpy.flatnonzero(numpy.diff(rows) > letter * formula.REACH)
    starts, ends = [rows[0], *rows[breaks + 1]], [*rows[breaks], rows[-1]]
    return [(int(start), int(end) + 1) for start, end in zip(starts, ends)]


def row_middles(items, cells):
    found = {}
    for item in items:
        x, y = (item[2][0] + item[2][2]) / 2, (item[2][1] + item[2][3]) / 2
        for cell in cells:
            if cell.row_span == 1 and cell.box[0] <= x <= cell.box[2] and cell.box[1] <= y <= cell.box[3]:
                found.setdefault(cell.row, []).append(((cell.column, x), y))
    return {row: median(y for _, y in sorted(places)[:2]) for row, places in found.items()}


class Equations:
    def __init__(self, picture, frame, read):
        self.picture, self.frame, self.read = picture, frame, read
        self.held = []

    def crop(self, box, margin=MARGIN):
        x0, y0, x1, y1 = crop_box(box, self.picture, margin)
        return self.picture[y0:y1, x0:x1], (x0, y0, x1, y1)

    def studied(self, box, margin=MARGIN):
        crop, place = self.crop(box, margin)
        found = formula.study(crop) if min(crop.shape[:2], default=0) >= 8 else None
        return found, place

    def hold(self, found, reading, place, piece=None):
        if EMPTY.search(reading.text):
            reading = formula.Reading(*(EMPTY.sub(f'({formula.UNREAD})', text) if isinstance(text, str) else 0.0 for text in (reading.text, reading.score, reading.outline)))
        piece = self.frame.piece(place) if piece is None else piece
        piece = self.picture[place[1]:place[3], place[0]:place[2]] if piece is None else piece
        self.held.append(Equation(reading.text, reading.outline, reading.score, tuple(float(value) for value in place), piece))
        middle, half = (place[1] + place[3]) / 2, min((place[3] - place[1]) / 2, found.letter * LINE_BOX / 2)
        return chr(FIRST_MARK + len(self.held) - 1), reading.score, (float(place[0]), middle - half, float(place[2]), middle + half)

    def settled(self, items, regions):
        inline = [region for region in regions if region.label == 'inline_formula' and not any(shared(region.box, other.box) > area(region.box) / 2 for other in regions if other.label in ('table', 'display_formula'))]
        made = []
        for region in regions:
            if region.label == 'display_formula':
                items, label = self.displayed(items, region.box)
                region = replace(region, label=label)
            if region.label != 'inline_formula':
                made.append(region)
        for region in inline:
            items = self.in_line(items, region.box)
        items = self.in_text(items, made)
        return items, made

    def displayed(self, items, box):
        found, place = self.studied(box)
        own = [item for item in items if shared(item[2], box) > area(item[2]) * INSIDE]
        if found is None:
            return items, 'display_formula'
        if not found.stacked:
            if found.count('raised') and not any(RAISED_SIGNS.search(item[0]) for item in own):
                reading = found.read(self.read)
                if RAISED_SIGNS.search(reading.text) or '^' in reading.text:
                    return [item for item in items if item not in own] + [self.hold(found, reading, place)], EQUATION
            return items, 'text' if own else 'display_formula'
        return [item for item in items if item not in own] + [self.hold(found, found.read(self.read), place)], EQUATION

    def in_line(self, items, box):
        found, place = self.studied(box, 1)
        if found is None or not found.stacked and not found.count('raised'):
            return items
        middle = (box[1] + box[3]) / 2
        crossing = [item for item in items if shared(item[2], box) and item[2][1] < middle < item[2][3]]
        if not found.stacked and any(RAISED_SIGNS.search(item[0]) for item in crossing):
            return items
        reading = found.read(self.read)
        if not found.stacked:
            if not RAISED_SIGNS.search(reading.text):
                return items
            held = reading.text, reading.score, tuple(box)
        else:
            held = self.hold(found, reading, place)
        gone = [item for item in items if shared(item[2], box) > area(item[2]) * INSIDE]
        kept = [item for item in items if item not in gone]
        line = next((item for item in crossing if item not in gone), None)
        if line is None:
            return [*kept, held]
        return [self.joined(item, held, box) if item is line else item for item in kept]

    def joined(self, line, held, box):
        x0, y0, x1, y1 = line[2]
        sides = [(x0, y0, box[0], y1), (box[2], y0, x1, y1)]
        crops = [self.crop(side, 2)[0] if side[2] - side[0] > (y1 - y0) * 0.3 else None for side in sides]
        read = iter(self.read([crop for crop in crops if crop is not None]) if any(crop is not None for crop in crops) else [])
        (before, one), (after, two) = [next(read) if crop is not None else ('', 1.0) for crop in crops]
        before, after = before.strip(), after.strip()
        text = f'{before} {held[0]}{"" if CLOSING.match(after) else " "}{after}'.strip()
        return text, min(line[1], held[1], one, two), line[2]

    def fitted(self, cell, items, middles):
        x0, y0, x1, y1 = cell.box
        slack = (y1 - y0) * ROW_SLACK
        inside = [item[2] for item in items if x0 <= (item[2][0] + item[2][2]) / 2 <= x1 and y0 <= (item[2][1] + item[2][3]) / 2 <= y1]
        x1 = max([x1, *(item[2] + 2 for item in inside)])
        ends = []
        for edge, above, below in ((y0, cell.row - 1, cell.row), (y1, cell.row + cell.row_span - 1, cell.row + cell.row_span)):
            between = (middles[above] + middles[below]) / 2 if above in middles and below in middles else edge
            ends.append(between if abs(between - edge) <= slack else edge)
        crop, place = self.crop((x0 + 3, y0 - slack, x1 - 3, y1 + slack), 0)
        return formula.study(crop, [end - place[1] for end in ends]) if min(crop.shape[:2], default=0) >= 8 else None, place

    def in_text(self, items, regions):
        for region in regions:
            own = [item for item in items if shared(item[2], region.box) > area(item[2]) * INSIDE]
            if region.label not in TEXTS or not any('=' in item[0] or '∞' in item[0] for item in own) or max(map(len, map(first, own))) > LONGEST_LINE:
                continue
            items = self.in_bands(items, self.studied(region.box))
        return items

    def in_cells(self, items, cells):
        middles = row_middles(items, cells)
        for cell in cells:
            found, place = self.fitted(cell, items, middles)
            items = self.rubble(self.in_bands(items, (found, place)), found, place, cell.box)
        return items

    def rubble(self, items, found, whole, box):
        own = sorted((item for item in items if box[0] <= (item[2][0] + item[2][2]) / 2 <= box[2] and box[1] <= (item[2][1] + item[2][3]) / 2 <= box[3]), key=lambda item: item[2][0])
        if found is None or any(MARKS.search(item[0]) for item in own) or not any(RUBBLE.search(item[0]) for item in own):
            return items
        text = RUBBLE.sub(formula.UNREAD, ' '.join(item[0] for item in own))
        _, place = self.crop((min(item[2][0] for item in own), min(item[2][1] for item in own), max(item[2][2] for item in own), max(item[2][3] for item in own)), round(found.letter * 0.3))
        spot = max(place[0], whole[0]), max(place[1], whole[1]), min(place[2], whole[2]), min(place[3], whole[3])
        piece = found.alone[spot[1] - whole[1]:spot[3] - whole[1], spot[0] - whole[0]:spot[2] - whole[0]]
        return [item for item in items if item not in own] + [self.hold(found, formula.Reading(text, 0.0, text), spot, piece)]

    def in_bands(self, items, study):
        found, place = study
        if found is not None and found.stacked:
            for top, bottom in bands(found.ink, found.letter):
                inside, spot = found.between(top - 1, bottom + 1), place
                if inside is None or not inside.stacked or not inside.one_line:
                    continue
                marks = [mark.box for piece in inside.pieces for mark in piece.marks]
                left, high, right, low = min(box[0] for box in marks), min(box[1] for box in marks), max(box[2] for box in marks), max(box[3] for box in marks)
                spot = max(spot[0], spot[0] + left - MARGIN), max(spot[1], spot[1] + high - MARGIN), min(spot[2], spot[0] + right + MARGIN), min(spot[3], spot[1] + low + MARGIN)
                own = [item for item in items if not MARKS.search(item[0]) and place[0] <= (item[2][0] + item[2][2]) / 2 <= place[2] and min(item[2][3], spot[3]) - max(item[2][1], spot[1]) > (item[2][3] - item[2][1]) * 0.4]
                reading = inside.read(self.read)
                if not self.stands_out(own, reading) or not MATH.search(reading.text) or not any(sign.isdigit() for sign in reading.text):
                    continue
                piece = inside.alone[spot[1] - place[1]:spot[3] - place[1], spot[0] - place[0]:spot[2] - place[0]]
                items = [item for item in items if item not in own] + [self.hold(inside, reading, spot, piece)]
        return items

    @staticmethod
    def stands_out(own, reading):
        if not own:
            return '=' in reading.text
        if any(RAW_MATH.search(item[0]) for item in own):
            return True
        if len(own) > 1 and all(SHORT_NUMBER.fullmatch(item[0].strip()) for item in own):
            return sorted(''.join(item[0].strip() for item in own)) == sorted(PACKING.sub('', reading.text))
        return len(PACKING.sub('', reading.text)) > 2 * sum(len(item[0]) for item in own) + 4

    def settle(self, page, store):
        if not self.held:
            return
        for block in page.blocks:
            for inner in [inner for cell in block.cells for inner in cell.blocks] or [block]:
                if any(MARKS.search(span.text) for span in inner.spans):
                    self.placed(inner, page, store)

    def named(self, place, page, store):
        name = f'p{page.number}-f{place}.png'
        return store.add_picture(name, cv2.imencode('.png', self.held[place].piece)[1].tobytes())

    def placed(self, block, page, store):
        if len(block.spans) == 1 and len(block.spans[0].text.strip()) == 1 and not block.parent:
            place = ord(block.spans[0].text.strip()) - FIRST_MARK
            held = self.held[place]
            block.kind, block.picture, block.size, block.box = 'formula', self.named(place, page, store), None, self.frame.on_page(held.box)
            block.spans = [Span(held.text, box=block.box, score=held.score, outline=held.outline)]
            return
        spans = []
        for span in block.spans:
            at = 0
            for found in MARKS.finditer(span.text):
                if found.start() > at:
                    spans.append(replace(span, text=span.text[at:found.start()], readings=[]))
                place = ord(found[0]) - FIRST_MARK
                held = self.held[place]
                spans.append(Span(held.text, box=self.frame.on_page(held.box), score=held.score, picture=self.named(place, page, store), outline=held.outline))
                at = found.end()
            if at < len(span.text):
                spans.append(replace(span, text=span.text[at:]) if at else span)
        block.spans = spans
