import logging
from dataclasses import dataclass, field

import numpy as np
import pymupdf

from . import pdf_tags

logger = logging.getLogger(__name__)
MAX_CONTENT = 600_000
SAFE_AFTER = {b'ET', b'q', b'Q', b'cm', b'EMC', b'Do', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'S', b's', b'n', b'sh'}
LINE_OPS = {b'Tm', b'Td', b'TD', b'T*', b"'", b'"'}
CLEAN_TEXT_STATE = b'0 Tc 0 Tw 100 Tz 0 Ts 0 Tr\n'


@dataclass
class Place:
    first: int
    anchor: tuple = None
    before: list = field(default_factory=list)


def text_words(page):
    return page.get_text('words')


def plain(words):
    return ''.join(''.join(word[4].split()) for word in words)


def middle(word):
    return (word[0] + word[2]) / 2, (word[1] + word[3]) / 2


def covered(word, rects):
    x, y = middle(word)
    return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in rects)


def places(page, groups, written):
    words = order_words(text_words(page), written, lambda word: word[5:7])
    removed = [[index for index, word in enumerate(words) if covered(word, rects)] for rects in groups]
    gone = {index for indexes in removed for index in indexes}
    left = plain(word for index, word in enumerate(words) if index not in gone)
    found = []
    for indexes in removed:
        if not indexes:
            found.append(None)
            continue
        first = indexes[0]
        found.append(Place(first, middle(words[first - 1]) if first else None, [word for index, word in enumerate(words[:first]) if index not in gone]))
    return found, left


@dataclass
class Cut:
    offset: int
    matrix: pymupdf.Matrix
    depth: int = 0
    marked: int = 0
    line: pymupdf.Matrix = None


def next_line(value, numbers, line, leading):
    if value == b'Tm':
        return pymupdf.Matrix(*map(float, numbers[-6:])), leading
    if value in (b'Td', b'TD'):
        x, y = map(float, numbers[-2:])
        return pymupdf.Matrix(1, 0, 0, 1, x, y) * line, -y if value == b'TD' else leading
    return pymupdf.Matrix(1, 0, 0, 1, 0, -leading) * line, leading


def cut_points(data):
    cuts, stack, tags = [Cut(0, pymupdf.Matrix(1, 1))], [], []
    matrix, numbers, start = pymupdf.Matrix(1, 1), [], None
    text_tags, line, leading = None, pymupdf.Matrix(1, 1), 0.0
    for kind, value, offset in pdf_tags.tokens(data):
        if kind == 'operand':
            start = offset if start is None else start
            numbers.append(value)
            continue
        if value == b'BI?':
            return []
        at = offset if start is None else start
        hidden = b'/Artifact' in tags or b'/OC' in tags
        if value in LINE_OPS:
            if text_tags == len(tags) and not hidden:
                cuts.append(Cut(at, pymupdf.Matrix(matrix), len(stack), len(tags), pymupdf.Matrix(line)))
            line, leading = next_line(value, numbers, line, leading)
        elif value == b'TL':
            leading = float(numbers[-1])
        elif value == b'BT':
            text_tags, line = len(tags), pymupdf.Matrix(1, 1)
        elif value == b'ET':
            text_tags = None
        elif value in (b'BDC', b'BMC'):
            tags.append(numbers[0] if numbers else b'')
        elif value == b'EMC' and tags:
            tags.pop()
        elif value == b'q':
            stack.append((pymupdf.Matrix(matrix), leading))
        elif value == b'Q' and stack:
            matrix, leading = stack.pop()
        elif value == b'cm':
            matrix = pymupdf.Matrix(*map(float, numbers[-6:])) * matrix
        numbers, start = [], None
        if value in SAFE_AFTER and text_tags is None and not (b'/Artifact' in tags or b'/OC' in tags):
            cuts.append(Cut(offset + len(value), pymupdf.Matrix(matrix), len(stack), len(tags)))
    return cuts


class Draft:
    def __init__(self, page):
        self.doc = page.parent
        self.page = page

    def show(self, contents):
        self.doc.xref_set_key(self.page.xref, 'Contents', contents)
        self.page = self.doc.reload_page(self.page)
        return self.page


def gray(page):
    pix = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).astype(np.int16)


def edge(cuts, letters, length):
    low, high = 0, len(cuts)
    while low < high:
        at = (low + high) // 2
        if letters(cuts[at].offset) <= length:
            low = at + 1
        else:
            high = at
    return low


def best_cut(cuts, letters, length):
    if not cuts:
        return None
    last = edge(cuts, letters, length)
    fitting = cuts[edge(cuts, letters, length - 1):last]
    return min(reversed(fitting), key=lambda cut: (cut.depth, cut.marked, cut.line is not None), default=None)


