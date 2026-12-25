import re
from dataclasses import dataclass, field
from statistics import median

import cv2
import numpy

from ..formulas.signs import RAISED as RAISED_DIGITS

UNREAD = '[?]'
SPECK = 0.09
THIN = 0.16
BAR_WIDTH = 0.45
BAR_SHAPE = 3.5
REACH = 0.75
STACKED = 0.5
TALL = 1.45
NARROW = 0.45
RAISED = 0.28
RAISED_HEIGHT = 0.42
BLEND = 0.35
BIG = 1.25
LIMIT_REACH = 0.8
SMALLEST_LETTER = 7
LONGEST_PART = 14
WORD_GAP = 0.25
SAME_LINE = 0.6
MOSTLY = 0.85
RULING = 0.9
FEWEST = 3
TWO_HIGH = 1.6
FULL_ROW = 0.88
PAST_THE_DIGIT = 0.88
PRODUCTS = {'∏', 'Π', 'П', 'n', 'II', 'Il', 'TT', 'T', 'H'}
POWER = re.compile(r'\^(?:\((\d+)\)|(\d+)\b)')
CAPITALS = 1.7
SIGNS = str.maketrans({'二': '=', '十': '+', '一': '−', '，': ',', '。': '.', '•': '·', '（': '(', '）': ')', '：': ':', 'ı': 'i'})


@dataclass
class Mark:
    number: int
    box: tuple

    @property
    def width(self):
        return self.box[2] - self.box[0]

    @property
    def height(self):
        return self.box[3] - self.box[1]

    @property
    def middle(self):
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


@dataclass
class Piece:
    kind: str
    text: str = ''
    score: float = 1.0
    marks: list = field(default_factory=list)
    top: list = field(default_factory=list)
    bottom: list = field(default_factory=list)

    @property
    def left(self):
        return min(mark.box[0] for mark in self.marks)


def ink_of(crop):
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    if int(gray.max()) - int(gray.min()) < 40:
        return numpy.zeros_like(gray)
    level, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return ink if (ink > 0).mean() < 0.5 else cv2.threshold(gray, level, 255, cv2.THRESH_BINARY)[1]


def letter_of(marks):
    heights = [mark.height for mark in marks if mark.height >= 6 and mark.width < mark.height * 2.5]
    usual = median(heights) if heights else 0
    return float(numpy.percentile([height for height in heights if height <= usual * CAPITALS], 75)) if heights else 0


def bar_in(shape, letter):
    full = numpy.flatnonzero(shape.mean(axis=1) >= FULL_ROW)
    runs = numpy.split(full, numpy.flatnonzero(numpy.diff(full) > 1) + 1) if len(full) else []
    for run in runs:
        top, bottom = int(run[0]), int(run[-1]) + 1
        if bottom - top > max(3, letter * 0.3):
            continue
        rest = [part for part in (shape[:top], shape[bottom:]) if len(part) >= letter * RAISED_HEIGHT]
        if len(rest) == 2 and len(shape) >= letter * TWO_HIGH or len(rest) == 1 and int(rest[0].any(axis=0).sum()) <= shape.shape[1] * PAST_THE_DIGIT:
            return top, bottom
    return None


def grown_together(mark, marks, labels, letter):
    x0, y0, x1, y1 = mark.box
    if mark.height < letter * 0.7 or mark.width < letter * BAR_WIDTH or mark.width > mark.height * 1.5:
        return [mark]
    bar = bar_in(labels[y0:y1, x0:x1] == mark.number, letter)
    if not bar:
        return [mark]
    top, bottom = bar
    ends = [bottom >= mark.height * 0.8, top <= mark.height * 0.2]
    if any(ends) and not any(other is not mark and over(mark, other) > min(mark.width, other.width) * 0.5 and other.height >= letter * RAISED_HEIGHT
                             and 0 <= (other.box[1] - y1 if ends[0] else y0 - other.box[3]) <= letter * REACH for other in marks):
        return [mark]
    parts, shape, number = [], labels[y0:y1, x0:x1] == mark.number, int(labels.max())
    for step, (first, last) in enumerate(((0, top), (top, bottom), (bottom, mark.height)), 1):
        part = shape[first:last]
        across, down = numpy.flatnonzero(part.any(axis=0)), numpy.flatnonzero(part.any(axis=1))
        if not len(across):
            continue
        labels[y0 + first:y0 + last, x0:x1][part] = number + step
        parts.append(Mark(number + step, (x0 + int(across[0]), y0 + first + int(down[0]), x0 + int(across[-1]) + 1, y0 + first + int(down[-1]) + 1)))
    return parts


