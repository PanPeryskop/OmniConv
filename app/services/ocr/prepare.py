import os
from dataclasses import dataclass, replace

import cv2
import numpy

from .. import scan_photo
from ..image import ORIENTATION, open_picture
from ..image_pdf import place

FLAT_SHARE = 0.5
TEXT_OUTSIDE = 0.02
MARGIN = 0.01
QUALITY = 92
SMALLEST = 300


@dataclass
class Picture:
    path: str
    width: int
    height: int
    to_source: numpy.ndarray
    straightened: bool = False
    source: str = ''

    def sheet(self):
        size, box = place(self.width, self.height)
        return size, box or (0, 0, *size)

    def on_page(self, box):
        _, (left, top, right, bottom) = self.sheet()
        across, down = (right - left) / self.width, (bottom - top) / self.height
        return left + box[0] * across, top + box[1] * down, left + box[2] * across, top + box[3] * down

    def in_picture(self, box):
        _, (left, top, right, bottom) = self.sheet()
        across, down = self.width / (right - left), self.height / (bottom - top)
        return (box[0] - left) * across, (box[1] - top) * down, (box[2] - left) * across, (box[3] - top) * down

    def piece(self, box):
        if not self.straightened:
            return None
        left, top, right, bottom = (round(value) for value in box)
        matrix = self.to_source @ scan_photo.shift(left, top)
        size = max(1, right - left), max(1, bottom - top)
        return cv2.warpPerspective(scan_photo.load(self.source), matrix, size, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)

    def turned_over(self, path):
        flip = numpy.array([[-1, 0, self.width], [0, -1, self.height], [0, 0, 1]], dtype=numpy.float64)
        return replace(self, path=path, to_source=self.to_source @ flip)

    def page_to_source(self):
        _, (left, top, right, bottom) = self.sheet()
        scale = numpy.array([[self.width / (right - left), 0, 0], [0, self.height / (bottom - top), 0], [0, 0, 1]])
        matrix = self.to_source @ scale @ scan_photo.shift(-left, -top)
        return tuple(float(value) for value in (matrix / matrix[2, 2]).ravel())


@dataclass
class Rendered:
    path: str
    width: int
    height: int
    zoom: float
    back: tuple

    def sheet(self):
        size = self.width / self.zoom, self.height / self.zoom
        return size, (0, 0, *size)

    def on_page(self, box):
        return tuple(value / self.zoom for value in box)

    def in_picture(self, box):
        return tuple(value * self.zoom for value in box)

    def piece(self, box):
        return None

    def page_to_source(self):
        a, b, c, d, e, f = self.back
        return a * self.zoom, c * self.zoom, e, b * self.zoom, d * self.zoom, f, 0.0, 0.0, 1.0


def drawn_on_screen(picture):
    small = picture[::3]
    return float((small[:, 1:] == small[:, :-1]).all(axis=2).mean()) > FLAT_SHARE


def keeps_text(picture, corners, boxes):
    height, width = picture.shape[:2]
    outline = corners.astype(numpy.float32).reshape(-1, 1, 2)
    allowed = -MARGIN * max(height, width)
    total = outside = 0.0
    for x0, y0, x1, y1 in boxes:
        area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
        total += area
        if cv2.pointPolygonTest(outline, ((x0 + x1) / 2, (y0 + y1) / 2), True) < allowed:
            outside += area
    return outside <= total * TEXT_OUTSIDE


def lies_turned(path):
    with open_picture(path) as source:
        return source.getexif().get(ORIENTATION, 1) != 1


def prepared(path, folder, find_text, level=True):
    picture = scan_photo.load(path)
    height, width = picture.shape[:2]
    untouched = Picture(path, width, height, numpy.eye(3))
    corners = None if min(height, width) < SMALLEST or drawn_on_screen(picture) else scan_photo.find_corners(picture)
    if corners is not None and not keeps_text(picture, corners, find_text(picture)):
        corners = None
    clean, matrix = picture, numpy.eye(3)
    if corners is not None:
        clean, matrix = scan_photo.cleaned(picture, corners)
    elif level and min(height, width) >= SMALLEST:
        clean, matrix = scan_photo.levelled(picture, matrix)
    if clean is picture and not lies_turned(path):
        return untouched
    target = os.path.join(folder, 'prepared.jpg')
    with open(target, 'wb') as handle:
        handle.write(cv2.imencode('.jpg', clean, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])[1].tobytes())
    return Picture(target, clean.shape[1], clean.shape[0], matrix, corners is not None, path)


def level_copy(path, target):
    picture = scan_photo.load(path)
    if min(picture.shape[:2]) < SMALLEST:
        return None
    clean, matrix = scan_photo.levelled(picture, numpy.eye(3))
    if clean is picture:
        return None
    with open(target, 'wb') as handle:
        handle.write(cv2.imencode('.png', clean)[1].tobytes())
    return tuple(float(value) for value in matrix[:2].T.ravel())


def line_pieces(path, boxes):
    picture = scan_photo.load(path)
    return [picture[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] for x0, y0, x1, y1 in boxes]


def turn_over(path, target):
    picture = scan_photo.load(path)
    with open(target, 'wb') as handle:
        handle.write(cv2.imencode('.png', cv2.rotate(picture, cv2.ROTATE_180))[1].tobytes())
    return picture.shape[1], picture.shape[0]
