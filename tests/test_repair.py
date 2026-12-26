import hashlib
import io
import json
import os
import random
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

import numpy
import openpyxl
import pymupdf
from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from app.services import anki_source, markdown_doc
from app.services.repair import REPAIRABLE, limits, repair
from app.services.repair.text_encoding import decode, unmixed_lines
from app.services.repair.xml_mend import rooted, strict
from app.services.steps import Context, Item, checked_steps, run_steps
from app.utils.exceptions import CodedError
from tests import broken_files as broken
from tests.test_steps import StepsCase

DOCUMENT = 'word/document.xml'


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RepairCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def mend(self, extension, data, budget=None):
        source, target = self.folder / f'in.{extension}', self.folder / f'out.{extension}'
        source.write_bytes(data)
        target.unlink(missing_ok=True)
        before = fingerprint(source)
        try:
            made, notes, changed = repair(str(source), str(target), extension, 'in', budget)
        finally:
            self.assertEqual(before, fingerprint(source))
        self.notes = {note['code'].removeprefix('note_repair_'): note for note in notes}
        self.kind, self.changed = made, changed
        return target.read_bytes()

    def refuse(self, code, extension, data, budget=None):
        with self.assertRaises(CodedError) as caught:
            self.mend(extension, data, budget)
        self.assertEqual(caught.exception.code, code)


class HealthyFilesTest(RepairCase):
    def test_a_healthy_file_stays_the_same(self):
        for name, data in broken.healthy().items():
            with self.subTest(name):
                self.assertEqual(self.mend(name.rsplit('.', 1)[-1], data), data)
                self.assertEqual(list(self.notes), ['healthy'])

    def test_encrypted_pdf_is_not_called_damaged(self):
        with pymupdf.open('pdf', broken.pdf()) as doc:
            data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', deflate=True)
        self.assertEqual(self.mend('pdf', data), data)
        self.assertEqual(list(self.notes), ['healthy'])


class PdfTest(RepairCase):
    def test_half_of_a_pdf_gives_half_of_the_lines(self):
        made = self.mend('pdf', broken.cut(broken.pdf(), 0.5))
        self.assertGreaterEqual(broken.found_pdf(made)[0], 150)
        self.assertEqual((self.notes['pages']['count'], self.notes['pages']['total'], self.notes['pages_lost']['pages']), (5, 10, '6-10'))
        with pymupdf.open('pdf', made) as doc:
            self.assertEqual((doc.page_count, doc.is_repaired), (5, False))

    def test_missing_pages_are_named(self):
        data = broken.pdf()
        with pymupdf.open('pdf', data) as doc:
            lost = [f'\n{doc.page_xref(index)} 0 obj'.encode() for index in (2, 6)]
        for mark in lost:
            place = data.index(mark)
            data = data[:place] + bytes(data.index(b'endobj', place) - place) + data[data.index(b'endobj', place):]
        self.mend('pdf', data)
        self.assertEqual((self.notes['pages']['count'], self.notes['pages']['total'], self.notes['pages_lost']['pages']), (8, 10, '3, 7'))

    def test_pdf_with_packed_objects_cut_short(self):
        for name, data in (('one font', broken.pdf(True)), ('many fonts', broken.pdf(True, 3))):
            with self.subTest(name):
                made = self.mend('pdf', broken.cut(data, 0.8))
                self.assertGreaterEqual(broken.found_pdf(made)[0], 230)
                self.assertIn('pages_unknown', self.notes)
                self.assertIn('pages_composed', self.notes)
                with pymupdf.open('pdf', made) as doc:
                    self.assertIn(broken.sentence(7, 101), ''.join(page.get_text() for page in doc).replace('\xa0', ' '))

    def test_damaged_place_in_a_picture_is_reported(self):
        self.mend('pdf', broken.hole(broken.pdf()))
        self.assertEqual(self.notes['pages_partial']['pages'], '5')

    def test_text_before_the_file(self):
        self.assertEqual(broken.found_pdf(self.mend('pdf', b'HTTP/1.1 200 OK\r\n\r\n' * 100 + broken.pdf())), (300, 10))

    def test_password_is_not_guessed(self):
        with pymupdf.open('pdf', broken.pdf()) as doc:
            data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='user')
        self.refuse('err_pdf_password', 'pdf', data)