def marks_of(ink):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    marks = [Mark(number, (int(x), int(y), int(x + width), int(y + height))) for number, (x, y, width, height, _) in enumerate(stats) if number]
    letter = letter_of(marks)
    marks = [part for mark in marks for part in grown_together(mark, marks, labels, letter)]
    return [mark for mark in marks if max(mark.width, mark.height) >= max(2, letter * SPECK)], labels, letter


def over(one, two):
    return min(one.box[2], two.box[2]) - max(one.box[0], two.box[0])


def is_line(mark, letter):
    return mark.height <= max(3, letter * THIN) and mark.width >= letter * BAR_WIDTH and mark.width >= mark.height * BAR_SHAPE


def beyond(bar, marks, letter, above):
    held, edge = [], bar.box[1] if above else bar.box[3]
    inside = [mark for mark in marks if mark is not bar and bar.box[0] - letter * 0.15 <= mark.middle[0] <= bar.box[2] + letter * 0.15 and (mark.middle[1] < bar.box[1] if above else mark.middle[1] > bar.box[3])]
    for mark in sorted(inside, key=lambda mark: -mark.box[3] if above else mark.box[1]):
        gap = edge - mark.box[3] if above else mark.box[1] - edge
        if gap > letter * REACH:
            break
        held.append(mark)
        edge = min(edge, mark.box[1]) if above else max(edge, mark.box[3])
    return held


def fraction_at(bar, marks, letter):
    if any(other is not bar and is_line(other, letter) and over(bar, other) > min(bar.width, other.width) * 0.7 and max(bar.width, other.width) < min(bar.width, other.width) * 1.3
           and abs(other.middle[1] - bar.middle[1]) < letter * STACKED for other in marks):
        return None
    top, bottom = beyond(bar, marks, letter, True), beyond(bar, marks, letter, False)
    if not all(any(mark.height >= letter * RAISED_HEIGHT for mark in part) for part in (top, bottom)):
        return None
    wide = max(max(mark.box[2] for mark in part) - min(mark.box[0] for mark in part) for part in (top, bottom))
    return (top, bottom) if bar.width <= wide + letter * 1.6 else None


def fractions(marks, letter):
    found, used = [], set()
    for bar in sorted((mark for mark in marks if is_line(mark, letter)), key=lambda mark: -mark.width):
        if bar.number in used:
            continue
        parts = fraction_at(bar, [mark for mark in marks if mark.number not in used], letter)
        if parts:
            found.append((bar, *parts))
            used |= {mark.number for mark in (bar, *parts[0], *parts[1])}
    return found, [mark for mark in marks if mark.number not in used]


