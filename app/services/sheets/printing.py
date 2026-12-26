import io
import os
import tempfile
from functools import lru_cache

from .model import has_header, is_empty
from .numbers import shown
from .writing import cover, is_number

A4 = (595, 842)
MARGIN = 36
FOOTER = 14
SIZES = (9, 8, 7, 6)
PAD = 3
LEADING = 1.3
WIDEST = 190
NARROWEST = 14
SAMPLE = 2000
EDGE, HEAD = (0.82, 0.83, 0.86), (0.945, 0.953, 0.97)
MAX_LINES = 40
PICTURE_POINT = 0.75


@lru_cache(maxsize=2)
def font(bold=False):
    import pymupdf
    return pymupdf.Font('hebo' if bold else 'helv')


class Measure:
    def __init__(self):
        self.known = {False: {}, True: {}}

    def __call__(self, text, bold=False):
        known = self.known[bool(bold)]
        try:
            return sum([known[letter] for letter in text])
        except KeyError:
            known.update({letter: font(bold).text_length(letter, 1) for letter in set(text) - set(known)})
            return sum([known[letter] for letter in text])


def wrapped(text, width, size, bold, measure):
    lines = []
    for part in text.split('\n'):
        line = ''
        for word in part.split(' '):
            longer = f'{line} {word}' if line else word
            if measure(longer, bold) * size <= width:
                line = longer
                continue
            if line:
                lines.append(line)
            while measure(word, bold) * size > width and len(word) > 1:
                cut = max(1, int(len(word) * width / (measure(word, bold) * size)))
                while cut > 1 and measure(word[:cut], bold) * size > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


class Grid:
    def __init__(self, sheet, language, measure):
        self.sheet, self.language, self.measure = sheet, language, measure
        self.headed = has_header(sheet.rows)
        self.spans, self.covered = cover(sheet)
        self.natural = self.widths()

    def text(self, cell):
        return shown(cell, self.language).replace('\t', '    ').replace('\r', '')

    def spills(self, row, column):
        cells = self.sheet.rows[row]
        return not self.headed and all(is_empty(cell) for cell in cells[column + 1:]) and isinstance(cells[column].value, str) and '\n' not in cells[column].value

    def widths(self):
        found = [0.0] * self.sheet.width
        for number, row in enumerate(self.sheet.rows[:SAMPLE]):
            for column, cell in enumerate(row):
                if is_empty(cell) or self.spans.get((number, column), (1, 1))[1] > 1 or self.spills(number, column):
                    continue
                bold = cell.bold or self.headed and not number
                found[column] = max(found[column], max(self.measure(line, bold) for line in self.text(cell).split('\n')))
        return found

    def fit(self, size):
        return [min(WIDEST, max(NARROWEST, width * size + 2 * PAD + 1)) for width in self.natural]


def layout(grid):
    total = sum(grid.fit(SIZES[0]))
    sheet = A4 if total <= A4[0] - 2 * MARGIN else A4[::-1]
    room = sheet[0] - 2 * MARGIN
    for size in SIZES[:-1]:
        widths = grid.fit(size)
        if sum(widths) <= room:
            return sheet, size, widths, [list(range(len(widths)))]
    size, widths = SIZES[1], grid.fit(SIZES[1])
    bands, first = [], widths[0] if widths and widths[0] <= room / 3 else 0
    band, used = [], 0
    for column, width in enumerate(widths):
        if band and used + width > room:
            bands.append(band)
            band, used = ([0], first) if first else ([], 0)
        band.append(column)
        used += width
    return sheet, size, widths, [*bands, band]


