import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy
import pymupdf
from docx import Document as WordDocument

from app.services.ocr import OCRService, strips, tables
from app.services.ocr.layout import Region
from app.services.ocr.tables import Place
from app.services.pages import Block, Document, DocumentStore, Page, Span
from app.services.pages.write_docx import write_docx

SIDE = 2500


def lined(width, height, step=60, thick=24, start=40):
    picture = numpy.full((height, width, 3), 255, numpy.uint8)
    for y in range(start, height - step, step):
        for x in range(60, width - 60, 20):
            cv2.line(picture, (x, y), (x + 8, y + thick), (0, 0, 0), 3)
    return picture


def rows_seen(picture):
    dark = (picture[:, :, 0] < 128).any(axis=1)
    edges = numpy.flatnonzero(numpy.diff(numpy.concatenate([[0], dark.astype(int), [0]])))
    return [(0, int(top), picture.shape[1], int(bottom)) for top, bottom in zip(edges[::2], edges[1::2])]


class StripTests(unittest.TestCase):
    def test_ordinary_pages_are_read_in_one_piece(self):
        for size in ((2480, 3508), (3508, 2480), (3000, 4000), (1080, 2340), (4000, 2250), (900, 1200)):
            self.assertFalse(strips.is_long(*size, SIDE), size)
        self.assertEqual(strips.strips_of(numpy.zeros((3508, 2480, 3), numpy.uint8), SIDE)[0], [])

    def test_every_line_of_a_long_page_is_read_once(self):
        picture = lined(900, 9000)
        parts, down = strips.strips_of(picture, SIDE)
        self.assertTrue(down)
        self.assertGreater(len(parts), 3)
        self.assertLessEqual(max(part.high - part.low for part in parts), SIDE)
        found = [[(str(box[1] + part.start), 0.9, box) for box in rows_seen(strips.piece_of(picture, part, down))] for part in parts]
        self.assertEqual([item[2] for item in strips.joined_items(found, parts, down)], rows_seen(picture))

    def test_a_line_on_the_cut_stays_whole_and_single(self):
        parts = [strips.Strip(0, 1060, 0, 1000), strips.Strip(940, 2000, 1000, 2000)]
        below = [('whole line', 0.9, (10, 50, 500, 72)), ('next', 0.9, (10, 100, 90, 130))]
        for top in (985, 987, 992):
            items = strips.joined_items([[('whole line', 0.9, (10, top, 500, top + 24))], below], parts, True)
            self.assertEqual([item[0] for item in items], ['whole line', 'next'])

    def test_a_line_seen_by_one_strip_only_is_kept(self):
        parts = [strips.Strip(0, 1060, 0, 1000), strips.Strip(940, 2000, 1000, 2000)]
        items = strips.joined_items([[('kept', 0.9, (10, 990, 500, 1014))], []], parts, True)
        self.assertEqual([item[0] for item in items], ['kept'])

    def test_a_wide_picture_is_cut_between_columns_or_not_at_all(self):
        parts, down = strips.strips_of(lined(700, 6000, start=100).transpose(1, 0, 2).copy(), SIDE)
        self.assertFalse(down)
        self.assertGreater(len(parts), 1)
        banner = numpy.full((700, 6000, 3), 255, numpy.uint8)
        for x in range(0, 6000, 6):
            cv2.line(banner, (x, 100), (x + 5, 500), (0, 0, 0), 2)
        self.assertEqual(strips.strips_of(banner, SIDE)[0], [])

    def test_a_table_on_the_cut_is_one_table(self):
        parts = [strips.Strip(0, 1100, 0, 1000), strips.Strip(900, 2000, 1000, 2000)]
        found = [
            [Region('text', 0.9, (50, 50, 900, 300)), Region('table', 0.9, (50, 600, 900, 1100))],
            [Region('table', 0.8, (52, 0, 899, 500)), Region('text', 0.9, (50, 600, 900, 700))],
        ]
        joined = strips.joined_regions(found, parts, True)
        self.assertEqual([(region.label, region.box) for region in joined], [('text', (50, 50, 900, 300)), ('table', (50, 600, 900, 1400)), ('text', (50, 1500, 900, 1600))])

    def test_two_columns_on_the_cut_keep_their_order(self):
        parts = [strips.Strip(0, 1100, 0, 1000), strips.Strip(900, 2000, 1000, 2000)]
        left, right = Region('text', 0.9, (50, 100, 450, 1100)), Region('text', 0.9, (500, 100, 900, 1100))
        rest = [Region('text', 0.9, (50, 0, 450, 700)), Region('text', 0.9, (500, 0, 900, 700))]
        self.assertEqual([region.box for region in strips.joined_regions([[left, right], rest], parts, True)], [(50, 100, 450, 1600), (500, 100, 900, 1600)])


