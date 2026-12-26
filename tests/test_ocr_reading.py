import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy
import pymupdf
from PIL import Image

from app.services.ocr import OCRService, prepare
from app.services.ocr.order import paragraphs, reading_order
from tests.ocr_samples import pages, pictures

RAPID = {'rapid': {'available': True, 'reason': None}, 'qwen': {'available': False, 'reason': 'llm_offline'}, 'correction': {'available': False, 'reason': 'llm_offline'}}


def line(text, x, y, width, height=12):
    return text, 0.99, (x, y, x + width, y + height)


def texts(items):
    return [item[0] for item in items]


class OrderTests(unittest.TestCase):
    def columns(self):
        left = [line(f'left column sentence {number}', 50, 100 + number * 15, 230) for number in range(8)]
        right = [line(f'right column sentence {number}', 310, 103 + number * 15, 230) for number in range(8)]
        return left, right

    def test_two_columns_are_read_one_after_the_other(self):
        left, right = self.columns()
        title, foot = line('A title across the page', 50, 50, 490, 24), line('Page number 4 of this letter', 200, 300, 190)
        mixed = [foot, *[item for pair in zip(right, left) for item in pair], title]
        self.assertEqual(texts(reading_order(mixed)), texts([title, *left, *right, foot]))
        self.assertEqual(paragraphs(mixed).split('\n\n')[1], '\n'.join(texts(left)))

    def test_three_columns(self):
        columns = [[line(f'column {number} has line {row}', 40 + number * 180, 100 + row * 15, 160) for row in range(6)] for number in range(3)]
        mixed = [item for row in zip(*columns) for item in row]
        self.assertEqual(texts(reading_order(mixed)), texts([item for column in columns for item in column]))

    def test_a_table_is_read_row_by_row(self):
        cells = [line(text, x, 100 + row * 25, width) for row in range(6) for text, x, width in ((f'{row}', 50, 8), (f'A longer name of a thing {row}', 80, 150), (f'{row} pcs', 300, 30), ('1 916,34', 400, 60))]
        self.assertEqual(texts(reading_order(list(reversed(cells)))), texts(cells))

    def test_a_dense_table_with_short_values_is_read_row_by_row(self):
        cells = [line(text, x, 100 + row * 15, width) for row in range(9) for text, x, width in ((f'Name of the city {row}', 50, 150), (f'{row},21 mg', 300, 60))]
        self.assertEqual(texts(reading_order(list(reversed(cells)))), texts(cells))

    def test_labels_of_a_form_are_read_row_by_row(self):
        labels = [line(text, x, 100 + row * 34, 90) for row in range(4) for text, x in ((f'Date of the visit {row}', 50), (f'Telephone number {row}', 310))]
        self.assertEqual(texts(reading_order(list(reversed(labels)))), texts(labels))

    def test_slightly_leaning_rows_stay_together(self):
        self.assertEqual(texts(reading_order([line('two', 300, 104, 40), line('one', 50, 106, 40), line('three', 50, 122, 40)])), ['one', 'two', 'three'])

    def test_no_line_is_lost(self):
        dice = numpy.random.default_rng(1)
        for _ in range(200):
            items = [line(f'text number {index}', *dice.uniform(0, 500, 2), dice.uniform(5, 300), dice.uniform(8, 20)) for index in range(dice.integers(0, 30))]
            self.assertCountEqual(reading_order(items), items)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = str(Path(self.folder.name, 'page.jpg'))

    def test_a_photo_of_a_page_becomes_a_straight_a4_page(self):
        page = pages.sample('contract-en').document[0]
        pictures.write(page, 'photo', self.path, 1)
        made = prepare.prepared(self.path, self.folder.name, lambda picture: [(900, 900, 1500, 940)])
        self.assertTrue(made.straightened)
        size, box = made.sheet()
        self.assertEqual(size, (595.0, 842.0))
        self.assertLess(abs(box[2] - box[0] - 595), 12)
        dice = numpy.random.default_rng(1)
        corners = numpy.float32([[200, 210], [2170, 260], [2200, 2960], [170, 2900]]) + dice.uniform(-70, 70, (4, 2))
        points = numpy.array(made.page_to_source()).reshape(3, 3) @ numpy.array([[0, 595, 595, 0], [0, 0, 842, 842], [1, 1, 1, 1]])
        self.assertLess(numpy.abs((points[:2] / points[2]).T - corners).max(), 45)

    def test_text_outside_the_found_page_stops_the_cut(self):
        pictures.write(pages.sample('contract-en').document[0], 'photo', self.path, 1)
        made = prepare.prepared(self.path, self.folder.name, lambda picture: [(900, 900, 1500, 940), (10, 20, 600, 60)])
        self.assertFalse(made.straightened)

    def test_a_screenshot_is_left_alone(self):
        screen = numpy.full((800, 1280, 3), (90, 60, 40), numpy.uint8)
        cv2.rectangle(screen, (200, 100), (1000, 700), (255, 255, 255), -1)
        cv2.putText(screen, 'Window', (260, 200), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
        cv2.imwrite(self.path, screen)
        made = prepare.prepared(self.path, self.folder.name, self.fail)
        self.assertEqual((made.path, made.straightened), (self.path, False))

    def test_a_leaning_scan_is_levelled(self):
        pictures.write(pages.sample('contract-en').document[0], 'weak', self.path, 4)
        self.assertNotEqual(prepare.prepared(self.path, self.folder.name, lambda picture: []).path, self.path)
        self.assertEqual(prepare.prepared(self.path, self.folder.name, lambda picture: [], level=False).path, self.path)

    def test_a_photo_saved_sideways_is_turned(self):
        turned = Image.new('RGB', (900, 600), 'white')
        exif = Image.Exif()
        exif[0x0112] = 6
        turned.save(self.path, exif=exif)
        made = prepare.prepared(self.path, self.folder.name, lambda picture: [])
        with Image.open(made.path) as picture:
            self.assertEqual((picture.size, made.width, made.height), ((600, 900), 600, 900))


class SearchablePdfTests(unittest.TestCase):
    def make(self, source):
        items = [('Hello page', 0.99, (200, 200, 900, 260))]
        folder = tempfile.mkdtemp()
        target = os.path.join(folder, 'made.pdf')
        with mock.patch.object(OCRService, 'engine_status', return_value=RAPID), mock.patch.object(OCRService, '_rapid_raw', return_value=items), mock.patch.object(OCRService, '_text_boxes', return_value=[]):
            OCRService().convert(source, target, 'ocr-pdf', {})
        with pymupdf.open(target) as document:
            return [(round(page.rect.width), round(page.rect.height), page.get_text().strip()) for page in document]

    def test_pictures_get_a_real_page_size(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, 'scan.jpg')
            pictures.write(pages.sample('contract-en').document[0], 'clean', source)
            self.assertEqual(self.make(source), [(595, 842, 'Hello page')])
            frames = [Image.new('RGB', (1240, 1754), color) for color in ('white', 'ivory')]
            source = os.path.join(folder, 'scan.tif')
            frames[0].save(source, save_all=True, append_images=frames[1:])
            self.assertEqual(self.make(source), [(595, 842, 'Hello page')] * 2)


if __name__ == '__main__':
    unittest.main()
