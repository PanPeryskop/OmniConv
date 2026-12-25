import unittest

import cv2
import numpy
import pymupdf

from app.services.ocr import doubts, run
from app.services.pages import Block, Cell, Page, Span

ZOOM = 200 / 72
FONTS = ('arial', 'times', 'georgia', 'calibri', 'verdana', 'cour')
ROWS = (('Most', '4,1', '3,8'), ('Tama', '7,6', '5,9'), ('Las', '6,4', '9,7'), ('Port', '5,2', '0,61'))


def scanned(sign, font='arial', blur=1.6, words='Średnia zawartość azotanów', rows=ROWS, extra=()):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_font(fontname=font, fontfile=f'C:/Windows/Fonts/{font}.ttf')
        cells, blocks = [], []

        def put(x, y, text):
            page.insert_text((x, y), text, fontname=font, fontsize=10)
            width = pymupdf.Font(fontfile=f'C:/Windows/Fonts/{font}.ttf').text_length(text, 10)
            return Block('', spans=[Span(text.replace(',', '.'), box=(x - 1, y - 9, x + width + 1, y + 3), score=0.99)])
        for number, text in enumerate((words, *extra)):
            blocks.append(put(60, 80 + number * 20, text))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                text = value.replace(',', sign) if column else value
                cells.append(Cell(row, column, blocks=[put(60 + column * 100, 300 + row * 20, text)]))
        blocks.append(Block('t', 'table', box=(50, 280, 400, 400), cells=cells))
        for number, block in enumerate(blocks):
            block.id = block.id or f'b{number}'
        found = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), alpha=False)
    picture = numpy.frombuffer(found.samples, numpy.uint8).reshape(found.height, found.width, 3)
    return Page(1, 595, 842, blocks=blocks), cv2.GaussianBlur(picture, (0, 0), blur) if blur else picture.copy()


def read(*given, **more):
    page, picture = scanned(*given, **more)
    doubts.mended(page, picture, lambda box: tuple(value * ZOOM for value in box))
    return page, [cell.text for cell in page.blocks[-1].cells if cell.column]


VALUES = [value for row in ROWS for value in row[1:]]
WITH_POINTS = [value.replace(',', '.') for value in VALUES]


class DecimalTests(unittest.TestCase):
    def test_commas_read_as_points_are_seen_in_the_picture(self):
        for font in FONTS:
            for blur in (0.8, 1.6):
                with self.subTest(font=font, blur=blur):
                    self.assertEqual(read(',', font, blur)[1], VALUES)

    def test_points_stay_points_also_beside_accented_letters(self):
        for font in FONTS:
            for blur in (0.8, 1.6):
                with self.subTest(font=font, blur=blur):
                    page, values = read('.', font, blur)
                    self.assertEqual((values, doubts.find_doubts(page)), (WITH_POINTS, []))

    def test_the_text_layer_of_a_pdf_gets_its_commas_back(self):
        for sign, wanted in ((',', VALUES), ('.', WITH_POINTS)):
            for turn in (0, 90):
                with self.subTest(sign=sign, turn=turn), pymupdf.open() as document:
                    page, picture = scanned(sign, blur=1.2)
                    picture = cv2.resize(picture, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
                    lines = [*page.blocks[:-1], *(cell.blocks[0] for cell in page.blocks[-1].cells)]
                    sheet = document.new_page(width=842, height=595) if turn else document.new_page()
                    if turn:
                        sheet.set_rotation(turn)
                        picture = cv2.rotate(picture, cv2.ROTATE_90_COUNTERCLOCKWISE)
                    sheet.insert_image(sheet.mediabox, stream=cv2.imencode('.png', picture)[1].tobytes())
                    run.mend_lines(Page(1, 595, 842, blocks=lines), sheet)
                    self.assertEqual([block.text for block in lines if block.text[0].isdigit()], wanted)

    def test_an_english_page_is_left_alone(self):
        self.assertEqual(read(',', words='Average nitrate level')[1], WITH_POINTS)

    def test_an_unclear_page_gives_one_place_to_check(self):
        page, picture = scanned(',')
        doubts.mended(page, numpy.full_like(picture, 255), lambda box: tuple(value * ZOOM for value in box))
        found = doubts.find_doubts(page)
        self.assertEqual([(doubt.reason, [choice.text for choice in doubt.choices]) for doubt in found], [('digits', ['4.1', '4,1'])])

    def test_numbers_of_sections_and_dates_keep_their_points(self):
        rows = tuple((*row, f'3.{number}') for number, row in enumerate(ROWS, 1))
        page, values = read(',', rows=rows, extra=('Zobacz punkt 3.2 oraz 12.05', 'Błąd pomiaru 0,2 mg na litr'))
        self.assertEqual(values[2::3], ['3.1', '3.2', '3.3', '3.4'])
        self.assertEqual([block.text for block in page.blocks[1:3]], ['Zobacz punkt 3.2 oraz 12.05', 'Błąd pomiaru 0,2 mg na litr'])


if __name__ == '__main__':
    unittest.main()
