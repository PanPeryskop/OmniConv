import logging
import math
import os
import tempfile
from dataclasses import dataclass, field

import cv2
import numpy
import pymupdf

from ...utils.exceptions import CodedError
from ..ocr import OCRService
from .paper import format_of, look_at

logger = logging.getLogger(__name__)

VERSION = 1
QUALITY = 'standard'
TRIES = 3
SURE = 0.8
WORD = 3
SEEN_WORDS = 2
FEWEST_LETTERS = 8
MIRROR_DPI = 200
STAMP_LETTERS = 80
WHOLE_PICTURE = 0.5


@dataclass
class Line:
    text: str
    box: tuple
    score: float = 1.0

    @property
    def height(self):
        return self.box[3] - self.box[1]


@dataclass
class PageRead:
    index: int
    size: tuple
    turn: int = 0
    blank: bool = False
    unread: bool = False
    lines: list = field(default_factory=list)
    layer: list = field(default_factory=list)

    @property
    def paper(self):
        return format_of(*self.size)

    @property
    def text(self):
        return '\n'.join(line.text for line in self.lines)


def turn_for(direction):
    return -round(math.degrees(math.atan2(direction[1], direction[0])) / 90) * 90 % 360


def upright(box, size, turn):
    width, height = size
    x0, y0, x1, y1 = box
    if turn == 90:
        x0, y0, x1, y1 = height - y1, x0, height - y0, x1
    elif turn == 180:
        x0, y0, x1, y1 = width - x1, height - y1, width - x0, height - y0
    elif turn == 270:
        x0, y0, x1, y1 = y0, width - x1, y1, width - x0
    if turn % 180:
        width, height = height, width
    return tuple(round(min(1.0, max(0.0, value)), 4) for value in (x0 / width, y0 / height, x1 / width, y1 / height))


def in_order(lines):
    rows = []
    for line in sorted(lines, key=lambda line: (line.box[1] + line.box[3]) / 2):
        middle = (line.box[1] + line.box[3]) / 2
        if rows and middle < rows[-1][0].box[3] - rows[-1][0].height * 0.3:
            rows[-1].append(line)
        else:
            rows.append([line])
    return [line for row in rows for line in sorted(row, key=lambda line: line.box[0])]


def is_picture(page):
    whole = abs(page.rect.get_area())
    return any(abs((pymupdf.Rect(found['bbox']) & page.rect).get_area()) > whole * WHOLE_PICTURE for found in page.get_image_info())


def typed_lines(page):
    found, turns = [], {}
    for block in page.get_text('dict', flags=pymupdf.TEXTFLAGS_TEXT)['blocks']:
        for line in block.get('lines', ()):
            text = ' '.join(''.join(span['text'] for span in line['spans']).split())
            if text:
                start, end = pymupdf.Point(0, 0) * page.rotation_matrix, pymupdf.Point(line['dir']) * page.rotation_matrix
                turn = turn_for((end.x - start.x, end.y - start.y))
                turns[turn] = turns.get(turn, 0) + len(text)
                found.append((text, pymupdf.Rect(line['bbox']) * page.rotation_matrix))
    letters = sum(sum(char.isalnum() for char in text) for text, _ in found)
    if letters < FEWEST_LETTERS or letters < STAMP_LETTERS and is_picture(page):
        return None
    return found, max(turns, key=turns.get)


def scanned_lines(page, service, folder):
    found = service._ocr_pdf_page(page, 'rapid', 'txt', {}, os.path.join(folder, 'page.png'))
    if not found.layout:
        return [], 0, []
    items, matrix = found.layout[:2]
    shown = matrix * page.rotation_matrix
    layer = [[text, [*start, *end], height] for text, start, end, height in found.lines]
    return [(text, pymupdf.Rect(box) * shown, score) for text, score, box in items], turn_for((shown.a, shown.b)), layer


def mirrored(page):
    turned = pymupdf.open()
    picture = page.get_pixmap(dpi=MIRROR_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    pixels = numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.stride)[:, :picture.width]
    turned.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, stream=cv2.imencode('.png', cv2.flip(pixels, 1))[1].tobytes())
    return turned


def clearness(lines):
    letters = sum(len(text) for text, _, _ in lines)
    return sum(score * len(text) for text, _, score in lines) / letters if letters else 0.0


def shines_through(page, lines, service, folder):
    with mirrored(page) as other:
        return clearness(scanned_lines(other[0], service, folder)[0]) > clearness(lines)


def readable(lines):
    return sum(score >= SURE and sum(char.isalpha() for char in word) >= WORD for text, _, score in lines for word in text.split()) >= SEEN_WORDS


def read_page(page, service, folder):
    size, typed = (round(page.rect.width, 1), round(page.rect.height, 1)), typed_lines(page)
    if typed:
        lines, turn = typed
        return {'size': size, 'turn': turn, 'blank': False, 'lines': [[text, upright(box, size, turn), 1.0] for text, box in lines], 'layer': []}
    look = look_at(page)
    if look.empty:
        return {'size': size, 'turn': 0, 'blank': True, 'lines': [], 'layer': []}
    lines, turn, layer = scanned_lines(page, service, folder)
    if look.doubtful and (not look.inked and not readable(lines) or shines_through(page, lines, service, folder)):
        return {'size': size, 'turn': 0, 'blank': True, 'lines': [], 'layer': []}
    return {'size': size, 'turn': turn, 'blank': False, 'lines': [[text, upright(box, size, turn), round(score, 3)] for text, box, score in lines], 'layer': layer}


def page_from(index, found):
    size = found['size'][::-1] if found['turn'] % 180 else found['size']
    lines = in_order([Line(text, tuple(box), score) for text, box, score in found['lines']])
    return PageRead(index, tuple(size), found['turn'], found['blank'], found.get('unread', False), lines, found['layer'])


class Tries:
    def __init__(self, context):
        self.context, self.scope, self.counted = context, f'{context.scope}/tries', {}

    def begin(self, index):
        if self.context.units:
            self.counted[index] = (self.context.units.find(self.scope, str(index)) or [0])[0] + 1
            self.context.units.keep(self.scope, str(index), [self.counted[index]])
        else:
            self.counted[index] = self.counted.get(index, 0) + 1
        return self.counted[index]


def read_carefully(pages, index, service, tries, context):
    size = tuple(pages[index].rect.br)
    while tries.begin(index) <= TRIES:
        try:
            with tempfile.TemporaryDirectory(prefix='pile_page_', ignore_cleanup_errors=True) as folder:
                return read_page(pages[index], service, folder)
        except Exception as error:
            context.check()
            if isinstance(error, (MemoryError, CodedError)):
                raise
            logger.warning('Page %s could not be read', index + 1, exc_info=True)
    return {'size': size, 'turn': 0, 'blank': False, 'unread': True, 'lines': [], 'layer': []}


def read_pages(path, context):
    service = context.hold(OCRService())
    service.rapid_quality, tries, found = QUALITY, Tries(context), []
    with pymupdf.open(path) as pages:
        total = pages.page_count
        for index in range(total):
            read = context.unit(['pile', VERSION, index, QUALITY], lambda index=index: read_carefully(pages, index, service, tries, context), of=total)
            context.check()
            found.append(page_from(index, read))
            context.report((index + 1) / total)
    return found