class OfficeTest(RepairCase):
    def words(self, data):
        self.document = Document(io.BytesIO(data))
        return broken.found_docx(data)

    def test_half_of_a_word_file(self):
        self.assertEqual(self.words(self.mend('docx', broken.cut(broken.docx(), 0.5))), (300, 60, 2))
        self.assertEqual(self.notes['pictures_lost']['count'], 3)

    def test_word_file_with_one_broken_part(self):
        cases = broken.damaged()
        for name in ('docx lost tag', 'docx forbidden letter', 'docx no types', 'docx no styles', 'docx no links', 'docx no list', 'docx wrong sizes', 'docx twice'):
            with self.subTest(name):
                self.assertEqual(self.words(self.mend(*cases[name])), (300, 60, 5))

    def test_cut_text_says_that_the_end_is_missing(self):
        self.assertGreater(self.words(self.mend(*broken.damaged()['docx half text']))[0], 150)
        self.assertIn('text_cut', self.notes)

    def test_every_uncertain_paragraph_is_marked(self):
        right = {item.text for item in Document(io.BytesIO(broken.docx())).paragraphs}
        for mask in (0xFF, 1, 64):
            for share in (0.1, 0.5, 0.9):
                with self.subTest(mask=mask, share=share):
                    self.words(self.mend('docx', broken.flipped(broken.docx(), DOCUMENT, share, mask)))
                    plain = [item.text for item in self.document.paragraphs if item.text.strip() and next(item._p.iter(qn('w:shd')), None) is None]
                    self.assertEqual([text for text in plain if text not in right], [])
                    self.assertIn('marked', self.notes)
                    if share == 0.5:
                        self.assertGreaterEqual(len(right & {item.text for item in self.document.paragraphs}), 100)

    def test_excel(self):
        with zipfile.ZipFile(io.BytesIO(broken.xlsx())) as book:
            place = book.getinfo('xl/sharedStrings.xml').header_offset
        self.assertGreaterEqual(broken.found_xlsx(self.mend('xlsx', broken.xlsx()[:place]))[0], 990)
        self.assertGreater(self.notes['cells_lost']['count'], 1900)
        self.assertEqual(broken.found_xlsx(self.mend('xlsx', broken.without_list(broken.xlsx()))), (1000, 1000))
        made = openpyxl.load_workbook(io.BytesIO(self.mend('xlsx', broken.xlsx())))
        self.assertEqual(made.sheetnames, ['Umowy', 'Koszty'])

    def test_wrong_byte_in_a_sheet(self):
        right = {row[0]: row for row in openpyxl.load_workbook(io.BytesIO(broken.xlsx()))['Umowy'].iter_rows(values_only=True)}
        made = openpyxl.load_workbook(io.BytesIO(self.mend(*broken.damaged()['xlsx wrong byte'])))['Umowy']
        first = self.notes['rows_unsure']['count']
        self.assertGreater(first, 400)
        for number, row in enumerate(made.iter_rows(values_only=True, max_row=first - 1), 1):
            self.assertEqual(row, right[number])

    def test_powerpoint(self):
        slides, pictures = broken.found_pptx(self.mend('pptx', broken.cut(broken.pptx(), 0.5)))
        self.assertGreaterEqual(slides, 10)
        self.assertGreaterEqual(pictures, 9)
        self.assertEqual(self.notes['slides']['total'], 20)

    def test_picture_whose_namespace_is_lost(self):
        for mark in (b'xmlns:a=', b'xmlns:pic='):
            with self.subTest(mark):
                data = broken.member(broken.docx(), DOCUMENT, lambda body, mark=mark: body.replace(mark, b'x"lns:a=', 1))
                self.assertEqual(self.words(self.mend('docx', data))[:2], (300, 60))

    def test_no_loose_part_of_a_picture_stays_in_the_text(self):
        data = broken.member(broken.docx(), DOCUMENT, lambda body: body.replace(b'<w:drawing>', b'<w:drXwing>', 2).replace(b'<wp:inline', b'<wp:in"ine', 1))
        self.assertEqual(self.words(self.mend('docx', data))[:2], (300, 60))
        for item in self.document.element.body.iter('{*}blip', '{*}extent', '{*}graphic'):
            self.assertIn(qn('w:drawing'), [parent.tag for parent in item.iterancestors()])

    def test_wrong_header_of_a_part_is_not_healthy(self):
        for extension, data in (('docx', broken.docx()), ('xlsx', broken.xlsx())):
            for place, value in ((4, 53), (6, 1), (14, 9), (22, 149)):
                with self.subTest(extension=extension, place=place):
                    changed = bytearray(data)
                    changed[place] ^= value
                    made = self.mend(extension, bytes(changed))
                    self.assertTrue(self.changed)
                    with zipfile.ZipFile(io.BytesIO(made)) as after, zipfile.ZipFile(io.BytesIO(data)) as before:
                        self.assertEqual(set(after.namelist()), set(before.namelist()))

    def test_rows_and_cells_have_only_known_marks(self):
        with zipfile.ZipFile(io.BytesIO(self.mend('xlsx', broken.hole(broken.xlsx())))) as book:
            root = strict(book.read('xl/worksheets/sheet1.xml'))
        numbers = [int(row.get('r')) for row in root.iter('{*}row')]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertLessEqual({key for cell in root.iter('{*}c') for key in cell.attrib}, {'r', 's', 't'})
        self.assertTrue(all(cell.get('r') for cell in root.iter('{*}c')))

    def test_slide_without_content_keeps_a_valid_frame(self):
        data = broken.member(broken.pptx(), 'ppt/slides/slide3.xml', lambda body: body[:body.find(b'<p:spTree>') + 10])
        slides, _pictures = broken.found_pptx(self.mend('pptx', data))
        self.assertEqual(slides, 19)
        self.assertEqual(self.notes['slides']['total'], 20)

    def test_only_pictures_left(self):
        with zipfile.ZipFile(io.BytesIO(broken.docx())) as archive:
            data = broken.member(broken.docx(), DOCUMENT, lambda _data: None)
            pictures = [name for name in archive.namelist() if '/media/' in name]
        with zipfile.ZipFile(io.BytesIO(self.mend('docx', data))) as made:
            self.assertEqual(len(made.namelist()), len(pictures))
        self.assertEqual(self.kind, 'zip')
        self.assertIn('only_pictures', self.notes)

    def test_book(self):
        self.assertGreaterEqual(broken.found_epub(self.mend('epub', broken.cut(broken.epub(), 0.5)), self.folder)[0], 6)
        self.assertIn('book_order', self.notes)


