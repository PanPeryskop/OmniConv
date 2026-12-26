import re
from collections import defaultdict
from statistics import median

import cv2
import numpy

from ..pages import Reading

COMMA_LETTERS = re.compile(r'[ąęłśćżźńäöüßñáéíóú]', re.I)
NUMBER = re.compile(r'[^\d\s-]{0,3} ?-?(\d[\d ]*)([.,])(\d{1,2})\s?[^\d\s]{0,6}')
UNIT = re.compile(r'(?<![\d.,])(\d{1,3})\.(\d{1,2})(?=\s?(?:%|‰|°C|zł|€|[mkcµ]?g|[mc]?l|[mck]?m|kWh?|MB|GB)(?![^\W_]))')
FEWEST = 5
FEWEST_POINTS = 3
COMMA, POINT, SHARP = 0.055, 0.04, 0.2
COMMA_SEEN = 0.045
TALL = 0.3
ENLARGED = 4
INK = 0.45


def comma_likeness(gray, box):
    x0, y0, x1, y1 = (round(value) for value in box)
    height = y1 - y0
    piece = gray[max(0, y0 - height // 6):y1 + height // 4, max(0, x0 - 2):x1 + 2].astype(numpy.float32)
    if min(piece.shape) < 8:
        return None
    piece = cv2.resize(piece, None, fx=ENLARGED, fy=ENLARGED, interpolation=cv2.INTER_CUBIC)
    ink = numpy.clip(numpy.percentile(piece, 90) - piece, 0, None)
    ink /= max(1.0, float(numpy.percentile(ink, 99.5)))
    _, _, found, _ = cv2.connectedComponentsWithStats((ink > INK).astype(numpy.uint8))
    parts = sorted(tuple(int(value) for value in part) for part in found[1:] if part[4] > 30)
    tallest = max((part[3] for part in parts), default=0)
    digits = [part for part in parts if part[3] > 0.7 * tallest]
    if len(digits) < 2:
        return None
    base, size = median(part[1] + part[3] for part in digits), median(part[3] for part in digits)
    marks = [part for part in parts if part[3] < 0.5 * tallest and part[1] > base - 0.45 * size and digits[0][0] < part[0] < digits[-1][0]]
    if len(marks) != 1:
        return None
    _, top, width, high, _ = marks[0]
    return (top + high - base) / size + TALL * (high / width - 1)


def is_numbering(texts):
    pairs = [tuple(map(int, re.findall(r'\d+', text)[:2])) for text in texts]
    return len(pairs) > 1 and all(after == (before[0], before[1] + 1) or after == (before[0] + 1, 1) for before, after in zip(pairs, pairs[1:]))


def decimals_of(runs):
    columns = defaultdict(list)
    for spots, _ in runs:
        found = NUMBER.fullmatch(spots[0].text.strip()) if len(spots) == 1 and spots[0].span.box else None
        if found:
            place = spots[0].cell[1] if spots[0].cell else round(spots[0].span.box[0] / 15)
            columns[spots[0].block.id if spots[0].cell else '', place].append(spots[0].span)
    return [span for spans in columns.values() if not is_numbering([span.text for span in spans]) for span in spans]


def with_comma(text):
    return re.sub(r'(\d)\.(?=\d{1,2}(?!\d))', r'\1,', text, count=1)


def mend_decimals(runs, picture, in_picture):
    if not COMMA_LETTERS.search('\n'.join(text for _, text in runs)):
        return
    spans = decimals_of(runs)
    points = [span for span in spans if '.' in span.text]
    if len(points) < FEWEST_POINTS:
        return
    gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY) if picture.ndim == 3 else picture
    likeness = {id(span): comma_likeness(gray, in_picture(span.box)) for span in spans}
    known = [value for value in likeness.values() if value is not None]
    vote = median(known) if len(known) >= FEWEST else (COMMA + POINT) / 2
    if vote >= (COMMA if len(points) == len(spans) else COMMA_SEEN):
        for span in points:
            if vote < SHARP or (likeness[id(span)] or 0) > POINT:
                span.text = with_comma(span.text)
        for spots, _ in runs:
            for spot in spots:
                spot.span.text = UNIT.sub(r'\1,\2', spot.span.text)
    elif vote > POINT and not points[0].readings:
        points[0].readings = [Reading(points[0].text.strip(), 'ocr', points[0].score), Reading(with_comma(points[0].text).strip(), 'rule')]