def wrapped(stream, cut):
    inverse = pymupdf.Matrix(cut.matrix)
    if inverse.invert():
        return None
    numbers = lambda matrix: ' '.join(f'{value:.8f}' for value in matrix).encode()
    head = b'' if cut.matrix == pymupdf.Matrix(1, 1) else numbers(inverse) + b' cm\n'
    piece = b'\nq\n' + head + CLEAN_TEXT_STATE + stream + b'\nQ\n'
    return b'\nET' + piece + b'BT\n' + numbers(cut.line) + b' Tm\n' if cut.line else piece


def merged(sheet, old, inserts, left):
    doc = sheet.doc
    data = b'\n'.join(doc.xref_stream(xref) or b'' for xref in old)
    if len(data) > MAX_CONTENT:
        return False
    cuts = cut_points(data)
    draft = doc.get_new_xref()
    doc.update_object(draft, '<<>>')
    known = {}

    def letters(end):
        if end not in known:
            doc.update_stream(draft, data[:end] or b' ')
            known[end] = plain(text_words(sheet.show(f'{draft} 0 R')))
        return len(known[end])

    pieces = []
    for place, streams in sorted(inserts, key=lambda item: item[0].first):
        before = plain(place.before)
        stream = b'\n'.join(doc.xref_stream(xref) or b'' for xref in streams)
        cut = best_cut([cut for cut in cuts if not cut.marked or b'BDC' not in stream], letters, len(before))
        if cut is None or known.get(cut.offset, before) != before or not left.startswith(before):
            return False
        piece = wrapped(stream, cut)
        if piece is None:
            return False
        pieces.append((cut.offset, piece))
    parts, at = [], 0
    for offset, piece in pieces:
        parts += [data[at:offset], piece]
        at = offset
    doc.update_stream(draft, b''.join([*parts, data[at:]]))
    sheet.show(f'{draft} 0 R')
    return True


def restore(page, inserts, left):
    inserts = [(place, streams) for place, streams in inserts if place and streams]
    if not inserts:
        return page
    doc = page.parent
    contents = doc.xref_get_key(page.xref, 'Contents')[1]
    used = {xref for _place, streams in inserts for xref in streams}
    old = [xref for xref in page.get_contents() if xref not in used]
    sheet = Draft(doc.reload_page(page))
    picture, words = gray(sheet.page), sorted(plain(text_words(sheet.page)))
    try:
        if merged(sheet, old, inserts, left) and sorted(plain(text_words(sheet.page))) == words \
                and (np.abs(gray(sheet.page) - picture) > 40).mean() < 0.0001:
            return sheet.page
    except Exception:
        logger.debug('Reading order could not be restored', exc_info=True)
    return sheet.show(contents)


def follow(items, belongs, holds, written):
    order = list(items)
    mine = {index: [entry for entry in order if belongs(entry, item)] for index, item in written.items() if item['place']}
    moving = sorted((index for index in mine if mine[index]), key=lambda index: (written[index]['step'], written[index]['place'].first))
    for _pass in moving:
        before = [id(entry) for entry in order]
        for index in moving:
            order = moved(order, mine, index, holds, written)
        if before == [id(entry) for entry in order]:
            break
    return order


def moved(order, mine, index, holds, written):
    anchor = written[index]['place'].anchor
    own = {id(entry) for entry in mine[index]}
    rest = [entry for entry in order if id(entry) not in own]
    after = lambda found: next((i + 1 for i in range(len(rest) - 1, -1, -1) if found(rest[i])), None)
    at = after(lambda entry: holds(entry, anchor)) if anchor else 0
    if at is None:
        source = next((other for other in mine if other != index and covered((*anchor, *anchor), written[other]['home'])), None)
        near = {id(entry) for entry in mine.get(source, [])}
        at = after(lambda entry: id(entry) in near)
    return order if at is None else rest[:at] + mine[index] + rest[at:]


def starts(x, y, item):
    return any(abs(word['chars'][0][1] - x) < 1.5 and word['baseline'] - word['size'] < y < word['baseline'] + word['size'] * 0.2 for word in item['words'] if word['chars'])


def order_blocks(blocks, written):
    inside = lambda block, point: block['bbox'][0] <= point[0] <= block['bbox'][2] and block['bbox'][1] <= point[1] <= block['bbox'][3]
    first = lambda block: (block['lines'][0]['bbox'][0], block['baseline'] - 1)
    return follow(blocks, lambda block, item: starts(*first(block), item), inside, written)


def order_words(words, written, line_of=lambda word: word[4:6]):
    if not written:
        return words
    lines = {}
    for word in words:
        lines.setdefault(tuple(line_of(word)), []).append(word)
    held = lambda line, point: any(word[0] <= point[0] <= word[2] and word[1] <= point[1] <= word[3] for word in line)
    own = lambda line, item: starts(line[0][0], (line[0][1] + line[0][3]) / 2, item)
    return [word for line in follow(lines.values(), own, held, written) for word in line]
