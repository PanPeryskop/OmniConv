import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from app.services import scheduler
from app.services.document import DocumentConverter
from app.services.job_registry import JobRegistry, registry
from app.utils.client import COOKIE_NAME, LOCAL_OWNER
from app.utils.exceptions import ConversionError
from tests import other_browser
from tests.test_anki import AppCase

OLD_BROWSER = 'c' * 32
DAY = 24 * 3600


def aged(path, seconds):
    path.write_bytes(b'data')
    os.utime(path, (time.time() - seconds,) * 2)
    return path


class CleanupTest(AppCase):
    def setUp(self):
        super().setUp()
        self.outputs = Path(self.app.config['OUTPUT_FOLDER'])
        self.uploads = Path(self.app.config['UPLOAD_FOLDER'])

    def finished(self, job_id, kind):
        path = aged(self.outputs / f'{job_id}.bin', 0)
        registry.start(job_id, LOCAL_OWNER, kind, path.name)
        registry.complete(job_id, str(path))
        return path

    def test_files_put_into_the_folder_by_the_user_stay(self):
        own = aged(self.outputs / 'moje_notatki.docx', 90 * DAY)
        folder = self.outputs / 'Wakacje'
        folder.mkdir(exist_ok=True)
        os.utime(folder, (time.time() - 90 * DAY,) * 2)
        scheduler.run_cleanup(self.app)
        self.assertTrue(own.exists())
        self.assertTrue(folder.exists())

    def test_only_conversions_expire(self):
        paths = {kind: self.finished(f'job_{kind}', kind) for kind in ('convert', 'compress', 'pdf', 'video', 'anki', 'note')}
        with mock.patch('app.services.job_registry.time.time', return_value=time.time() + 30 * DAY):
            registry.cleanup_expired()
        self.assertEqual({kind for kind, path in paths.items() if path.exists()}, {'pdf', 'video', 'anki', 'note'})

    def test_zero_hours_keeps_conversions(self):
        before = registry.retention_seconds
        self.addCleanup(registry.set_retention, before / 3600)
        path = self.finished('job_forever', 'convert')
        registry.set_retention(0)
        with mock.patch('app.services.job_registry.time.time', return_value=time.time() + 900 * DAY):
            registry.cleanup_expired()
        self.assertTrue(path.exists())

    def test_old_uploads_go_away(self):
        old = aged(self.uploads / 'stary.pdf', 2 * DAY)
        fresh = aged(self.uploads / 'nowy.pdf', 2 * 3600)
        scheduler.run_cleanup(self.app)
        self.assertEqual((old.exists(), fresh.exists()), (False, True))


class InterruptedTest(unittest.TestCase):
    def test_half_written_result_is_removed_at_the_next_start(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            app = mock.Mock(config={'DATA_FOLDER': folder, 'RESULT_RETENTION_HOURS': 24})
            first = JobRegistry()
            first.init_app(app)
            path = Path(folder) / 'half.mp4'
            path.write_bytes(b'x')
            first.start('one', LOCAL_OWNER, 'convert', 'half.mp4')
            first.expect('one', str(path))
            JobRegistry().init_app(app)
            self.assertFalse(path.exists())


class OwnerTest(AppCase):
    def titles(self, client):
        return [job['title'] for job in client.get('/api/jobs').get_json()['data']['jobs']]

    def test_old_cookie_moves_its_data_to_this_computer(self):
        registry.start('old_job', OLD_BROWSER, 'pdf', 'stare.pdf')
        registry.complete('old_job', None)
        client = self.app.test_client()
        client.set_cookie(COOKIE_NAME, OLD_BROWSER)
        self.assertIn('stare.pdf', self.titles(client))
        self.assertIsNone(client.get_cookie(COOKIE_NAME))
        self.assertIn('stare.pdf', self.titles(self.app.test_client()))

    def test_a_phone_cannot_claim_the_computer(self):
        registry.start('home_job', LOCAL_OWNER, 'pdf', 'domowe.pdf')
        phone = other_browser(self.app)
        phone.set_cookie(COOKIE_NAME, LOCAL_OWNER)
        self.assertNotIn('domowe.pdf', self.titles(phone))
        self.assertEqual(phone.post('/api/settings/adopt').status_code, 403)

    def test_data_of_other_browsers_can_be_taken_over(self):
        registry.start('lost_job', 'd' * 32, 'pdf', 'zgubione.pdf')
        registry.complete('lost_job', None)
        self.assertGreaterEqual(self.client.get('/api/settings').get_json()['data']['other_data']['jobs'], 1)
        self.assertEqual(self.client.post('/api/settings/adopt').get_json()['data']['other_data'], {'jobs': 0, 'decks': 0, 'library': 0})
        self.assertIn('zgubione.pdf', self.titles(self.client))


class ScanTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def pdf(self, *kinds):
        path = self.folder / 'a.pdf'
        with pymupdf.open() as doc:
            for kind in kinds:
                page = doc.new_page()
                if kind == 'text':
                    page.insert_text((72, 72), 'Zwykly tekst na stronie')
                else:
                    pixels = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 60), False)
                    pixels.clear_with(120)
                    page.insert_image(page.rect, pixmap=pixels)
            doc.save(path)
        return str(path)

    def convert(self, source, target):
        converter = DocumentConverter()
        output = converter.convert(source, str(self.folder / f'out.{target}'), target)
        return output, {note['code']: note['count'] for note in converter.notes}

    def test_scan_without_text_is_an_error(self):
        for target in ('txt', 'md'):
            with self.subTest(target), self.assertRaises(ConversionError) as caught:
                self.convert(self.pdf('scan'), target)
            self.assertEqual(caught.exception.code, 'err_pdf_no_text')

    def test_scanned_pages_are_reported(self):
        for target in ('txt', 'html', 'docx', 'epub'):
            with self.subTest(target):
                self.assertEqual(self.convert(self.pdf('text', 'scan'), target)[1].get('note_pages_no_text'), 1)

    def test_page_that_cannot_be_rebuilt_becomes_a_picture(self):
        import docx
        from pdf2docx.page.Page import Page
        original = Page.parse

        failures = [ValueError('broken page')]

        def broken(page, **settings):
            if page.id == 1 and failures:
                raise failures.pop()
            return original(page, **settings)

        path = self.folder / 'b.pdf'
        with pymupdf.open() as doc:
            for text in ('Pierwsza', 'Druga', 'Trzecia'):
                doc.new_page().insert_text((72, 72), text)
            doc.save(path)
        with mock.patch.object(Page, 'parse', broken):
            output, notes = self.convert(str(path), 'docx')
        self.assertEqual(notes, {'note_pages_as_pictures': 1})
        result = docx.Document(output)
        text = ' '.join(paragraph.text for paragraph in result.paragraphs)
        self.assertIn('Pierwsza', text)
        self.assertIn('Trzecia', text)
        self.assertEqual(len(result.inline_shapes), 1)


if __name__ == '__main__':
    unittest.main()