class PictureTest(RepairCase):
    def test_half_of_a_photo(self):
        photo = broken.picture(1, (1200, 900), quality=90)
        for name, data in (('cut', broken.cut(photo, 0.5)), ('early end', broken.early_end(photo))):
            with self.subTest(name):
                made = numpy.asarray(Image.open(io.BytesIO(self.mend('jpg', data))).convert('RGB')).astype(int)
                right = numpy.asarray(Image.open(io.BytesIO(photo)).convert('RGB')).astype(int)
                rows = int((numpy.abs(made - right).max(axis=(1, 2)) == 0).sum())
                self.assertGreaterEqual(rows, 900 * 0.49)
                self.assertAlmostEqual(self.notes['picture_cut']['count'], 100 - rows * 100 / 900, delta=3)

    def test_photo_saved_in_passes_is_called_less_sharp(self):
        self.mend(*broken.damaged()['jpg woven cut'])
        self.assertIn('picture_rough', self.notes)

    def test_png_keeps_exact_rows(self):
        right = broken.picture(1, (1200, 900), 'PNG')
        made = numpy.asarray(Image.open(io.BytesIO(self.mend('png', broken.cut(right, 0.5)))))
        same = (made == numpy.asarray(Image.open(io.BytesIO(right)))).all(axis=(1, 2))
        self.assertGreaterEqual(int(same.sum()), 440)

    def test_wrong_ending(self):
        self.mend('png', broken.picture(1))
        self.assertEqual((self.kind, self.notes['type']['format']), ('jpg', 'JPG'))


