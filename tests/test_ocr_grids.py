import unittest

import cv2
import numpy

from app.services.ocr import build, grids
from app.services.ocr.tables import Place


def item(text, x0, y, x1, height=30):
    return text, 0.99, (x0, y - height / 2, x1, y + height / 2)


def places(columns, rows):
    return [Place(row, column, 1, 1, (left, top, right, bottom)) for row, (top, bottom) in enumerate(zip(rows, rows[1:])) for column, (left, right) in enumerate(zip(columns, columns[1:]))]


def paper(width, height, across=(), down=()):
    picture = numpy.full((height, width, 3), 250, numpy.uint8)
    for y in across:
        cv2.line(picture, (0, y), (width, y), (90, 90, 90), 2)
    for x in down:
        cv2.line(picture, (x, 0), (x, height), (90, 90, 90), 2)
    return picture


def rows_of(cells, items):
    block = build.table_block(cells, items, tuple, 0.9)
    return [[cell.text for cell in row] for row in block.rows()]


OPEN = [
    item('Nazwa', 10, 20, 90), item('Odległość', 160, 18, 260), item('Opis', 310, 16, 400),
    item('Alfa', 10, 67, 80), item('jasny; lekki', 310, 56, 480),
    item('Beta', 10, 108, 80), item('0,643', 160, 105, 220), item('złoty; twardy', 310, 95, 480),
    item('Gamma', 10, 148, 80), item('0,647', 160, 146, 220), item('złoty; pewny,', 310, 132, 480), item('słodki', 310, 166, 400),
]


class OpenRowsTests(unittest.TestCase):
    columns, rows = (0, 150, 300, 500), (0, 38, 185)

    def test_every_new_value_begins_a_row(self):
        cells = grids.finer(paper(500, 185), places(self.columns, self.rows), OPEN)
        self.assertEqual(rows_of(cells, OPEN), [
            ['Nazwa', 'Odległość', 'Opis'], ['Alfa', '', 'jasny; lekki'], ['Beta', '0,643', 'złoty; twardy'], ['Gamma', '0,647', 'złoty; pewny, słodki'],
        ])

    def test_a_name_in_two_lines_stays_in_one_row(self):
        items = [*OPEN[:3], item('Zapalenie', 10, 67, 120), item('płuc', 10, 108, 80), item('0,1', 160, 67, 220), item('Grypa', 10, 148, 80), item('0,2', 160, 148, 220)]
        self.assertEqual([row[0] for row in rows_of(grids.finer(paper(500, 185), places(self.columns, self.rows), items), items)], ['Nazwa', 'Zapalenie płuc', 'Grypa'])

    def test_a_table_with_lines_keeps_its_rows(self):
        cells = places(self.columns, self.rows)
        self.assertEqual(grids.finer(paper(500, 185, down=(150, 300)), cells, OPEN), cells)

    def test_cells_with_words_only_are_left_alone(self):
        items = [*OPEN[:3], item('Alfa', 10, 67, 80), item('Beta', 10, 108, 80), item('jasny', 160, 67, 250), item('lekki', 160, 108, 250)]
        cells = places(self.columns, self.rows)
        self.assertEqual(grids.finer(paper(500, 185), cells, items), cells)


class GluedTests(unittest.TestCase):
    def test_a_number_and_a_word_are_parted_on_the_line_between_them(self):
        cells, picture = places((0, 100, 300, 420), (0, 40, 80)), paper(420, 80, (40,), (100, 300))
        for text, parts in (('7Glukoza', ['7', 'Glukoza']), ('10 Tak', ['10', 'Tak']), ('0,53S1={3}', ['0,53', 'S1={3}'])):
            wide = 100 - 90 * len(parts[0]) / len(parts[1])
            found = grids.parted_items(picture, cells, [item(text, wide, 20, 190)])
            self.assertEqual([words for words, _, _ in found], parts)

    def test_without_a_line_the_text_stays_whole(self):
        glued = item('7Glukoza', 80, 20, 210)
        self.assertEqual(grids.parted_items(paper(420, 80), places((0, 100, 300, 420), (0, 40, 80)), [glued]), [glued])

    def test_a_long_word_across_a_line_is_not_cut(self):
        long = item('Wykształcenie', 20, 20, 190)
        self.assertEqual(grids.parted_items(paper(420, 80, down=(100,)), places((0, 100, 300, 420), (0, 40, 80)), [long]), [long])

    def test_two_columns_of_numbers_in_one_cell_become_two_columns(self):
        items = [item('gini', 10, 20, 60), item('0,296875', 130, 20, 240), item('0', 370, 20, 390), item('gini', 10, 60, 60), item('0,64', 180, 60, 240), item('0,5', 350, 60, 390)]
        cells = grids.finer(paper(400, 80, (40,), (100, 260)), places((0, 100, 400), (0, 40, 80)), items)
        self.assertEqual(rows_of(cells, items), [['gini', '0,296875', '0'], ['gini', '0,64', '0,5']])

    def test_a_number_beside_a_word_does_not_make_a_column(self):
        items = [item('a', 10, 20, 60), item('zł', 130, 20, 150), item('120', 340, 20, 390), item('b', 10, 60, 60), item('zł', 130, 60, 150), item('99', 350, 60, 390)]
        cells = places((0, 100, 400), (0, 40, 80))
        self.assertEqual(grids.finer(paper(400, 80, (40,), (100,)), cells, items), cells)


if __name__ == '__main__':
    unittest.main()
