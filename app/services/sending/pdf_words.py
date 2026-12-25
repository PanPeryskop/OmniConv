from dataclasses import dataclass

import numpy
import pymupdf
from pymupdf import mupdf

ZOOM = 1.5
FLAT = 10
TINY = 1.5
UNREADABLE = 1.8
DARK, LIGHT = 40, 240
SCAN = 0.6
MOST_COVERED = 0.5
SMALLEST_COVER = 5
EDGE = 1.5
PAINTED = ('fill-path', 'stroke-path', 'fill-shade', 'fill-imgmask')


@dataclass
class Word:
    kind: str
    text: str
    rect: pymupdf.Rect
    boxes: list
    page: int = 0
    under: str = ''


@dataclass
class Letter:
    text: str
    box: tuple
    order: int
    plain: bool
    unseen: bool


def content_log(page):
    found = []
    device = pymupdf.JM_new_bbox_device(found, False)
    mupdf.fz_run_page_contents(page.this, device, mupdf.FzMatrix(), mupdf.FzCookie())
    mupdf.fz_close_device(device)
    return found


def letters_of(span):
    red, green, blue = (span['color'] * 3)[:3] if len(span['color']) in (1, 3) else (1, 1, 1)
    plain = span['type'] == 0 and max(red, green, blue) < 0.6 and span['opacity'] > 0.5 and span['size'] >= TINY
    unseen = span['type'] == 3 or span['opacity'] == 0
    return [Letter(chr(char[0]) if char[0] > 0 else '', char[3], span['seqno'], plain, unseen) for char in span['chars']]


def follows(last, box, space):
    size = max(min(box[2] - box[0], box[3] - box[1]), min(last[2] - last[0], last[3] - last[1]), 1)
    level = abs(box[1] - last[1]) < size or abs(box[3] - last[3]) < size
    upright = abs(box[0] - last[0]) < size or abs(box[2] - last[2]) < size
    gaps = max(box[0] - last[2], last[0] - box[2]), max(box[1] - last[3], last[1] - box[3])
    return level and gaps[0] < size * space and gaps[1] < 0 or upright and gaps[1] < size * space and gaps[0] < 0


def words_of(letters):
    word = []
    for letter in letters:
        if not letter.text.strip():
            if word:
                yield word
            word = []
            continue
        if word:
            if not follows(word[-1].box, letter.box, 0.3):
                yield word
                word = []
        word.append(letter)
    if word:
        yield word


def inside(box, area, share=0.9):
    width, height = min(box[2], area[2]) - max(box[0], area[0]), min(box[3], area[3]) - max(box[1], area[1])
    size = (box[2] - box[0]) * (box[3] - box[1])
    return width > 0 and height > 0 and (size <= 0 or width * height >= share * size)


def touches(box, area):
    return min(box[2], area[2]) > max(box[0], area[0]) and min(box[3], area[3]) > max(box[1], area[1])


def union(boxes):
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def unreadable(word):
    sides = [(letter.box[2] - letter.box[0], letter.box[3] - letter.box[1]) for letter in word]
    whole = union([letter.box for letter in word])
    return max(map(max, sides)) < UNREADABLE or len(word) > 2 and min(whole[2] - whole[0], whole[3] - whole[1]) < UNREADABLE


class PageView:
    def __init__(self, page):
        self.page = page
        self.picture = None

    def pixels(self):
        if self.picture is None:
            shot = self.page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), alpha=False, colorspace=pymupdf.csRGB)
            self.picture = numpy.frombuffer(shot.samples, numpy.uint8).reshape(shot.height, shot.stride)[:, :shot.width * 3].reshape(shot.height, shot.width, 3)
        return self.picture

    def part(self, box, inset=0.0):
        origin = self.page.rect
        x0, y0, x1, y1 = (int(value * ZOOM) for value in (box[0] - origin.x0 + inset, box[1] - origin.y0 + inset, box[2] - origin.x0 - inset, box[3] - origin.y0 - inset))
        return self.pixels()[max(0, y0):max(0, y1, y0 + 1), max(0, x0):max(0, x1, x0 + 1)]

    def flat(self, box, inset=0.0):
        part = self.part(box, inset)
        return not part.size or int((part.max(axis=(0, 1)) - part.min(axis=(0, 1))).max()) <= FLAT