class TextTest(RepairCase):
    def test_polish_sentences_in_old_encodings(self):
        sentences = [broken.sentence(10, number).capitalize() + '.' for number in range(200)]
        for encoding in ('utf-8', 'cp1250', 'iso8859_2', 'cp852', 'utf-16', 'mac_latin2'):
            with self.subTest(encoding):
                right = sum(decode(text.encode(encoding))[0] == text for text in sentences)
                self.assertGreaterEqual(right, 198)

    def test_good_text_is_not_changed(self):
        words = {
            'pl': broken.WORDS, 'en': "the house isn’t what it’s “quoted” café naïve résumé price £5 and it was not".split(),
            'de': 'Straße Größe über für schön Mädchen Übung öffnen das ist nicht ein Haus'.split(), 'es': 'niño mañana está años después información corazón ¿cómo útil él'.split(),
        }
        pick = random.Random(2)
        for language, known in words.items():
            for _ in range(50):
                text = ' '.join(pick.choice(known) for _ in range(12))
                self.assertEqual(unmixed_lines(decode(text.encode('utf-8'))[0]), (text, 0), language)

    def test_letters_saved_twice(self):
        text = broken.CP1250_TEXT
        for wrong in ('cp1250', 'latin-1'):
            mixed = text.encode('utf-8').decode(wrong, 'ignore')
            if mixed.encode(wrong).decode('utf-8', 'ignore') == text:
                self.assertEqual(self.mend('txt', mixed.encode('utf-8')).decode('utf-8'), text)
                self.assertIn('letters', self.notes)

    def test_cards_and_markdown_read_old_polish_files(self):
        path = self.folder / 'old.txt'
        for encoding in ('cp1250', 'iso8859_2', 'cp852', 'utf-8'):
            path.write_bytes(broken.CP1250_TEXT.encode(encoding))
            self.assertEqual(anki_source.read_text(path), broken.CP1250_TEXT, encoding)
            self.assertEqual(markdown_doc.read_markdown(str(path)), broken.CP1250_TEXT, encoding)


