import gzip
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from difflib import SequenceMatcher

import pymupdf

MARGIN = 0.1
REPEATED = 0.5
SURE, SURE_DIGITS = 0.9, 0.95
SAME_SIGNS = str.maketrans({'“': '"', '”': '"', '„': '"', '’': "'", '‘': "'", '–': '-', '—': '-', '\u2212': '-', '\u00ad': '', '\u00a0': ' '})
HYPHENS = '-\u00ad\u2010'
FEWEST_LINES = 6
SAME_EDGE = 0.85
PAGE_NUMBER = re.compile(r'\W*(?:(?:strona|str|page|p|seite|s|p[áa]gina|p[áa]g)\W*)?\d{1,4}(?:\s*(?:z|of|von|de|/)\s*\d{1,4})?\W*', re.I)


def key_of(text):
    return unicodedata.normalize('NFKC', text).translate(SAME_SIGNS)


def share(rect, page):
    shown = rect * page.rotation_matrix
    shown.normalize()
    width, height = page.rect.width or 1, page.rect.height or 1
    return [round(shown.x0 / width, 4), round(shown.y0 / height, 4), round(shown.x1 / width, 4), round(shown.y1 / height, 4)]


@dataclass
class Word:
    text: str
    places: list
    line: int = 0
    block: int = 0
    cell: tuple | None = None
    unsure: bool = False
    scan: bool = False
    key: str = ''

    def __post_init__(self):
        self.key = self.key or key_of(self.text)
        self.places = [(page, list(box)) for page, box in self.places]
        self.cell = tuple(self.cell) if self.cell else None


@dataclass
class Text:
    words: list = field(default_factory=list)
    edges: list = field(default_factory=list)
    heads: dict = field(default_factory=dict)

    def save(self, path):
        with gzip.open(path, 'wt', encoding='utf-8') as handle:
            json.dump(asdict(self), handle, ensure_ascii=False)

    @classmethod
    def load(cls, path):
        with gzip.open(path, 'rt', encoding='utf-8') as handle:
            content = json.load(handle)
        return cls([Word(**word) for word in content['words']], [[Word(**word) for word in line] for line in content['edges']], content['heads'])


def tables_of(page):
    if sum(4 if item[0] in ('re', 'qu') else 1 for drawing in page.get_cdrawings() for item in drawing['items']) < FEWEST_LINES:
        return []
    found = []
    for table in page.find_tables().tables:
        cells = [(row, column, pymupdf.Rect(box)) for row, line in enumerate(table.rows) for column, box in enumerate(line.cells) if box]
        if len(cells) > 1 and table.col_count > 1:
            found.append((pymupdf.Rect(table.bbox), cells))
    return found


def cell_at(tables, box):
    middle = pymupdf.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
    for number, (area, cells) in enumerate(tables):
        if middle in area:
            return next(((number, row, column) for row, column, place in cells if middle in place), None)
    return None


def text_lines(page, number):
    tables, lines, starts = tables_of(page), defaultdict(list), {}
    for x0, y0, x1, y1, text, block, line, _word in page.get_text('words'):
        if not key_of(text).strip():
            continue
        box = pymupdf.Rect(x0, y0, x1, y1)
        cell = cell_at(tables, box)
        name = ('cell', *cell) if cell else (block, line)
        if cell:
            starts.setdefault(cell[0], len(lines))
        lines[name].append(Word(text, [(number, share(box, page))], line, block, (number, *cell) if cell else None))
    order = {name: (starts[name[1]], *name[1:]) if name[0] == 'cell' else (place, -1, 0, 0) for place, name in enumerate(lines)}
    return [lines[name] for name in sorted(lines, key=order.get)]


def part_of(box, start, end, length, size):
    x0, y0, x1, y1 = box
    step = (x1 - x0) / max(1, length)
    return [round(min(1, max(0, value)), 4) for value in ((x0 + start * step) / size[0], y0 / size[1], (x0 + end * step) / size[0], y1 / size[1])]


def is_unsure(span):
    return bool(span.doubt) or span.score is not None and span.score < (SURE_DIGITS if any(sign.isdigit() for sign in span.text) else SURE)


def block_lines(block, page, number, order, cell=None):
    spans, at, rows, lines = [], 0, [], []
    for span in block.spans:
        box = span.box or block.box
        if box and not (rows and rows[-1][0] < (box[1] + box[3]) / 2 < rows[-1][1]):
            rows.append((box[1], box[3]))
        spans.append((at, at + len(span.text), span, box, len(rows)))
        at += len(span.text)
    for found in re.finditer(r'\S+', ''.join(span.text for span in block.spans)):
        touched = [part for part in spans if part[0] < found.end() and part[1] > found.start() and part[3]]
        if not touched or not key_of(found[0]).strip():
            continue
        places = [(number, part_of(box, max(start, found.start()) - start, min(end, found.end()) - start, len(span.text.rstrip()), (page.width, page.height))) for start, end, span, box, _row in touched]
        word = Word(found[0], places, touched[0][4], order, cell, any(is_unsure(part[2]) for part in touched), True)
        if lines and lines[-1][-1].line == word.line:
            lines[-1].append(word)
        else:
            lines.append([word])
    return lines


