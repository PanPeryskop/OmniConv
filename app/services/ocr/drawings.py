from statistics import median

import cv2
import numpy

from ..pages import Span
from .layout import area
from .order import reading_order

LABELS = {'image', 'chart'}
SURE = 0.8
FEWEST_LABELS = 4
LONGEST_LABEL = 26
MOST_LETTERS = 500
SPARSE = 0.35
HALF_PAGE = 0.5
PAPER_SHARE = 0.75
CLOSE_TO_PAPER = 40
STROKES = 0.002
BETWEEN = ' · '


def is_drawing(region, lines, picture):
    if region.label not in LABELS or region.score < SURE or len(lines) < FEWEST_LABELS or area(region.box) > picture.shape[0] * picture.shape[1] * HALF_PAGE:
        return False
    if median(len(line[0]) for line in lines) > LONGEST_LABEL or sum(len(line[0]) for line in lines) > MOST_LETTERS or sum(area(line[2]) for line in lines) > area(region.box) * SPARSE:
        return False
    x0, y0, x1, y1 = (max(0, round(value)) for value in region.box)
    gray = cv2.cvtColor(picture[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    drawn = gray < numpy.percentile(gray, 90) - CLOSE_TO_PAPER
    if drawn.mean() > 1 - PAPER_SHARE:
        return False
    for _, _, (left, top, right, bottom) in lines:
        drawn[max(0, round(top) - y0):max(0, round(bottom) - y0), max(0, round(left) - x0):max(0, round(right) - x0)] = False
    return drawn.mean() > STROKES


def labelled(block, lines):
    block.spans = [Span(BETWEEN.join(line[0] for line in reading_order(lines)), box=block.box, score=min(line[1] for line in lines))]
    return block