class ArchiveTest(RepairCase):
    def test_half_of_an_archive(self):
        self.assertEqual(broken.found_zip(self.mend('zip', broken.cut(broken.archive(), 0.5))), (6,))
        self.assertEqual(self.notes['files_cut']['names'], 'plik07.txt')
        self.assertIn('files_unknown', self.notes)

    def test_names_do_not_leave_the_folder(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            for name in ('../../outside.txt', '/root.txt', 'C:\\windows\\x.txt', 'a/../../b.txt'):
                archive.writestr(name, 'text')
        with zipfile.ZipFile(io.BytesIO(self.mend('zip', broken.without_list(stream.getvalue())))) as made:
            names = made.namelist()
        self.assertEqual(len(names), 4)
        self.assertFalse([name for name in names if '..' in name.split('/') or name.startswith('/') or ':' in name or '\\' in name])

    def test_tar(self):
        self.assertEqual(broken.found_zip(self.mend('tgz', broken.cut(broken.tarball(), 0.5))), (5,))


class RefusedTest(RepairCase):
    def test_files_with_nothing_inside(self):
        self.refuse('err_file_empty', 'pdf', b'')
        self.refuse('err_repair_zeros', 'docx', bytes(50_000))
        self.refuse('err_repair_nothing', 'pdf', random.Random(1).randbytes(20_000))
        self.refuse('err_repair_web', 'pdf', b'<!DOCTYPE html><html><body>Sign in</body></html>')


class LimitsTest(RepairCase):
    def bomb(self, size=40 * 1024 ** 2):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('a.txt', bytes(size))
        return broken.without_list(stream.getvalue())

    def test_unpacked_size(self):
        started = time.monotonic()
        self.refuse('err_repair_too_large', 'zip', self.bomb(), limits.Budget(unpacked=10 * 1024 ** 2))
        self.assertLess(time.monotonic() - started, 5)

    def test_size_of_one_part(self):
        data = broken.member(broken.docx(), DOCUMENT, lambda body: body.replace(b'AKAPIT001', b'A' * 3_000_000))
        with mock.patch.object(limits, 'MAX_PART', 1024 ** 2):
            self.refuse('err_repair_too_large', 'docx', broken.without_list(data))

    def test_size_of_the_file(self):
        with mock.patch.object(limits, 'MAX_FILE', 1000):
            self.refuse('err_repair_too_large', 'pdf', broken.pdf())

    def test_number_of_parts(self):
        with mock.patch.object(limits, 'MAX_PARTS', 3):
            self.refuse('err_repair_too_large', 'zip', broken.archive())

    def test_number_of_objects(self):
        with mock.patch.object(limits, 'MAX_OBJECTS', 5):
            self.refuse('err_repair_too_large', 'pdf', broken.cut(broken.pdf(True), 0.5))

    def test_time(self):
        self.refuse('err_repair_slow', 'zip', broken.without_list(broken.archive()), limits.Budget(seconds=-1))

    def test_stream_that_unpacks_to_a_lot(self):
        packed = zlib.compress(bytes(40 * 1024 ** 2))
        data = b'%PDF-1.5\n1 0 obj\n<</Type/ObjStm/N 1/First 4/Length ' + str(len(packed)).encode() + b'/Filter/FlateDecode>>\nstream\n' + packed + b'\nendstream\nendobj\n'
        self.refuse('err_repair_too_large', 'pdf', data, limits.Budget(unpacked=5 * 1024 ** 2))

    def test_depth_of_xml(self):
        result = rooted(b'<a>' * 50_000 + b'x')
        deepest, item = 0, result.root
        while item is not None:
            deepest, item = deepest + 1, item[0] if len(item) else None
        self.assertLessEqual(deepest, limits.MAX_DEPTH)

    def test_entities_are_not_read(self):
        secret = self.folder / 'secret.txt'
        secret.write_text('SECRET')
        for data in (
            f'<!DOCTYPE a [<!ENTITY x SYSTEM "{secret.as_uri()}">]><a>&x;</a>'.encode(),
            b'<!DOCTYPE a [<!ENTITY x "' + b'y' * 1000 + b'"><!ENTITY z "&x;&x;&x;&x;">]><a>&z;&z;</a>',
        ):
            self.assertIsNone(strict(data))
            text = ''.join(rooted(data).root.itertext())
            self.assertNotIn('SECRET', text)
            self.assertLess(len(text), 100)


class StepTest(StepsCase):
    def send(self, name, data):
        return self.client.post('/api/repair/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')

    def test_whole_way_through_the_app(self):
        uploaded = self.send('umowa.docx', broken.cut(broken.docx(), 0.5)).get_json()['data']
        source = self.client.get(f'/api/files/{uploaded["file_id"]}/download').data
        started = self.call('post', '/api/steps/run', steps=[{'id': 'repair'}], file_ids=[uploaded['file_id']], ui_language='pl')
        job = self.finished(started['job_id'])
        self.assertEqual(job['result_names'], ['umowa_naprawiony.docx'])
        self.assertIn({'code': 'note_repair_pictures_lost', 'count': 3, 'file': 'umowa.docx'}, job['notes'])
        made = self.client.get(f'/api/jobs/{started["job_id"]}/download').data
        self.assertEqual(broken.found_docx(made), (300, 60, 2))
        self.assertEqual(self.client.get(f'/api/files/{uploaded["file_id"]}/download').data, source)

    def test_every_kind_can_be_sent(self):
        for extension in ('xlsx', 'zip', 'txt', 'epub', 'tgz'):
            self.assertIn(extension, REPAIRABLE)
            self.assertEqual(self.send(f'a.{extension}', b'data').status_code, 200, extension)
        self.assertEqual(self.send('a.exe', b'data').status_code, 400)

    def test_error_reaches_the_user(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'a.docx')
            path.write_bytes(bytes(1000))
            with self.assertRaises(CodedError) as caught:
                run_steps(checked_steps([{'id': 'repair'}]), [Item(str(path), 'a.docx')], Context(folder))
            self.assertEqual(caught.exception.code, 'err_repair_zeros')

    def test_damaged_archive_can_be_repaired(self):
        response = self.client.post('/api/upload-archive', data={'file': (io.BytesIO(broken.cut(broken.archive(), 0.5)), 'a.zip')}, content_type='multipart/form-data')
        error = response.get_json()['error']
        self.assertEqual(error['code'], 'err_archive_damaged')
        self.assertEqual(self.client.get(f'/api/files/{error["details"]["file_id"]}').status_code, 200)

    def test_damaged_picture_has_its_own_message(self):
        from app.services.image import ImageConverter
        from app.utils.exceptions import ConversionError
        with tempfile.TemporaryDirectory() as folder:
            for name, data in (('a.jpg', broken.cut(broken.picture(1), 0.5)), ('a.png', broken.cut(broken.picture(1, kind='PNG'), 0.5)), ('b.png', b'nothing')):
                path = Path(folder, name)
                path.write_bytes(data)
                with self.assertRaises(ConversionError) as caught:
                    ImageConverter().convert(str(path), str(Path(folder, 'out.webp')), 'webp', {})
                self.assertEqual(caught.exception.code, 'err_image_damaged', name)
                self.assertEqual(json.dumps(os.listdir(folder)).count('out.webp'), 0)


if __name__ == '__main__':
    unittest.main()