def with_marker(block):
    if block.kind != 'list_item' or not block.marker or not block.spans or block.text.lstrip().startswith(block.marker):
        return block
    first, *others = block.spans
    return replace(block, spans=[replace(first, text=f'{block.marker} {first.text}'), *others])


def read_lines(page, number):
    lines, tables = [], 0
    for order, block in enumerate(page.blocks):
        if block.cells:
            for cell in sorted(block.cells, key=lambda cell: (cell.row, cell.column)):
                found = [line for inner in cell.blocks for line in block_lines(inner, page, number, order, (number, tables, cell.row, cell.column))]
                lines += [[word for line in found for word in line]] if found else []
            tables += 1
        else:
            lines += block_lines(with_marker(block), page, number, order)
    return lines


def boxes_of(words):
    found = []
    for word in words:
        for page, box in word.places:
            last = found[-1] if found else None
            if last and last['page'] == page and abs(last['box'][1] - box[1]) < 0.006 and -0.01 < box[0] - last['box'][2] < 0.03:
                last['box'] = [last['box'][0], min(last['box'][1], box[1]), box[2], max(last['box'][3], box[3])]
            else:
                found.append({'page': page, 'box': list(box)})
    return found


def written(line):
    return ' '.join(word.key for word in line)


def in_margin(line):
    boxes = [box for word in line for _page, box in word.places]
    return line[0].cell is None and (max(box[3] for box in boxes) < MARGIN or min(box[1] for box in boxes) > 1 - MARGIN)


def alone(line, lines):
    top, bottom = line[0].places[0][1][1], line[0].places[0][1][3]
    return not any(min(bottom, other[0].places[0][1][3]) - max(top, other[0].places[0][1][1]) > (bottom - top) / 2 for other in lines if other is not line)


def shape(text):
    return re.sub(r'\d+', '#', text)


def edge_texts(pages):
    texts, shapes = Counter(), Counter()
    for lines in pages:
        margins = {written(line) for line in lines if in_margin(line)}
        texts.update(margins)
        shapes.update({shape(text) for text in margins})
    often = max(2 if len(pages) == 2 else 3, len(pages) * REPEATED)
    return {text for text, count in texts.items() if count >= often}, {text for text, count in shapes.items() if count >= often}


def digits(text):
    return re.sub(r'\D', '', text)


def known_edge(text, known):
    if text in known:
        return text
    return next((other for other in known if digits(other) == digits(text) and SequenceMatcher(None, other, text, autojunk=False).ratio() >= SAME_EDGE), None)


def body_of(pages, others):
    own, shapes = edge_texts(pages)
    known, edges, kept = own | edge_texts(others)[0], {}, []
    for lines in pages:
        for line in lines:
            text = written(line)
            if in_margin(line):
                if PAGE_NUMBER.fullmatch(text) and alone(line, lines):
                    continue
                edge = known_edge(text, known)
                if edge:
                    edges.setdefault(edge, line)
                    continue
                if shape(text) in shapes and shape(text) != text:
                    continue
            kept.append(line)
    return kept, list(edges.values())


def joined(lines):
    found, broken = [], False
    for number, line in enumerate(lines):
        for position, word in enumerate(line):
            word.line = number
            before = found[-1] if found else None
            if broken and position == 0 and word.text[:1].islower() and before.cell == word.cell:
                found[-1] = Word(before.text.rstrip(HYPHENS) + word.text, [*before.places, *word.places], before.line, before.block, before.cell, before.unsure or word.unsure, before.scan)
            else:
                found.append(word)
        last = found[-1].text
        broken = len(last) > 2 and last[-1] in HYPHENS and last[-2].isalpha()
    return found


def table_heads(words):
    heads = defaultdict(list)
    for word in words:
        if word.cell and (word.cell[2] == 0 or word.cell[3] <= 1):
            heads[' '.join(map(str, word.cell))].append(word.text)
    return {name: ' '.join(texts) for name, texts in heads.items()}


def pages_of(view, read=(), check=lambda: None):
    known, pages = {page.number - 1: page for page in read}, []
    for page in view:
        check()
        pages.append(read_lines(known[page.number], page.number) if page.number in known else text_lines(page, page.number))
    return pages


def texts_of(first, second):
    made = []
    for pages, others in ((first, second), (second, first)):
        lines, edges = body_of(pages, others)
        words = joined(lines)
        made.append(Text(words, edges, table_heads(words)))
    return made
