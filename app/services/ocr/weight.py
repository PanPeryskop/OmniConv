from statistics import median

import cv2
import numpy

from ..pages import Document

ENLARGED = 4
FAINT = 25
DENSE = 0.45
WIDEST_STEM = 0.6
FEWEST_STEMS = 40
FEWEST_LETTERS = 4
FEWEST_LINES = 4
BOLD = 1.25
OTHER_SIZE = 2.6


def shades(piece):
    gray = cv2.cvtColor(piece, cv2.COLOR_BGR2GRAY) if piece.ndim == 3 else piece
    large = cv2.resize(gray, None, fx=ENLARGED, fy=ENLARGED, interpolation=cv2.INTER_CUBIC).astype(numpy.float32)
    paper, letters = numpy.percentile(large, 90), numpy.percentile(large, 3)
    return (paper - large, float(paper - letters)) if paper - letters >= FAINT else None


def stem_width(dark, depth, full):
    ink = dark > depth / 2
    rows = ink.sum(axis=1)
    dense = numpy.flatnonzero(rows > numpy.percentile(rows, 95) * DENSE)
    if not len(dense):
        return None
    top, height = int(dense[0]), int(dense[-1] - dense[0] + 1)
    edges = numpy.diff(numpy.pad(ink[top:top + height], ((0, 0), (1, 1))).astype(numpy.int8), axis=1)
    (lines, starts), ends = numpy.nonzero(edges == 1), numpy.nonzero(edges == -1)[1]
    reach = 2 * ENLARGED
    before = numpy.where(numpy.diff(lines, prepend=-1) == 0, (starts + numpy.roll(ends, 1)) // 2, 0)
    after = numpy.where(numpy.diff(lines, append=-1) == 0, (ends + numpy.roll(starts, -1)) // 2, ink.shape[1])
    total = numpy.cumsum(numpy.pad(numpy.clip(dark[top:top + height], 0, None), ((0, 0), (1, 0))), axis=1)
    mass = total[lines, numpy.minimum(after, ends + reach)] - total[lines, numpy.maximum(before, starts - reach)]
    kept = ends - starts < height * WIDEST_STEM
    return (float(numpy.median(mass[kept])) / full / height, height / ENLARGED) if kept.sum() >= FEWEST_STEMS else None


def typical(found):
    letters = sorted((width, len(span.text)) for span, width, _ in found)
    left = sum(count for _, count in letters) / 2
    for width, count in letters:
        left -= count
        if left <= 0:
            return width


def mark_bold(page, picture, frame):
    drawn = []
    for _, block in Document([page]).blocks(nested=True):
        for span in block.spans if not block.cells else ():
            if not span.box or sum(sign.isalpha() for sign in span.text) < FEWEST_LETTERS:
                continue
            left, top, right, bottom = (max(0, round(value)) for value in frame.in_picture(span.box))
            piece = picture[top:bottom, left:right]
            seen = shades(piece) if min(piece.shape[:2]) >= 6 else None
            if seen:
                drawn.append((span, *seen))
    if len(drawn) < FEWEST_LINES:
        return
    full = float(numpy.percentile([depth for _, _, depth in drawn], 90))
    found = [(span, *stem) for span, dark, depth in drawn if (stem := stem_width(dark, depth, full))]
    if len(found) < FEWEST_LINES:
        return
    usual = typical(found)
    height = median(tall for _, width, tall in found if width <= usual * BOLD)
    for span, width, tall in found:
        span.bold = width >= usual * BOLD and height / OTHER_SIZE <= tall <= height * OTHER_SIZE
