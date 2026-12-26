from dataclasses import dataclass

import cv2
import numpy
import pymupdf

DPI = 100
EDGE = 0.03
STRONG, FAINT, GRAINS = 0.6, 0.03, 5
SPECK = 7
HOLE = (12, 44)
HOLE_EDGE = 0.12
STREAK = 0.3
CLEAN_INK = 8
WRITTEN_INK = 260
FAINT_PARTS = 12
FORMATS = {'A3': (842, 1191), 'A4': (595, 842), 'A5': (420, 595), 'A6': (298, 420), 'Letter': (612, 792), 'Legal': (612, 1008)}
CLOSE = 0.04
NARROW = 2.0


@dataclass
class Look:
    ink: int
    parts: int
    faint: int

    @property
    def inked(self):
        return self.ink > CLEAN_INK

    @property
    def empty(self):
        return not self.inked and self.faint <= FAINT_PARTS

    @property
    def doubtful(self):
        return not self.empty and self.ink < WRITTEN_INK


def gray_of(page):
    found = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return numpy.frombuffer(found.samples, numpy.uint8).reshape(found.height, found.stride)[:, :found.width]


def flat(gray):
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    paper = cv2.GaussianBlur(cv2.dilate(small, numpy.ones((13, 13), numpy.uint8)), (0, 0), 6)
    paper = cv2.resize(paper, gray.shape[::-1], interpolation=cv2.INTER_LINEAR)
    return gray.astype(numpy.float32) / numpy.maximum(paper, 1)


def is_dirt(left, top, width, height, area, shape):
    if area < SPECK:
        return True
    if max(width / shape[1], height / shape[0]) > STREAK and min(width, height) <= 4:
        return True
    near = min(left, shape[1] - left - width) < shape[1] * HOLE_EDGE or min(top, shape[0] - top - height) < shape[0] * HOLE_EDGE
    round_shape = HOLE[0] <= min(width, height) and max(width, height) <= HOLE[1] and max(width, height) < 1.4 * min(width, height)
    return near and round_shape and area > 0.65 * width * height


def parts_of(mask):
    count, _, facts, _ = cv2.connectedComponentsWithStats(mask.astype(numpy.uint8), connectivity=8)
    return [tuple(int(value) for value in facts[number]) for number in range(1, count)]


def look_at(page):
    shades = flat(gray_of(page))
    across, down = round(shades.shape[1] * EDGE), round(shades.shape[0] * EDGE)
    shades = shades[down:shades.shape[0] - down, across:shades.shape[1] - across]
    real = [part for part in parts_of(shades < STRONG) if not is_dirt(*part, shades.shape)]
    soft = cv2.blur(shades, (3, 3))
    level = float(numpy.median(soft))
    grain = 1.5 * float(numpy.median(numpy.abs(soft - level)))
    pale = [part for part in parts_of(soft < level - max(FAINT, GRAINS * grain)) if part[4] > 2 * SPECK and not is_dirt(*part, shades.shape)]
    return Look(sum(part[4] for part in real), len(real), len(pale))


def format_of(width, height):
    short, long = sorted((width, height))
    for name, (one, two) in FORMATS.items():
        if abs(short / one - 1) < CLOSE and abs(long / two - 1) < CLOSE:
            return name
    return 'strip' if long > short * NARROW else ''
