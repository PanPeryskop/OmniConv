import re
from dataclasses import dataclass
from statistics import median

import pymupdf

from .meaning import NUMBER_RE, PEOPLE, OWNER_RE, folded

BOXES = '☐□▢❏❑❒◻\uf0a8\uf06f\uf071\uf02a'
FILL_RE = re.compile(r'(?:[._\u2026]\s?){4,}|\u2026{2,}|_{3,}|(?:\|\s*_+\s*)+\|?|[\u2514\u2534\u2518\u2500]{3,}')
LETTERED_RE = re.compile(r'^([A-ZĄĆĘŁŃÓŚŹŻ]|[IVX]{1,4})\.((?:\s?\d{1,2}\.)*)\s*(?=\S)')
WIDE_GAP = 2.5
NUMBERED_RE = re.compile(r'\W*\d{1,3}\.(?:\s|\d)')
MAX_LABEL = 160
MAX_HELP = 240
SAME_ROW = 4
PART_GAP = 14
HELP_GAP = 4
WEAK = 3
COLUMN_HEAD = 60
FULL_FONT = 1.22


@dataclass
class Char:
    text: str
    rect: pymupdf.Rect
    size: float
    bold: bool = False


@dataclass
class Piece:
    rect: pymupdf.Rect
    text: str
    size: float = 0
    bold: bool = False
    boxed: bool = False


@dataclass
class Heading:
    rect: pymupdf.Rect
    text: str
    level: int


def flush(pieces, chars, boxed):
    while chars and chars[0].text.isspace():
        chars = chars[1:]
    text = ''.join(char.text for char in chars).strip()
    if text and not FILL_RE.fullmatch(text):
        rect = pymupdf.Rect(chars[0].rect)
        for char in chars:
            if not char.text.isspace():
                rect |= char.rect
        pieces.append(Piece(rect, ' '.join(text.split()), chars[0].size, chars[0].bold, boxed))


def line_pieces(chars):
    pieces, current, last = [], [], None
    fills = [match.span() for match in FILL_RE.finditer(''.join(char.text for char in chars))]
    boxed = False
    for index, char in enumerate(chars):
        blank = any(start <= index < end for start, end in fills)
        box = char.text in BOXES
        if blank or box or last is not None and not char.text.isspace() and char.rect.x0 - last > WIDE_GAP * max(4, char.size):
            flush(pieces, current, boxed)
            current, boxed = [], box
        if not blank and not box:
            current.append(char)
        if not char.text.isspace():
            last = char.rect.x1
    flush(pieces, current, boxed)
    return pieces


def page_lines(page):
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE)['blocks']:
        for line in block.get('lines', ()):
            chars = [Char(char['c'], pymupdf.Rect(char['bbox']), span['size'], bool(span['flags'] & pymupdf.TEXT_FONT_BOLD)) for span in line['spans'] for char in span['chars']]
            if chars and abs(line['dir'][1]) < 0.1:
                yield chars


def read_pieces(page):
    return [piece for chars in page_lines(page) for piece in line_pieces(chars)]


def from_words(lines):
    pieces = []
    for text, rect in lines:
        width = rect.width / max(1, len(text))
        pieces += line_pieces([Char(char, pymupdf.Rect(rect.x0 + index * width, rect.y0, rect.x0 + (index + 1) * width, rect.y1), rect.height * 0.72) for index, char in enumerate(text)])
    return pieces


def capitals(text):
    letters = [char for char in text if char.isalpha()]
    return len(letters) >= 8 and sum(char.isupper() for char in letters) > 0.85 * len(letters)


def names_person(text):
    plain = folded(text)
    return bool(OWNER_RE.search(plain) or any(pattern.search(plain) for _, pattern in PEOPLE))


def level_of(piece, body):
    text = piece.text.strip()
    lettered = LETTERED_RE.match(text)
    if lettered and len(text) > len(lettered.group()) + 3 and (piece.size >= body * 1.1 or piece.bold or capitals(text)):
        return 1 + len(re.findall(r'\d+', lettered.group(2)))
    if text[:1].islower() or len(text) > 120 or not any(char.isalpha() for char in text) or NUMBER_RE.match(folded(text)) and re.match(r'\W*\d', text):
        return None
    if piece.size >= body * FULL_FONT or capitals(text) or piece.bold and piece.size >= body * 0.95 and letters(text) >= 8:
        return 1 if names_person(text) or piece.size >= body * FULL_FONT else 2
    return None


