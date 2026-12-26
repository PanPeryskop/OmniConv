import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from docx import Document as WordDocument
from PIL import Image

from app.services.ocr import OCRService
from app.utils.exceptions import OCRError
from tests.test_ocr_document import RAPID, line


class FileCase(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.read = 0

    def raw(self, *_args, **_more):
        self.read += 1
        return [line(f'Words of page {self.read}', 100, 300, 600)]

    def convert(self, name, data, target):
        source, made, service = self.folder / name, self.folder / f'made.{target}', OCRService()
        source.write_bytes(data)
        with mock.patch.object(OCRService, 'engine_status', return_value=RAPID), mock.patch.object(OCRService, '_rapid_raw', self.raw), mock.patch.object(OCRService, '_text_boxes', return_value=[]), \
                mock.patch.object(OCRService, '_upside_down', return_value=False):
            service.convert(str(source), str(made), f'ocr-{target}', {})
        return made, service

    def scan(self, pages=3):
        frames = [Image.effect_noise((600, 800), 60 + number) for number in range(pages)]
        frames[0].save(self.folder / 'scan.tiff', save_all=True, append_images=frames[1:], dpi=(72, 72))
        return (self.folder / 'scan.tiff').read_bytes()


class ManyPagesTests(FileCase):
    def test_every_page_of_a_tiff_goes_to_word_and_text(self):
        data = self.scan()
        made, service = self.convert('a.tiff', data, 'docx')
        self.assertEqual([p.text for p in WordDocument(made).paragraphs if p.text.strip()], ['Words of page 1', 'Words of page 2', 'Words of page 3'])
        self.assertEqual(service.info['pages'], 3)
        self.read = 0
        self.assertIn('Words of page 3', self.convert('a.tif', data, 'txt')[0].read_text(encoding='utf-8'))

    def test_every_page_of_a_tiff_gets_a_text_layer(self):
        with pymupdf.open(self.convert('a.tiff', self.scan(), 'pdf')[0]) as document:
            self.assertEqual([page.get_text().strip() for page in document], ['Words of page 1', 'Words of page 2', 'Words of page 3'])


class DamagedTests(FileCase):
    def pdf(self):
        with pymupdf.open() as document:
            for _ in range(3):
                document.new_page().insert_image((50, 50, 400, 500), stream=self.scan(1))
            return document.tobytes(deflate=False)

    def test_a_damaged_pdf_is_told_in_every_kind_of_result(self):
        whole = self.pdf()
        half = whole[:int(len(whole) * 0.6)]
        for target in ('docx', 'pdf', 'txt'):
            with self.subTest(target=target):
                self.assertEqual([note['code'] for note in self.convert('a.pdf', whole, target)[1].notes], [])
                self.assertEqual([note['code'] for note in self.convert('b.pdf', half, target)[1].notes], ['note_pdf_damaged'])

    def test_a_pdf_that_does_not_open_is_called_damaged(self):
        for data in (b'%PDF-1.7\nnothing here', b'just some text'):
            with self.subTest(data=data), self.assertRaises(OCRError) as caught:
                self.convert('a.pdf', data, 'docx')
            self.assertEqual(caught.exception.code, 'err_pdf_damaged')


if __name__ == '__main__':
    unittest.main()