def bracket(mark, labels):
    x0, y0, x1, y1 = mark.box
    shape = labels[y0:y1, x0:x1] == mark.number
    places = [float(numpy.flatnonzero(row).mean()) for row in shape if row.any()]
    third = max(1, len(places) // 5)
    ends, middle = numpy.mean(places[:third] + places[-third:]), numpy.mean(places[len(places) // 2 - third // 2:len(places) // 2 + third // 2 + 1])
    bend = (ends - middle) / max(1, y1 - y0)
    return '|' if abs(bend) < 0.02 else '(' if bend > 0 else ')'


def baseline_of(marks, letter):
    bottoms = [mark.box[3] for mark in marks if letter * 0.6 <= mark.height <= letter * 1.3]
    return median(bottoms) if bottoms else None


def short_parts(marks, letter):
    marks = sorted(marks, key=lambda mark: mark.box[0])
    if len(marks) < 2 or max(mark.box[2] for mark in marks) - marks[0].box[0] <= letter * LONGEST_PART:
        return [marks]
    gaps, reach = [], marks[0].box[2]
    for place, mark in enumerate(marks[1:], 1):
        gaps.append((mark.box[0] - reach, place))
        reach = max(reach, mark.box[2])
    gap, place = max(gaps, key=lambda entry: (entry[0], -abs(entry[1] - len(marks) / 2)))
    return short_parts(marks[:place], letter) + short_parts(marks[place:], letter) if gap >= letter * WORD_GAP else [marks]


def under(mark, other):
    return other is not mark and over(mark, other) > mark.width * 0.5 and other.middle[1] > mark.middle[1]


def limits_of(sign, marks, letter):
    near = [mark for mark in marks if mark is not sign and sign.box[0] - letter * LIMIT_REACH <= mark.middle[0] <= sign.box[2] + letter * LIMIT_REACH]
    top = [mark for mark in near if mark.box[3] <= sign.box[1] + letter * 0.1 and sign.box[1] - mark.box[1] <= letter * 1.8]
    bottom = [mark for mark in near if mark.box[1] >= sign.box[3] - letter * 0.1 and mark.box[3] - sign.box[3] <= letter * 1.8]
    return top, bottom


def sums(marks, letter):
    found, used = [], set()
    for sign in marks:
        if sign.height >= letter * BIG and sign.height * 0.5 <= sign.width <= sign.height * 1.4:
            top, bottom = limits_of(sign, marks, letter)
            if bottom and any(mark.height >= letter * 0.3 for mark in bottom):
                found.append((sign, top, bottom))
                used |= {mark.number for mark in (sign, *top, *bottom)}
    return found, [mark for mark in marks if mark.number not in used]


def pieces_of(marks, labels, letter):
    found, rest = fractions(marks, letter)
    big, rest = sums(rest, letter)
    inner, letter = letter, max(letter, letter_of(rest)) if len(rest) >= FEWEST else letter
    line = baseline_of(rest, letter)
    pieces = [Piece('fraction', marks=[bar, *top, *bottom], top=pieces_of(top, labels, inner), bottom=pieces_of(bottom, labels, inner)) for bar, top, bottom in found]
    pieces += [Piece('big', marks=[sign], top=pieces_of(top, labels, inner), bottom=pieces_of(bottom, labels, inner)) for sign, top, bottom in big]
    loose = []
    for mark in rest:
        if mark.height >= letter * TALL and mark.width <= mark.height * NARROW:
            pieces.append(Piece('sign', bracket(mark, labels), marks=[mark]))
        elif line is not None and mark.height >= letter * RAISED_HEIGHT and mark.box[3] < line - letter * RAISED and mark.box[1] < line - letter * 0.9 and not any(under(mark, other) for other in rest):
            pieces.append(Piece('raised', marks=[mark]))
        else:
            loose.append(mark)
    borders = sorted(piece.marks[0].middle[0] for piece in pieces)
    groups = {}
    for mark in loose:
        groups.setdefault(sum(border < mark.middle[0] for border in borders), []).append(mark)
    pieces += [Piece('text', marks=part) for group in groups.values() for part in short_parts(group, letter)]
    joined = []
    for piece in sorted(pieces, key=lambda piece: piece.marks[0].middle[0] if piece.kind != 'text' else piece.left):
        if joined and piece.kind == joined[-1].kind == 'raised' and piece.left - max(mark.box[2] for mark in joined[-1].marks) < letter * 0.5:
            joined[-1].marks += piece.marks
        else:
            joined.append(piece)
    return joined


def leaves(pieces):
    for piece in pieces:
        yield from leaves(piece.top)
        yield from leaves(piece.bottom)
        if piece.kind != 'fraction' and not piece.text:
            yield piece


def crop_of(piece, crop, labels, letter):
    x0, y0 = min(mark.box[0] for mark in piece.marks), min(mark.box[1] for mark in piece.marks)
    x1, y1 = max(mark.box[2] for mark in piece.marks), max(mark.box[3] for mark in piece.marks)
    margin = max(3, round(letter * BLEND))
    part = crop[y0:y1, x0:x1] if crop.ndim == 3 else cv2.cvtColor(crop[y0:y1, x0:x1], cv2.COLOR_GRAY2BGR)
    own = numpy.isin(labels[y0:y1, x0:x1], [mark.number for mark in piece.marks]).astype(numpy.uint8)
    own = cv2.dilate(own, numpy.ones((3, 3), numpy.uint8)) > 0
    paper = numpy.percentile(crop.reshape(-1, crop.shape[2]) if crop.ndim == 3 else crop, 90, axis=0)
    made = numpy.empty((y1 - y0 + 2 * margin, x1 - x0 + 2 * margin, 3), numpy.uint8)
    made[:] = numpy.asarray(paper, numpy.uint8)
    made[margin:-margin, margin:-margin][own] = part[own]
    return made


def simple(text):
    return text.isalnum() or not text


def spoken(pieces):
    text = ''
    for place, piece in enumerate(pieces):
        if piece.kind == 'fraction':
            top, bottom = spoken(piece.top), spoken(piece.bottom)
            made = f'{top if simple(top) else f"({top})"}/{bottom if simple(bottom) else f"({bottom})"}'
            beside = (pieces[place - 1:place] if place else []) + pieces[place + 1:place + 2]
            made = f'({made})' if any(other.kind != 'text' for other in beside) and [other.text for other in beside] != ['(', ')'] else made
            text += f' {made} '
        elif piece.kind == 'big':
            limits = '…'.join(filter(None, (spoken(piece.bottom), spoken(piece.top))))
            text += f' {piece.text}{f"({limits})" if limits else ""} '
        elif piece.kind == 'raised':
            text = f'{text.rstrip()}^{piece.text if simple(piece.text) else f"({piece.text})"} '
        elif piece.kind == 'sign':
            text = f'{text.rstrip()}{piece.text}' if piece.text == ')' else text + piece.text
        else:
            text += f' {piece.text}' if place and pieces[place - 1].kind == 'text' else piece.text
    text = POWER.sub(lambda found: (found[1] or found[2]).translate(RAISED_DIGITS), text)
    return ' '.join(text.replace('( ', '(').replace(' )', ')').split())


def outline(pieces):
    text = ''
    for piece in pieces:
        if piece.kind == 'fraction':
            text += f'⟨{outline(piece.top)}¦{outline(piece.bottom)}⟩'
        elif piece.kind == 'big':
            text += f'{piece.text}⟨{outline(piece.bottom)}¦{outline(piece.top)}⟩'
        elif piece.kind == 'raised':
            text += f'^⟨{piece.text}⟩'
        else:
            text += piece.text
    return text


@dataclass
class Reading:
    text: str
    score: float
    outline: str


@dataclass
class Study:
    crop: numpy.ndarray
    labels: numpy.ndarray
    letter: float
    marks: list
    pieces: list

    def between(self, top, bottom):
        return studied(self.crop, self.labels, self.letter, [mark for mark in self.marks if top <= mark.middle[1] <= bottom])

    @property
    def ink(self):
        return numpy.isin(self.labels, [mark.number for mark in self.marks])

    @property
    def alone(self):
        own = cv2.dilate(self.ink.astype(numpy.uint8), numpy.ones((3, 3), numpy.uint8)) > 0
        others = cv2.dilate((ink_of(self.crop) > 0).astype(numpy.uint8), numpy.ones((5, 5), numpy.uint8)) > 0
        made = self.crop.copy()
        made[others & ~own] = numpy.percentile(self.crop.reshape(-1, self.crop.shape[2]), 90, axis=0).astype(numpy.uint8)
        return made

    def count(self, kind, pieces=None):
        return sum((piece.kind == kind) + self.count(kind, piece.top) + self.count(kind, piece.bottom) for piece in (self.pieces if pieces is None else pieces))

    @property
    def stacked(self):
        return bool(self.count('fraction') + self.count('big'))

    @property
    def one_line(self):
        marks = [mark for piece in self.pieces if piece.kind == 'text' for mark in piece.marks]
        letter = max(self.letter, letter_of(marks))
        ends = [mark.box[3] for mark in marks if mark.height >= letter * SAME_LINE]
        usual = median(ends) if ends else 0
        return sum(abs(end - usual) <= letter * SAME_LINE for end in ends) >= len(ends) * MOSTLY

    def read(self, read):
        parts = list(leaves(self.pieces))
        found = read([crop_of(piece, self.crop, self.labels, self.letter) for piece in parts]) if parts else []
        for piece, (text, score) in zip(parts, found):
            piece.text = text.strip().translate(SIGNS)
            piece.score = float(score) if piece.text else 0.0
            piece.text = piece.text or UNREAD
            if piece.kind == 'raised' and piece.text != UNREAD and not any(sign.isalnum() for sign in piece.text):
                piece.kind = 'text'
            elif piece.kind == 'big':
                piece.text = '∏' if piece.text in PRODUCTS else '∑'
        return Reading(spoken(self.pieces), min((piece.score for piece in parts if piece.kind != 'big'), default=1.0), outline(self.pieces))


def studied(crop, labels, letter, marks):
    return Study(crop, labels, letter, marks, pieces_of(marks, labels, letter)) if marks and letter >= SMALLEST_LETTER else None


def study(crop, band=None):
    marks, labels, letter = marks_of(ink_of(crop))
    if band:
        marks = [mark for mark in marks if band[0] <= mark.middle[1] <= band[1] and not (is_line(mark, letter) and mark.width > crop.shape[1] * RULING)]
    return studied(crop, labels, letter, marks)
