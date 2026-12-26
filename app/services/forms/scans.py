import contextlib
import os
import shutil
import tempfile

import cv2
import numpy
import pymupdf

from ...utils.exceptions import CodedError
from .detect import ZOOM, Sheet, add_box, blanks_in
from .layout import Char, from_words

COVER = 0.6
QUALITY = 90
LONG, TALL = 14, 9
THIN = 3.2
BOX = (6, 20)
SQUARE = (0.7, 1.45)
FULL = 0.86
PAPER = 90
LIGHT = 236
DOTTED = 40
DOT_GAP = 5
DOT = 2
STRAIGHT = 0.002
NEAR = (1.2, 2.6)


def is_scan(page):
    area = page.rect.get_area()
    pictures = sum((pymupdf.Rect(info['bbox']) & page.rect).get_area() for info in page.get_image_info())
    return pictures > COVER * area


def runs(ink, size):
    count, _, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(ink, cv2.MORPH_OPEN, numpy.ones(size, numpy.uint8)))
    return stats[1:count].tolist()


def ink_of(gray, scale):
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, int(15 * scale) // 2 * 2 + 1, 12)


def small_boxes(ink, scale):
    contours, tree = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for contour, (*_, parent) in zip(contours, tree[0] if tree is not None else (), strict=True):
        x, y, width, height = cv2.boundingRect(contour)
        if parent < 0 or not all(BOX[0] <= side / scale <= BOX[1] for side in (width, height)) or not SQUARE[0] < width / height < SQUARE[1]:
            continue
        if cv2.contourArea(contour) >= FULL * (width - 1) * (height - 1):
            yield pymupdf.Rect(x - 1, y - 1, x + width + 1, y + height + 1) / scale


def dotted(ink, scale):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    small = numpy.zeros(count, numpy.uint8)
    small[1:] = ((stats[1:, 2] <= DOT * scale) & (stats[1:, 3] <= DOT * scale)) * 255
    joined = cv2.morphologyEx(small[labels], cv2.MORPH_CLOSE, numpy.ones((1, int(DOT_GAP * scale)), numpy.uint8))
    return [(x / scale, (y + height) / scale, (x + width) / scale) for x, y, width, height, _ in runs(joined, (1, int(DOTTED * scale))) if height <= THIN * scale]


def ticks(ink, across, scale):
    for x0, y, x1 in across:
        low, high = int((y - NEAR[1]) * scale), int((y - NEAR[0]) * scale)
        left = max(0, int((x0 - 1) * scale))
        if low < TALL * scale:
            continue
        marks = numpy.flatnonzero(ink[low:high, left:int((x1 + 1) * scale) + 1].all(axis=0))
        for group in numpy.split(marks, numpy.flatnonzero(numpy.diff(marks) > 1) + 1) if marks.size else ():
            if group.size > THIN * scale:
                continue
            column = ink[int((y - TALL - 1) * scale):high, left + int(group.mean())]
            height = int(numpy.argmin(column[::-1])) if not column.all() else column.size
            if height < TALL * scale:
                yield (left + float(group.mean())) / scale, y - NEAR[0] - height / scale, y


def drawn(gray, scale):
    ink = ink_of(gray, scale)
    across = [(x / scale, (y + height / 2) / scale, (x + width) / scale) for x, y, width, height, _ in runs(ink, (1, int(LONG * scale))) if height <= THIN * scale]
    down = [((x + width / 2) / scale, y / scale, (y + height) / scale) for x, y, width, height, _ in runs(ink, (int(TALL * scale), 1)) if width <= THIN * scale]
    down += ticks(ink, across, scale)
    for box in small_boxes(ink, scale):
        add_box(across, down, box)
    return across + dotted(ink, scale), down


def sheet_from(gray, scale, lines):
    height, width = gray.shape[0] / scale, gray.shape[1] / scale
    across, down = drawn(gray, scale)
    smooth = cv2.medianBlur(cv2.resize(gray, (int(width * ZOOM) + 2, int(height * ZOOM) + 2)), 3)
    paper = max(1.0, float(numpy.percentile(smooth, PAPER)))
    light = numpy.clip(smooth.astype(numpy.float32) * 255 / paper, 0, 255).astype(numpy.uint8)
    fills, boxes = blanks_in([letters_of(text, rect) for text, rect in lines])
    return Sheet(width, height, from_words(lines), across, down, light, fills, boxes, LIGHT)


def letters_of(text, rect):
    width = rect.width / max(1, len(text))
    return [Char(char, pymupdf.Rect(rect.x0 + index * width, rect.y0, rect.x0 + (index + 1) * width, rect.y1), rect.height) for index, char in enumerate(text)]


def stays(page, frame):
    back = getattr(frame, 'back', None)
    return bool(back) and not page.rotation and back[0] > 0 and max(abs(back[1]), abs(back[2]), abs(back[4]), abs(back[5])) < STRAIGHT


def picture_page(doc, number, frame, folder):
    size, box = frame.sheet()
    picture = os.path.join(folder, 'page.jpg')
    with open(picture, 'wb') as handle:
        handle.write(cv2.imencode('.jpg', load(frame.path), [cv2.IMWRITE_JPEG_QUALITY, QUALITY])[1].tobytes())
    doc.new_page(number, *size).insert_image(pymupdf.Rect(box), filename=picture)


def load(path):
    from .. import scan_photo
    return scan_photo.load(path)


def read_page(doc, number, frame, items, folder):
    if number < doc.page_count and not stays(doc[number], frame):
        doc.delete_page(number)
        picture_page(doc, number, frame, folder)
    elif number >= doc.page_count:
        picture_page(doc, -1, frame, folder)
    size, box = frame.sheet()
    gray = cv2.cvtColor(load(frame.path), cv2.COLOR_BGR2GRAY)
    scale = gray.shape[1] / (box[2] - box[0])
    if box[0] or box[1]:
        whole = numpy.full((round(size[1] * scale), round(size[0] * scale)), 255, numpy.uint8)
        left, top = round(box[0] * scale), round(box[1] * scale)
        part = gray[:whole.shape[0] - top, :whole.shape[1] - left]
        whole[top:top + part.shape[0], left:left + part.shape[1]] = part
        gray = whole
    return sheet_from(gray, scale, [(text, pymupdf.Rect(frame.on_page(place))) for text, _score, place in items])


@contextlib.contextmanager
def work_folder():
    folder = tempfile.mkdtemp(prefix='form_')
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def read_scans(doc, numbers, context, picture=None):
    from ..ocr import OCRService
    service = context.hold(OCRService(lambda percent: context.report(percent / 100)))
    sheets = {}
    with work_folder() as folder:
        source = picture
        if not source:
            source = os.path.join(folder, 'scans.pdf')
            with pymupdf.open() as part:
                for number in numbers:
                    part.insert_pdf(doc, from_page=number, to_page=number)
                part.save(source)
        for index, _total, frame, items in service.read_pages(source, folder):
            context.check()
            number = 0 if picture else numbers[index]
            sheets[number] = read_page(doc, number, frame, items, folder)
            context.report((index + 1) / len(numbers))
    context.check()
    if len(sheets) < len(numbers):
        raise CodedError('err_form_unreadable', 'This form cannot be read')
    return sheets
