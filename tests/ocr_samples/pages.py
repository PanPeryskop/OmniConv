import html
import re
from dataclasses import dataclass, field

import cv2
import numpy
import pymupdf

from . import texts

WIDTH, HEIGHT = 595, 842
CSS = (
    '* { font-family: sans-serif; } .serif * { font-family: serif; } p { margin: 0; line-height: 1.3; } '
    'ul, ol { margin: 0; padding-left: 18pt; } li { line-height: 1.35; }'
)


@dataclass
class Truth:
    kind: str
    text: str = ''
    level: int = 0
    cells: list = field(default_factory=list)


@dataclass
class Sample:
    name: str
    language: str
    document: pymupdf.Document
    blocks: list


def plain(text):
    return text.replace('**', '')


def marked(text):
    return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', html.escape(text))


class Sheet:
    def __init__(self, serif=False):
        self.document = pymupdf.open()
        self.page = self.document.new_page(width=WIDTH, height=HEIGHT)
        self.serif = serif
        self.blocks = []

    def place(self, area, body, style=''):
        left, top, right = area
        spare, _ = self.page.insert_htmlbox(
            pymupdf.Rect(left, top, right, top + 1000), f'<div class="{"serif" if self.serif else "sans"}" style="{style}">{body}</div>',
            css=CSS, scale_low=1,
        )
        return top + 1000 - spare

    def line(self, kind, area, text, size=10, level=0, style=''):
        self.blocks.append(Truth(kind, plain(text), level))
        return self.place(area, f'<p style="font-size:{size}pt;{style}">{marked(text)}</p>')

    def heading(self, area, text, level, size, style=''):
        return self.line('heading', area, text, size, level, f'font-weight:bold;{style}')

    def paragraph(self, area, text, size=10, style=''):
        return self.line('paragraph', area, text, size, 0, style)

    def lines(self, area, values, size=10, style=''):
        self.blocks.append(Truth('paragraph', ' '.join(plain(value) for value in values)))
        return self.place(area, f'<p style="font-size:{size}pt;{style}">{"<br>".join(marked(value) for value in values)}</p>')

    def items(self, area, values, size=10, tag='ul'):
        self.blocks += [Truth('list_item', plain(value)) for value in values]
        return self.place(area, f'<{tag}>{"".join(f"<li style=\'font-size:{size}pt\'>{marked(value)}</li>" for value in values)}</{tag}>')

    def picture(self, area, seed):
        self.blocks.append(Truth('picture'))
        self.page.insert_image(pymupdf.Rect(area), stream=landscape(seed))

    def table(self, area, widths, rows, ruled, size=9, height=22):
        left, top = area
        edges = [left]
        for width in widths:
            edges.append(edges[-1] + width)
        cells = []
        for number, row in enumerate(rows):
            y = top + number * height
            for column, text, row_span, column_span in row:
                box = pymupdf.Rect(edges[column], y, edges[column + column_span], y + height * row_span)
                head = number == 0 or (not ruled and number == 1)
                if ruled:
                    self.page.draw_rect(box, color=(0.2, 0.2, 0.2), fill=(0.88, 0.91, 0.95) if head else None, width=0.7)
                centre = y + (height * row_span - size * 1.3) / 2
                align = 'left' if column < 2 and ruled or column == 0 else 'center' if head else 'right'
                self.place((box.x0 + 4, centre, box.x1 - 4), f'<p style="font-size:{size}pt;text-align:{align};{"font-weight:bold" if head else ""}">{marked(text)}</p>')
                cells.append((number, column, row_span, column_span, text))
        bottom = top + len(rows) * height
        if not ruled:
            for y in (top, top + 2 * height, bottom):
                self.page.draw_line((left, y), (edges[-1], y), width=0.9)
        self.blocks.append(Truth('table', cells=cells))
        return bottom