def headings(pieces, labels=()):
    if not pieces:
        return []
    body = median(piece.size for piece in pieces for _ in range(min(20, len(piece.text) // 10 + 1)))
    found = []
    for piece in sorted(pieces, key=lambda item: (item.rect.y0, item.rect.x0)):
        level = None if piece.boxed or id(piece) in labels and not LETTERED_RE.match(piece.text) else level_of(piece, body)
        if not level:
            continue
        last = found[-1] if found else None
        if last and not LETTERED_RE.match(piece.text) and 0 <= piece.rect.y0 - last.rect.y1 < piece.rect.height * 0.6 and abs(piece.size - last.rect.height / 1.2) < 4 and piece.rect.x0 - last.rect.x0 < 40:
            last.text, last.rect = f'{last.text} {piece.text}', last.rect | piece.rect
            continue
        found.append(Heading(pymupdf.Rect(piece.rect), piece.text, level))
    return found


def chain(marks, rect, before=()):
    stack = list(before)
    for mark in marks:
        if (mark.rect.y0 + mark.rect.y1) / 2 >= rect.y1 - 1 or mark.rect.x0 >= rect.x1:
            continue
        beside = [other for other in marks if other is not mark and abs(other.rect.y0 - mark.rect.y0) < SAME_ROW]
        if any(mark.rect.x0 < other.rect.x0 <= rect.x0 + 5 for other in beside):
            continue
        stack = [item for item in stack if item.level < mark.level] + [mark]
    return stack


def shared(first, second, low, high):
    return min(getattr(first, high), getattr(second, high)) - max(getattr(first, low), getattr(second, low))


def distance(piece, rect, kind, closed=False):
    box = piece.rect
    beside, over = shared(box, rect, 'y0', 'y1'), shared(box, rect, 'x0', 'x1')
    if kind in ('check', 'radio'):
        if beside <= 0.35 * min(box.height, rect.height):
            return None
        return box.x0 - rect.x1 if box.x0 >= rect.x1 - 4 else 60 + rect.x0 - box.x1 if box.x1 <= rect.x0 + 3 else None
    if over > 4 and box.y1 <= rect.y0 + 6 and rect.y0 - box.y1 < 14:
        return max(0, rect.y0 - box.y1) + max(0, box.x0 - rect.x0) * 0.05
    if beside > 0.35 * min(box.height, rect.height) and box.x1 <= rect.x0 + 4:
        return (rect.x0 - box.x1) * 0.4 + 3
    if not closed and over > 4 and -2 <= box.y0 - rect.y1 < 6 and box.height < 12:
        return (2 if piece.text.startswith('(') else 9) + box.y0 - rect.y1
    return None


def in_line(one, two):
    return abs(one.x0 - two.x0) < 3 or abs(one.x1 - two.x1) < 3


def follows(one, two, size):
    return in_line(one.rect, two.rect) and -1 <= two.rect.y0 - one.rect.y1 < 0.45 * size and abs(one.size - two.size) < 0.6


def paragraph(piece, pieces):
    found = [piece]
    for _ in range(2):
        above = next((other for other in pieces if not other.boxed and other not in found and follows(other, found[0], piece.size)), None)
        if not above or NUMBERED_RE.match(found[0].text):
            break
        found.insert(0, above)
    for _ in range(2):
        below = next((other for other in pieces if not other.boxed and other not in found and follows(found[-1], other, piece.size)), None)
        if not below or NUMBERED_RE.match(below.text):
            break
        found.append(below)
    return found


def tidy(text, limit=MAX_LABEL):
    text = re.sub(r'\s*[\u2070\u00b9\u00b2\u00b3*]+(?=\s|$)', '', ' '.join(text.split())).strip(' :.,;_…|')
    return '' if not any(char.isalnum() for char in text) else text if len(text) <= limit else f'{text[:limit].rpartition(" ")[0]}…'


def inside(piece, area):
    box = piece.rect & area
    return not box.is_empty and box.get_area() > 0.6 * piece.rect.get_area()


def belongs_above(found, rect, others):
    top, gap = found[0].rect, rect.y0 - found[-1].rect.y1
    return any(-1 <= top.y0 - other.y1 < gap + HELP_GAP and shared(top, other, 'x0', 'x1') > 4 for other in others)


def label_of(field, pieces, others):
    rect, area = pymupdf.Rect(field.rect), pymupdf.Rect(field.area) if field.area else None
    if area and field.kind == 'text':
        within = sorted((piece for piece in pieces if inside(piece, area) and piece.rect.y0 < rect.y1 - 2 and not piece.boxed), key=lambda item: (round(item.rect.y0 / 3), item.rect.x0))
        if within:
            stop = next((index for index, piece in enumerate(within[1:], 1) if NUMBERED_RE.match(piece.text)), len(within))
            return within[:stop] + (row_title(area, pieces) if letters(' '.join(piece.text for piece in within[:stop])) < WEAK else [])
    scored = []
    for number, piece in enumerate(pieces):
        score = distance(piece, rect, field.kind, bool(area))
        if score is None or score > 90:
            continue
        found = paragraph(piece, pieces) if piece.rect.width > 24 else [piece]
        above = field.kind == 'text' and piece.rect.y1 <= rect.y0 + 6
        scored.append((score, number, found, above))
    if any(not above for *_, above in scored):
        scored = [(score + 40 * (above and belongs_above(found, rect, others)), number, found) for score, number, found, above in scored]
    return min(scored, key=lambda item: item[:2])[2] if scored else []


def letters(text):
    return sum(char.isalpha() for char in text)


def row_title(area, pieces):
    left = [piece for piece in pieces if piece.rect.x1 <= area.x0 + 2 and area.y0 - 2 <= (piece.rect.y0 + piece.rect.y1) / 2 <= area.y1 + 2 and letters(piece.text) >= WEAK]
    if not left:
        return []
    edge = max(left, key=lambda piece: piece.rect.x1).rect
    return sorted((piece for piece in left if shared(piece.rect, edge, 'x0', 'x1') > 0), key=lambda piece: piece.rect.y0)[:3]


def columns(fields, pieces):
    stacks = []
    for field in sorted((field for field in fields if field.kind == 'text' and field.area and not field.cells), key=lambda item: item.rect[1]):
        area = field.area
        stack = next((stack for stack in stacks if abs(stack[-1].area[0] - area[0]) < 3 and abs(stack[-1].area[2] - area[2]) < 3 and abs(area[1] - stack[-1].area[3]) < 4), None)
        if stack:
            stack.append(field)
        else:
            stacks.append([field])
    return [stack for stack in stacks if len(stack) > 1 and not any(inside(piece, field.area) for field in stack for piece in pieces)]


def name_columns(fields, pieces):
    used, stacks = set(), columns(fields, pieces)
    for stack in stacks:
        if not any(other is not stack and abs(other[0].area[1] - stack[0].area[1]) < 3 for other in stacks):
            continue
        top = pymupdf.Rect(stack[0].area)
        above = [piece for piece in pieces if top.x0 - 3 <= (piece.rect.x0 + piece.rect.x1) / 2 <= top.x1 + 3 and piece.rect.width < top.width + 12 and -3 <= top.y0 - piece.rect.y1 < COLUMN_HEAD and letters(piece.text) >= WEAK - 1]
        above.sort(key=lambda piece: piece.rect.y0)
        start = next((index for index in range(len(above) - 1, 0, -1) if above[index].rect.y0 - above[index - 1].rect.y1 > 8), 0)
        head = tidy(' '.join(piece.text for piece in above[start:]))
        used |= {id(piece) for piece in above}
        for number, field in enumerate(stack, 1):
            field.row, field.label = number, head
    return used


def group_of(field, pieces, floor=0):
    rect = pymupdf.Rect(field.rect)
    above = [piece for piece in pieces if not piece.boxed and piece.rect.y0 >= floor and piece.rect.y1 <= rect.y1 and rect.y0 - piece.rect.y1 < 120 and piece.rect.x0 <= rect.x0 + 12 and (NUMBERED_RE.match(piece.text) or piece.text.endswith((':', '?')))]
    return max(above, key=lambda piece: (piece.rect.y1, piece.rect.x0)).text if above else ''


def describe(fields, pieces, before=()):
    lettered = {id(mark) for mark in pieces if LETTERED_RE.match(mark.text) and not mark.boxed}
    known = [piece for piece in pieces if id(piece) not in lettered]
    rects, labels = [pymupdf.Rect(field.rect) for field in fields], set()
    for field, rect in zip(fields, rects, strict=True):
        found = label_of(field, known, [other for other in rects if other is not rect])
        labels |= {id(piece) for piece in found}
        field.label = tidy(' '.join(piece.text for piece in found)) or tidy(field.help) or readable(field.name)
        field.help = tidy(field.help, MAX_HELP)
    labels |= name_columns(fields, known)
    marks = headings(pieces, labels)
    for field, rect in zip(fields, rects, strict=True):
        field.sections = [tidy(mark.text) for mark in chain(marks, rect, before)]
        if field.kind in ('check', 'radio'):
            field.group = tidy(group_of(field, known, max((mark.rect.y0 for mark in chain(marks, rect)), default=0)))
    return chain(marks, pymupdf.Rect(0, 1e6, 1e6, 1e6), before)


def readable(name):
    last = re.sub(r'\[\d+\]', '', name or '').split('.')[-1]
    return ' '.join(re.sub(r'(?<=[a-ząćęłńóśźż])(?=[A-ZĄĆĘŁŃÓŚŹŻ])|[_-]+', ' ', last).split())


def in_reading_order(fields):
    ordered = sorted(fields, key=lambda item: (item.page, item.rect[1]))
    rows = []
    for field in ordered:
        middle = (field.rect[1] + field.rect[3]) / 2
        if rows and rows[-1][0].page == field.page and middle < rows[-1][0].rect[3]:
            rows[-1].append(field)
        else:
            rows.append([field])
    return [field for row in rows for field in sorted(row, key=lambda item: item.rect[0])]


def continues(first, second):
    one, two = first.rect, second.rect
    if not first.cells or not second.cells or first.page != second.page or abs(one[1] - two[1]) > SAME_ROW or not 0 <= two[0] - one[2] < PART_GAP:
        return False
    return second.label in (first.label, '', '-', '/', '.')


def with_parts(fields):
    joined = []
    for field in fields:
        last = joined[-1] if joined else None
        if last and continues(last, field):
            last.parts = [*(last.parts or [part_of(last)]), part_of(field)]
            last.cells += field.cells
            last.rect = tuple(pymupdf.Rect(last.rect) | pymupdf.Rect(field.rect))
        else:
            joined.append(field)
    return joined


def part_of(field):
    return {'rect': list(field.rect), 'cells': field.cells, 'name': field.name}