class Printer:
    def __init__(self, doc, stopped):
        import pymupdf
        self.pymupdf, self.doc, self.stopped = pymupdf, doc, stopped
        self.page = None

    def start(self, sheet):
        self.finish()
        self.sheet = sheet
        self.page = self.doc.new_page(width=sheet[0], height=sheet[1])
        self.writers = {}
        self.lines, self.fills, self.uprights = [], [], {}
        self.top = MARGIN

    @property
    def bottom(self):
        return self.sheet[1] - MARGIN - FOOTER

    def write(self, x, y, text, size, bold=False, color=(0, 0, 0)):
        if not text.strip():
            return
        writer = self.writers.setdefault(color, self.pymupdf.TextWriter(self.page.rect))
        writer.append((x, y), text, font=font(bold), fontsize=size)

    def finish(self):
        if not self.page:
            return
        self.lines += [((x, top), (x, bottom)) for x, places in self.uprights.items() for top, bottom in places]
        if self.lines or self.fills:
            shape = self.page.new_shape()
            for box in self.fills:
                shape.draw_rect(box)
            if self.fills:
                shape.finish(color=None, fill=HEAD)
            for one, two in self.lines:
                shape.draw_line(one, two)
            if self.lines:
                shape.finish(color=EDGE, width=0.5)
            shape.commit()
        for color, writer in self.writers.items():
            writer.write_text(self.page, color=color)
        self.page = None

    def heading(self, text):
        size = 13
        for line in wrapped(text, self.sheet[0] - 2 * MARGIN, size, True, Measure()):
            self.write(MARGIN, self.top + size, line, size, True)
            self.top += size * LEADING
        self.top += 6

    def table(self, grid, sheet, size, widths, band, name):
        self.start(sheet)
        if name:
            self.heading(name)
        lefts, place = {}, MARGIN
        for position, column in enumerate(band):
            lefts[column] = place
            place += widths[column]
        right_edge = place
        step = size * LEADING
        head = self.row(grid, 0, band, widths, size, lefts, right_edge) if grid.headed else None
        for number in range(len(grid.sheet.rows)):
            if number % 200 == 0 and self.stopped():
                return False
            cells, height = self.row(grid, number, band, widths, size, lefts, right_edge)
            tallest = self.bottom - MARGIN - (head[1] if head else 0)
            if self.top + min(height, tallest) > self.bottom:
                self.start(sheet)
                if head and number:
                    self.draw(head, step, size, lefts, right_edge, band, widths, grid, 0)
            self.draw((cells, min(height, tallest)), step, size, lefts, right_edge, band, widths, grid, number)
        return True

    def row(self, grid, number, band, widths, size, lefts, right_edge):
        row, cells, most = grid.sheet.rows[number], [], 1
        for position, column in enumerate(band):
            cell = row[column] if column < len(row) else None
            if is_empty(cell) or (number, column) in grid.covered:
                continue
            wide = grid.spans.get((number, column), (1, 1))[1]
            room = sum(widths[other] for other in band[position:] if other < column + wide)
            if wide == 1 and grid.spills(number, column):
                room = right_edge - lefts[column]
            bold = cell.bold or grid.headed and not number
            lines = wrapped(grid.text(cell), room - 2 * PAD, size, bold, grid.measure)[:MAX_LINES]
            most = max(most, len(lines))
            cells.append((column, room, lines, bold, is_number(cell)))
        return cells, most * size * LEADING + 2 * PAD - 1

    def draw(self, made, step, size, lefts, right_edge, band, widths, grid, number):
        cells, height = made
        top, bottom = self.top, self.top + height
        if grid.headed and not number:
            self.fills.append(self.pymupdf.Rect(MARGIN, top, right_edge, bottom))
        gone = set()
        for column, room, lines, bold, right in cells:
            y = top + PAD + size * 0.88
            for line in lines:
                if y > bottom:
                    break
                x = lefts[column] + (room - PAD - grid.measure(line, bold) * size if right else PAD)
                self.write(x, y, line, size, bold)
                y += step
            gone.update(other for other in band if other > column and lefts[other] < lefts[column] + room - 0.1)
        if not self.lines or abs(self.lines[-1][0][1] - top) > 0.01:
            self.lines.append(((MARGIN, top), (right_edge, top)))
        self.lines.append(((MARGIN, bottom), (right_edge, bottom)))
        for x in (*(lefts[column] for column in band if column not in gone), right_edge):
            places = self.uprights.setdefault(x, [])
            if places and abs(places[-1][1] - top) < 0.01:
                places[-1][1] = bottom
            else:
                places.append([top, bottom])
        self.top = bottom

    def picture(self, data):
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
        except Exception:
            return False
        room = self.sheet[0] - 2 * MARGIN
        scale = min(PICTURE_POINT, room / width, (self.sheet[1] - 2 * MARGIN - FOOTER) / height)
        if self.top + 10 + height * scale > self.bottom:
            self.start(self.sheet)
        top = self.top + 10
        self.page.insert_image(self.pymupdf.Rect(MARGIN, top, MARGIN + width * scale, top + height * scale), stream=data)
        self.top = top + height * scale
        return True


def write_pdf(book, target, title, language='en', stopped=lambda: False):
    import pymupdf
    measure, lost = Measure(), 0
    with pymupdf.open() as doc:
        printer = Printer(doc, stopped)
        starts = []
        for sheet in book.sheets:
            starts.append((sheet.name, doc.page_count + 1))
            name = sheet.name if len(book.sheets) > 1 else ''
            grid = Grid(sheet, language, measure)
            if sheet.rows:
                page, size, widths, bands = layout(grid)
                for number, band in enumerate(bands):
                    if not printer.table(grid, page, size, widths, band, name if not number else ''):
                        return None
            else:
                printer.start(A4)
            for data in sheet.pictures:
                lost += not printer.picture(data)
        printer.finish()
        for number, page in enumerate(doc, 1):
            text = f'{title}   {number} / {doc.page_count}' if len(title) < 90 else f'{number} / {doc.page_count}'
            writer = pymupdf.TextWriter(page.rect)
            writer.append((page.rect.width - MARGIN - font().text_length(text, 7), page.rect.height - MARGIN + 4), text, font=font(), fontsize=7)
            writer.write_text(page, color=(0.45, 0.45, 0.5))
        if len(book.sheets) > 1:
            doc.set_toc([[1, name, page] for name, page in starts])
        doc.set_metadata({'title': title})
        doc.subset_fonts()
        handle, draft = tempfile.mkstemp(suffix='.pdf', dir=os.path.dirname(os.path.abspath(target)))
        os.close(handle)
        try:
            doc.save(draft, garbage=3, deflate=True)
            os.replace(draft, target)
        finally:
            if os.path.exists(draft):
                os.remove(draft)
    book.note('note_images_unreadable', lost)
    return target