def landscape(seed):
    rows = numpy.linspace(0, 1, 300)[:, None]
    picture = numpy.zeros((300, 520, 3), numpy.uint8)
    picture[:] = (numpy.array([215, 170, 90]) * (1 - rows / 2) + numpy.array([60, 90, 150]) * rows / 2).astype(numpy.uint8)[:, None]
    cv2.circle(picture, (90 + seed * 70 % 340, 70), 32, (110, 225, 250), -1)
    cv2.fillPoly(picture, [numpy.array([[0, 300], [150 + seed * 10, 110], [330, 300]])], (75, 115, 65))
    cv2.fillPoly(picture, [numpy.array([[180, 300], [350, 150], [520, 300]])], (50, 90, 45))
    return cv2.imencode('.jpg', cv2.GaussianBlur(picture, (5, 5), 0), [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


def contract(words, seed):
    sheet = Sheet(serif=True)
    left, right = 62, 533
    y = sheet.line('heading', (left, 60, right), words['title'], 17, 1, 'font-weight:bold;text-align:center') + 12
    y = sheet.paragraph((left, y, right), words['opening'], 11) + 6
    y = sheet.items((left, y, right), words['sides'], 11, 'ol') + 14
    y = sheet.heading((left, y, right), words['first'], 2, 13) + 6
    y = sheet.paragraph((left, y, right), words['scope'], 11) + 6
    y = sheet.items((left, y, right), words['things'], 11) + 14
    y = sheet.heading((left, y, right), words['second'], 2, 13) + 6
    y = sheet.paragraph((left, y, right), words['rent'], 11) + 14
    y = sheet.heading((left, y, right), words['third'], 2, 13) + 6
    sheet.paragraph((left, y, right), words['end'], 11)
    sheet.line('footer', (left, 800, right), words['foot'], 9, 0, 'text-align:center')
    return sheet


def invoice(words, seed):
    sheet = Sheet()
    sheet.heading((45, 42, 370), words['title'], 1, 16)
    sheet.lines((390, 42, 555), words['dates'], 9.5)
    y = sheet.heading((45, 112, 280), words['seller'], 2, 12) + 4
    sheet.lines((45, y, 280), words['seller_lines'], 9.5)
    y = sheet.heading((315, 112, 550), words['buyer'], 2, 12) + 4
    sheet.lines((315, y, 550), words['buyer_lines'], 9.5)
    rows = [[(column, text, 1, 1) for column, text in enumerate(row)] for row in words['table']]
    y = sheet.table((45, 215), (30, 165, 55, 85, 45, 125), rows, True, height=25) + 14
    y = sheet.lines((300, y, 550), words['sums'], 10, 'text-align:right') + 24
    y = sheet.heading((45, y, 550), words['payment'], 2, 12) + 4
    y = sheet.lines((45, y, 550), words['terms'], 9.5) + 16
    sheet.paragraph((45, y, 550), words['thanks'], 9.5)
    return sheet


def letter(words, seed):
    sheet = Sheet(serif=True)
    sheet.line('header', (50, 28, 545), words['running'], 8.5)
    sheet.line('heading', (50, 58, 545), words['title'], 22, 1, 'font-weight:bold;text-align:center')
    y = sheet.heading((50, 112, 287), words['one'], 2, 14) + 5
    for text in words['left']:
        y = sheet.paragraph((50, y, 287), text, 10.5, 'text-align:justify') + 7
    sheet.picture((50, y + 4, 287, y + 141), seed)
    sheet.line('caption', (50, y + 146, 287), words['caption'], 9, 0, 'text-align:center')
    y = sheet.heading((308, 112, 545), words['two'], 2, 14) + 5
    for text in words['right']:
        y = sheet.paragraph((308, y, 545), text, 10.5, 'text-align:justify') + 7
    y = sheet.heading((308, y + 6, 545), words['three'], 2, 14) + 5
    for text in words['after']:
        y = sheet.paragraph((308, y, 545), text, 10.5, 'text-align:justify') + 7
    sheet.line('footer', (50, 805, 545), words['number'], 9, 0, 'text-align:center')
    return sheet


def report(words, seed):
    sheet = Sheet()
    left, right = 60, 535
    sheet.line('header', (left, 30, right), words['running'], 8.5)
    y = sheet.heading((left, 62, right), words['one'], 1, 18) + 8
    y = sheet.paragraph((left, y, right), words['intro'], 10.5) + 12
    y = sheet.heading((left, y, right), words['two'], 2, 13.5) + 6
    y = sheet.paragraph((left, y, right), words['text'], 10.5) + 12
    y = sheet.line('caption', (left, y, right), words['caption'], 9.5, 0, 'font-weight:bold') + 6
    point, first, second = words['groups']
    rows = [
        [(0, point, 2, 1), (1, first, 1, 2), (3, second, 1, 2)],
        [(column, year, 1, 1) for column, year in enumerate(words['years'], 1)],
        *([(column, text, 1, 1) for column, text in enumerate(row)] for row in words['rows']),
    ]
    y = sheet.table((left, y), (135, 80, 80, 80, 80), rows, False, 10) + 16
    y = sheet.heading((left, y, right), words['three'], 2, 13.5) + 6
    y = sheet.paragraph((left, y, right), words['end'], 10.5) + 8
    sheet.items((left, y, right), words['steps'], 10.5, 'ol')
    sheet.page.draw_line((left, 764), (left + 120, 764), width=0.6)
    sheet.line('footnote', (left, 768, right), words['note'], 8.5)
    sheet.line('footer', (left, 805, right), words['number'], 9, 0, 'text-align:right')
    return sheet


def form(words, seed):
    sheet = Sheet()
    y = sheet.heading((45, 42, 550), words['title'], 1, 17) + 6
    y = sheet.paragraph((45, y, 550), words['hint'], 9.5) + 14
    for row in words['fields']:
        spots = [(45, 550)] if len(row) == 1 else [(45, 290), (310, 550)]
        for (left, right), label in zip(spots, row):
            sheet.paragraph((left, y + 5, left + 105), label, 9.5)
            sheet.page.draw_rect(pymupdf.Rect(left + 108, y, right, y + 23), color=(0.1, 0.1, 0.1), width=0.8)
        y += 34
    y = sheet.heading((45, y + 10, 550), words['kind'], 2, 12) + 8
    for number, label in enumerate(words['kinds']):
        x = 45 + number * 130
        sheet.page.draw_rect(pymupdf.Rect(x, y, x + 12, y + 12), width=0.9)
        sheet.paragraph((x + 18, y - 1, x + 125), label, 9.5)
    y = sheet.heading((45, y + 32, 550), words['consent'], 2, 12) + 8
    for label in words['consents']:
        sheet.page.draw_rect(pymupdf.Rect(45, y, 57, y + 12), width=0.9)
        sheet.paragraph((63, y - 1, 550), label, 9.5)
        y += 24
    y += 90
    for (left, right), label in zip(((45, 235), (360, 550)), words['signs']):
        sheet.page.draw_line((left, y), (right, y), width=0.8)
        sheet.paragraph((left, y + 4, right), label, 9)
    return sheet


def leaflet(words, seed):
    sheet = Sheet()
    sheet.picture((0, 0, 595, 250), seed)
    y = sheet.line('heading', (40, 272, 560), words['title'], 26, 1, 'font-weight:bold;color:#1f6b3a') + 8
    y = sheet.heading((40, y, 560), words['when'], 2, 15) + 8
    y = sheet.paragraph((40, y, 560), words['text'], 12) + 18
    sheet.page.draw_rect(pymupdf.Rect(40, y, 285, y + 150), fill=(0.92, 0.97, 0.92), color=None)
    sheet.page.draw_rect(pymupdf.Rect(305, y, 550, y + 150), fill=(0.98, 0.94, 0.85), color=None)
    below = sheet.heading((52, y + 12, 275), words['left'], 2, 13, 'color:#1f6b3a') + 8
    sheet.items((52, below, 275), words['things'], 11)
    below = sheet.heading((317, y + 12, 540), words['right'], 2, 13, 'color:#a35a00') + 8
    for text in words['price']:
        below = sheet.paragraph((317, below, 540), text, 11) + 6
    sheet.line('paragraph', (40, y + 180, 555), words['contact'], 10.5, 0, 'text-align:center')
    return sheet


MAKERS = {
    'contract': (contract, texts.CONTRACT), 'invoice': (invoice, texts.INVOICE), 'letter': (letter, texts.LETTER),
    'report': (report, texts.REPORT), 'form': (form, texts.FORM), 'leaflet': (leaflet, texts.LEAFLET),
}


def names():
    return [f'{kind}-{language}' for kind in MAKERS for language in texts.LANGUAGES]


def sample(name):
    kind, language = name.split('-')
    make, words = MAKERS[kind]
    sheet = make(words[language], names().index(name))
    return Sample(name, language, sheet.document, sheet.blocks)