def opaque_images(page):
    return [tuple(info['bbox']) for info in page.get_image_info() if not info.get('has-mask') and not any(abs(value) > 0.01 for value in info['transform'][1:3])]


def close(one, two):
    return all(abs(first - second) < 1.5 for first, second in zip(one, two))


class PageSecrets:
    def __init__(self, page):
        self.page, self.view = page, PageView(page)
        self.words, self.boxes, self.covers, self.scanned = [], [], [], 0
        log = page.get_bboxlog()
        own = len(content_log(page)) if page.first_annot or page.first_widget else len(log)
        images = [(order, box) for order, (kind, box, *_rest) in enumerate(log[:own]) if kind == 'fill-image']
        self.paths = [(order, box, order >= own) for order, (kind, box, *_rest) in enumerate(log) if kind in PAINTED]
        self.log, self.images = log, images
        self.letters = [letter for span in page.get_texttrace() if span['seqno'] < own for letter in letters_of(span)]
        area = abs(page.rect.width * page.rect.height) or 1
        self.scan_like = images and self.image_share([box for _order, box in images], area) >= SCAN
        self.solid = opaque_images(page) if images and self.letters else []
        self.read_words()
        self.read_boxes(area)
        self.read_layer()

    def image_share(self, boxes, area):
        page = self.page.rect
        grid = numpy.zeros((40, 40), bool)
        for x0, y0, x1, y1 in boxes:
            left, right = ((value - page.x0) / (page.width or 1) * 40 for value in (x0, x1))
            top, bottom = ((value - page.y0) / (page.height or 1) * 40 for value in (y0, y1))
            grid[max(0, round(top)):max(0, round(bottom)), max(0, round(left)):max(0, round(right))] = True
        return grid.mean()

    def read_words(self):
        paths = numpy.array([box for _order, box, _annot in self.paths], float).reshape(-1, 4)
        orders = numpy.array([order for order, _box, _annot in self.paths], int)
        found, sheet = [], tuple(self.page.rect)
        for word in words_of(self.letters):
            box = union([letter.box for letter in word])
            if not any(letter.text.isalnum() for letter in word):
                continue
            if not touches(box, sheet):
                found.append(self.word('off_page', word))
                continue
            near = (paths[:, 0] < box[2]) & (paths[:, 2] > box[0]) & (paths[:, 1] < box[3]) & (paths[:, 3] > box[1]) if len(paths) else numpy.zeros(0, bool)
            above = near & (orders > word[0].order) if len(paths) else near
            if above.any():
                hidden = self.under_paths(word, [tuple(paths[index]) for index in numpy.flatnonzero(above)])
                if hidden:
                    found.append(hidden)
                    self.covers += [self.paths[index][1] for index in numpy.flatnonzero(above) if self.paths[index][2] and inside(union(hidden.boxes), self.paths[index][1], 0.5)]
                    continue
            read = self.read_from_scan(word, box)
            if read:
                self.scanned += 1
                continue
            if read is None:
                found.append(self.word('behind_picture', word))
            elif word[0].unseen or unreadable(word):
                found.append(self.word('invisible', word))
            elif not (all(letter.plain for letter in word) and not near.any() and not any(touches(box, area) for _order, area in self.images)) and self.view.flat(box):
                found.append(self.word('invisible', word))
        self.words = found

    def word(self, kind, letters, under=''):
        boxes = [letter.box for letter in letters]
        return Word(kind, ''.join(letter.text for letter in letters), pymupdf.Rect(union(boxes)), boxes, under=under)

    def under_paths(self, word, paths):
        gone = [letter for letter in word if any(inside(letter.box, path, 0.6) for path in paths) and self.view.flat(letter.box, 0.4)]
        return self.word('covered', gone, 'box') if any(letter.text.isalnum() for letter in gone) else None

    def read_from_scan(self, word, box):
        middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        point = (middle[0] - 0.1, middle[1] - 0.1, middle[0] + 0.1, middle[1] + 0.1)
        under = [area for order, area in self.images if order > word[0].order and inside(box, area)]
        if word[0].unseen:
            return any(inside(point, area) for _order, area in self.images)
        if not under:
            return False
        if self.scan_like:
            return True
        return None if any(close(area, solid) for area in under for solid in self.solid) else False

    def read_boxes(self, area):
        for order, box, annot in self.paths:
            width, height = box[2] - box[0], box[3] - box[1]
            if min(width, height) < SMALLEST_COVER or width * height > MOST_COVERED * area or not touches(box, tuple(self.page.rect)):
                continue
            if not any(before < order and inside(box, image, 0.6) for before, image in self.images):
                continue
            if any(kind not in ('ignore-text', 'stroke-path') and touches(box, other) for kind, other, *_rest in self.log[order + 1:]):
                continue
            part = self.view.part(box, 1.0)
            if part.size and self.view.flat(box, 1.0) and (part.max() <= DARK or part.min() >= LIGHT) and self.picture_below(box, order):
                self.boxes.append(pymupdf.Rect(box))
                if annot:
                    self.covers.append(box)

    def read_layer(self):
        known = {box for word in self.words for box in word.boxes}
        for word in words_of(self.letters) if self.boxes else ():
            gone = [letter for letter in word if letter.box not in known and self.in_box(letter) and self.in_layer(letter)]
            if any(letter.text.isalnum() for letter in gone):
                self.words.append(self.word('covered', gone, 'box'))

    def in_box(self, letter):
        x, y = (letter.box[0] + letter.box[2]) / 2, (letter.box[1] + letter.box[3]) / 2
        return any(area.x0 < x < area.x1 and area.y0 < y < area.y1 for area in self.boxes)

    def in_layer(self, letter):
        return letter.unseen or any(order > letter.order and inside(letter.box, area) for order, area in self.images)

    def picture_below(self, box, order):
        for info in self.page.get_image_info(xrefs=True):
            if not info['xref'] or not inside(box, info['bbox'], 0.6) or not any(before < order and close(info['bbox'], image) for before, image in self.images):
                continue
            try:
                back = ~pymupdf.Matrix(info['transform'])
                spot = pymupdf.Rect(box[0] + EDGE, box[1] + EDGE, box[2] - EDGE, box[3] - EDGE) * back
                pixels = pymupdf.Pixmap(self.page.parent, info['xref'])
                if pixels.colorspace and pixels.colorspace.n > 1:
                    pixels = pymupdf.Pixmap(pymupdf.csGRAY, pixels)
            except (RuntimeError, ValueError, mupdf.FzErrorBase):
                continue
            gray = numpy.frombuffer(pixels.samples, numpy.uint8).reshape(pixels.height, pixels.stride)[:, ::pixels.n]
            x0, y0, x1, y1 = int(spot.x0 * pixels.width), int(spot.y0 * pixels.height), int(spot.x1 * pixels.width), int(spot.y1 * pixels.height)
            part = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)][:, :pixels.width]
            if part.size and float(part.std()) > 12:
                return True
        return False

    def phrases(self):
        found = []
        for word in self.words:
            last = found[-1] if found else None
            if last and (last.kind, last.under) == (word.kind, word.under):
                if follows(last.boxes[-1], word.boxes[0], 1.6):
                    last.text += f' {word.text}'
                    last.rect |= word.rect
                    last.boxes = [*last.boxes, *word.boxes]
                    continue
            found.append(Word(word.kind, word.text, pymupdf.Rect(word.rect), list(word.boxes), under=word.under))
        return found

    def visible_letters(self):
        hidden = {box for word in self.words for box in word.boxes}
        return [letter.box for letter in self.letters if letter.box not in hidden and letter.text.strip()]
