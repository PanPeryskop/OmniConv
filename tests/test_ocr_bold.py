import tempfile
import unittest
from pathlib import Path

import cv2
import numpy
import pymupdf
from docx import Document as WordDocument

from app.services.ocr import OCRService
from tests.fakes import page_files
from tests.test_translation import TranslatingModel, TranslationCase
from tests.test_translation_pages import ReadingOcr

BOLD = {'Umowa najmu numer 1', 'Zasady korzystania', 'Oplata', 'Termin', 'Kwota'}


def blurred(data):
    picture = cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_COLOR)
    noise = numpy.random.default_rng(3).normal(0, 6, picture.shape)
    pale = numpy.clip(cv2.GaussianBlur(picture, (0, 0), 1.3) * 0.7 + 50 + noise, 0, 255)
    return cv2.imencode('.jpg', pale.astype(numpy.uint8), [cv2.IMWRITE_JPEG_QUALITY, 60])[1].tobytes()


class BoldTests(unittest.TestCase):
    def recognized(self, data, target, name='a.png'):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        (folder / name).write_bytes(data)
        with page_files.contract() as source, ReadingOcr(source):
            OCRService().convert(str(folder / name), str(folder / f'made.{target}'), f'ocr-{target}', {})
        return folder / f'made.{target}'

    def bold_lines(self, data):
        found = set()
        for paragraph in WordDocument(self.recognized(data, 'docx')).paragraphs:
            for line in ''.join(f'{run.text}|{bool(run.bold)}\n' for run in paragraph.runs if run.text.strip()).splitlines():
                text, _, bold = line.rpartition('|')
                if bold == 'True':
                    found.add(text.strip())
        return found

    def test_bold_lines_of_a_scan_stay_bold_in_word(self):
        data = page_files.picture_of(page_files.contract())
        self.assertEqual(self.bold_lines(data), BOLD)

    def test_a_blurred_photo_has_the_same_bold_lines(self):
        found = self.bold_lines(blurred(page_files.picture_of(page_files.contract())))
        self.assertLessEqual({'Umowa najmu numer 1', 'Zasady korzystania'}, found)
        self.assertLessEqual(found, BOLD)

    def test_a_page_in_one_weight_has_no_bold_lines(self):
        with pymupdf.open() as document:
            page = document.new_page(width=page_files.WIDTH, height=page_files.HEIGHT)
            for number, (size, bold) in enumerate(((22, True), (11, True), (11, True), (9, True), (13, True), (11, True))):
                page_files.write(page, 60, 100 + number * 40, f'Wiersz numer {number} tej samej grubosci', size, bold=bold)
            data = document.tobytes()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        with pymupdf.open(stream=data) as source, ReadingOcr(source):
            (folder / 'a.png').write_bytes(source[0].get_pixmap(dpi=150).tobytes())
            OCRService().convert(str(folder / 'a.png'), str(folder / 'a.docx'), 'ocr-docx', {})
        self.assertFalse(any(run.bold for paragraph in WordDocument(folder / 'a.docx').paragraphs if not paragraph.style.name.startswith('Heading') for run in paragraph.runs))

    def test_web_page_and_markdown_show_bold_text(self):
        data = page_files.picture_of(page_files.contract())
        self.assertIn('<b>Zasady korzystania</b>', self.recognized(data, 'html').read_text(encoding='utf-8'))
        self.assertIn('**Zasady korzystania**', self.recognized(data, 'md').read_text(encoding='utf-8'))


class TranslatedBoldTests(TranslationCase):
    def test_a_translated_photo_keeps_bold_lines(self):
        data = page_files.picture_of(page_files.contract(), kind='JPEG')
        with page_files.contract() as source, ReadingOcr(source), TranslatingModel():
            _state, made = self.translate('a.jpg', data, output='pdf')
        with pymupdf.open(stream=made) as document:
            fonts = {''.join(span['text'] for span in line['spans']).replace('\u00a0', ' ').strip(): line['spans'][0]['font'] for block in document[0].get_text('dict')['blocks'] for line in block.get('lines', ())}
        self.assertIn('Bold', fonts['xZasady xkorzystania'])
        self.assertNotIn('Bold', fonts['xPelny xregulamin xbudynku'])


if __name__ == '__main__':
    unittest.main()