class ReadingTests(unittest.TestCase):
    def read(self, picture):
        seen = []

        class Engine:
            max_side_len = SIDE

            def __call__(self, image):
                seen.append(image.size)
                boxes = [box for box in rows_seen(numpy.asarray(image)) if box[3] - box[1] > 10]
                corners = numpy.array([[[x0, y0], [x1, y0], [x1, y1], [x0, y1]] for x0, y0, x1, y1 in boxes], dtype=float)
                return SimpleNamespace(boxes=corners, txts=[f'line {box[1]}' for box in boxes], scores=[0.9] * len(boxes))

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(OCRService, '_get_rapid', lambda *_: Engine()):
            path = Path(folder, 'page.png')
            path.write_bytes(cv2.imencode('.png', picture)[1].tobytes())
            return OCRService()._rapid_raw(str(path)), seen

    def test_a_long_picture_is_never_made_smaller(self):
        picture = lined(1000, 8000)
        items, seen = self.read(picture)
        self.assertEqual([item[2][1] for item in items], [box[1] for box in rows_seen(picture)])
        self.assertLessEqual(max(max(size) for size in seen), SIDE)

    def test_an_ordinary_picture_is_read_as_before(self):
        self.assertEqual(self.read(lined(1240, 1754))[1], [(1240, 1754)])
        self.assertEqual(self.read(lined(2480, 3508))[1], [(2480, 3508)])

    def test_a_long_pdf_page_is_drawn_at_a_sensible_size(self):
        with pymupdf.open() as document:
            sizes = [(595, 842), (1068, 5712), (200, 1500)]
            zooms = [OCRService()._page_zoom(document.new_page(width=width, height=height)) for width, height in sizes]
        self.assertEqual(zooms[0], 300 / 72)
        self.assertAlmostEqual(zooms[1] * 1068, SIDE)
        self.assertEqual(zooms[2], 300 / 72)


class LongTableTests(unittest.TestCase):
    def parts(self, *columns):
        made = iter(columns)

        def places(piece):
            count, height = next(made), len(piece)
            return [Place(row, column, 1, 1, (column * 100, row * height / 4, column * 100 + 100, (row + 1) * height / 4)) for row in range(4) for column in range(count)]

        picture = lined(300, 1100)
        with mock.patch.object(tables, 'places_in', places):
            return tables.long_table(picture)

    def test_parts_of_a_long_table_become_one(self):
        found = self.parts(3, 3, 3, 3, 3)
        self.assertEqual(sorted({place.row for place in found}), list(range(max(place.row for place in found) + 1)))
        self.assertEqual({place.column for place in found}, {0, 1, 2})
        tops = [place.box[1] for place in found if place.column == 0]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual({place.box[0] for place in found if place.column == 1}, {100})

    def test_parts_with_other_columns_are_not_joined(self):
        self.assertEqual(self.parts(3, 2, 3, 3, 3), [])


class LongWordTests(unittest.TestCase):
    def test_a_very_long_page_fits_word(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Page(1, 595, 4000, blocks=[Block('a', box=(50, 50, 500, 70), spans=[Span('text')])])
            write_docx(Document([page]), DocumentStore(folder), str(Path(folder, 'made.docx')))
            section = WordDocument(str(Path(folder, 'made.docx'))).sections[0]
            self.assertEqual((round(section.page_width.pt), round(section.page_height.pt)), (595, 842))


if __name__ == '__main__':
    unittest.main()
