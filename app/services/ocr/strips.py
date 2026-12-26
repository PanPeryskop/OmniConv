from dataclasses import dataclass, replace

import cv2
import numpy

from . import layout
from .layout import SAME_PLACE, area, shared

LONG = 1.9
SHAPE = 1.414
SHORTEST = 1400
EARLIEST = 0.6
OVERLAP = 0.04
SMALLEST_OVERLAP = 60
CHANGE = 24
BLANK = 0.0015
SAME_WIDTH = 0.6
SAME_LINE = 0.5


@dataclass
class Strip:
    start: int
    end: int
    low: int
    high: int


def is_long(width, height, side):
    return max(width, height) > side and max(width, height) >= min(width, height) * LONG


def ink_along(picture, down):
    gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY) if picture.ndim == 3 else picture
    gray = gray if down else gray.T
    ink = numpy.zeros(len(gray))
    ink[1:] = [(cv2.absdiff(above, below) > CHANGE).mean() for above, below in zip(gray, gray[1:])]
    return ink


def quiet_place(ink, first, last):
    part = ink[first:last]
    empty = numpy.concatenate([[False], part <= BLANK, [False]])
    edges = numpy.flatnonzero(empty[1:] != empty[:-1])
    runs = list(zip(edges[::2], edges[1::2]))
    if runs:
        start, end = max(runs, key=lambda run: (run[1] - run[0], run[1]))
        return first + int(start + end) // 2, True
    return first + int(part.argmin()), False


def cut_places(ink, length, must_be_empty=False):
    cuts, start = [], 0
    while len(ink) - start > length:
        place, empty = quiet_place(ink, start + int(length * EARLIEST), start + length)
        if must_be_empty and not empty:
            return []
        cuts.append(place)
        start = place
    return cuts


def strips_of(picture, side):
    height, width = picture.shape[:2]
    if not is_long(width, height, side):
        return [], True
    down, short, whole = height >= width, min(height, width), max(height, width)
    length = round(short * SHAPE) if short * SHAPE > side else min(side, max(SHORTEST, round(short * SHAPE)))
    cuts = cut_places(ink_along(picture, down), length, must_be_empty=not down)
    margin = max(SMALLEST_OVERLAP, round(length * OVERLAP))
    edges = [0, *cuts, whole]
    return [Strip(max(0, low - margin), min(whole, high + margin), low, high) for low, high in zip(edges, edges[1:])] if cuts else [], down


def piece_of(picture, strip, down):
    return picture[strip.start:strip.end] if down else picture[:, strip.start:strip.end]


def moved(box, strip, down):
    across, below = (0, strip.start) if down else (strip.start, 0)
    return box[0] + across, box[1] + below, box[2] + across, box[3] + below


def ends(box, down):
    return (box[1], box[3]) if down else (box[0], box[2])


def owner(strips, box, down):
    middle = sum(ends(box, down)) / 2
    return next((number for number, strip in enumerate(strips) if middle < strip.high), len(strips) - 1)


def same_line(one, two):
    return shared(one, two) > min(area(one), area(two)) * SAME_LINE


def joined_items(found, strips, down):
    kept, spare = [], []
    for number, items in enumerate(found):
        for text, score, box in items:
            box = moved(box, strips[number], down)
            (kept if owner(strips, box, down) == number else spare).append((number, (text, score, box)))
    items = []
    for number, item in kept:
        twin = next((place for place, (other, known) in enumerate(items) if other == number - 1 and same_line(known[2], item[2])), None)
        if twin is None:
            items.append((number, item))
        elif area(item[2]) > area(items[twin][1][2]):
            items[twin] = number, item
    for number, item in spare:
        low, high = ends(item[2], down)
        if any(low < strip.high < high for strip in strips[:-1]) and not any(same_line(known[2], item[2]) for _, known in items):
            items.append((number, item))
    return [item for _, item in items]


def alongside(one, two, down):
    first, second = ends(one, not down), ends(two, not down)
    return min(first[1], second[1]) - max(first[0], second[0]) > max(first[1] - first[0], second[1] - second[0]) * SAME_WIDTH


def united(one, two):
    return min(one[0], two[0]), min(one[1], two[1]), max(one[2], two[2]), max(one[3], two[3])


def joined_regions(found, strips, down):
    joined = []
    for number, regions in enumerate(found):
        strip, before = strips[number], len(joined)
        for region in regions:
            region = replace(region, box=moved(region.box, strip, down))
            low, high = ends(region.box, down)
            if low >= strip.high and number < len(strips) - 1 or high <= strip.low and number:
                continue
            open_before = [place for place in range(before) if ends(joined[place].box, down)[1] > strip.low]
            twin = next((place for place in open_before if low < strip.low and joined[place].label == region.label and alongside(joined[place].box, region.box, down)), None)
            if twin is not None:
                joined[twin] = replace(joined[twin], box=united(joined[twin].box, region.box), score=max(joined[twin].score, region.score))
            elif region.label in layout.SKIPPED or all(shared(region.box, joined[place].box) < SAME_PLACE * min(area(region.box), area(joined[place].box)) for place in open_before):
                joined.append(region)
    return joined


def regions_of(session, picture, side, inline=False):
    strips, down = strips_of(picture, side)
    if not strips:
        return layout.regions(session, picture, inline)
    return joined_regions([layout.regions(session, piece_of(picture, strip, down), inline) for strip in strips], strips, down)
