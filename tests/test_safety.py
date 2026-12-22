import io
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image, UnidentifiedImageError

from app.routes import api_common
from app.services import ffmpeg, office, office_text
from app.services.compressor import ImageCompressor, PdfCompressor
from app.services.document import DocumentConverter
from app.services.image import open_picture
from app.services.ocr import OCRService
from app.services.office import OfficeError
from app.services.video_downloader import VideoDownloaderService
from app.utils.slots import JobSlots
from app.utils.cookies import clear_cookie_copies, cookie_copy, copies_folder
from tests.test_anki import AppCase

CONTAINER = (
    '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
    '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
)
PACKAGE = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest>'
    '<item id="a" href="a.{extension}" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>'
)


def book(path, size, extension='xhtml'):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('META-INF/container.xml', CONTAINER)
        archive.writestr('c.opf', PACKAGE.format(extension=extension))
        archive.writestr(f'a.{extension}', '<html><body><p>' + 'a' * size + '</p></body></html>')


def psd(width=8, height=8):
    return b'8BPS' + struct.pack('>H6xHIIHH', 1, 3, height, width, 8, 3) + b'\0' * 12 + b'\0\0' + bytes(width * height * 3)


class FilesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_disguised_image_formats_are_refused(self):
        path = self.folder / 'photo.png'
        path.write_bytes(psd())
        with Image.open(path) as image:
            self.assertEqual(image.format, 'PSD')
        with self.assertRaises(UnidentifiedImageError):
            open_picture(str(path))

    def test_usual_images_open_under_any_name(self):
        for name in ('JPEG', 'PNG', 'WEBP', 'GIF', 'BMP', 'TIFF', 'ICO', 'HEIF', 'AVIF'):
            with self.subTest(name):
                data = io.BytesIO()
                open_picture(io.BytesIO(self.png()))
                Image.new('RGB', (32, 32), 'red').save(data, name)
                with open_picture(io.BytesIO(data.getvalue())) as image:
                    image.load()

    @staticmethod
    def png():
        data = io.BytesIO()
        Image.new('RGB', (8, 8)).save(data, 'PNG')
        return data.getvalue()

    def test_books_that_unpack_to_too_much_are_refused(self):
        path = self.folder / 'book.epub'
        for extension in ('xhtml', 'page'):
            with self.subTest(extension), mock.patch.object(office_text, 'MAX_PAGE', 100_000):
                book(path, 200_000, extension)
                with self.assertRaises(OfficeError) as caught:
                    office_text.book_html(str(path))
                self.assertEqual(caught.exception.code, 'err_document_too_large')
                book(path, 50_000, extension)
                self.assertIn('aaa', office_text.book_html(str(path))[1])

    def test_office_files_have_a_text_limit(self):
        path = self.folder / 'a.docx'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('word/document.xml', 'a' * (office.MAX_TEXT_PART + 1))
        with self.assertRaises(OfficeError) as caught:
            office.check_package(str(path))
        self.assertEqual(caught.exception.code, 'err_document_too_large')

    def test_pdf_book_takes_language_and_titles_from_the_document(self):
        import fitz
        from ebooklib import epub
        source, target = self.folder / 'a.pdf', self.folder / 'Wykład 1.epub'
        doc = fitz.open()
        for _ in range(3):
            doc.new_page().insert_text((72, 72), 'To jest wyklad i nie jest to test, bo tekst jest po polsku oraz ma wiele stron')
        doc.save(source)
        DocumentConverter().convert(str(source), str(target), 'epub')
        result = epub.read_epub(str(target))
        self.assertEqual(result.get_metadata('DC', 'language')[0][0], 'pl')
        self.assertEqual(result.get_metadata('DC', 'title')[0][0], 'Wykład 1')
        self.assertEqual(result.get_metadata('DC', 'creator'), [])
        self.assertEqual([link.title for link in result.toc], ['Strona 1', 'Strona 2', 'Strona 3'])
        doc.set_toc([[1, 'Wstęp', 1], [1, 'Koniec', 3]])
        doc.save(self.folder / 'b.pdf')
        DocumentConverter().convert(str(self.folder / 'b.pdf'), str(target), 'epub')
        self.assertEqual([link.title for link in epub.read_epub(str(target)).toc], ['Wstęp', 'Koniec'])

    def test_animation_keeps_frames_and_can_be_cancelled(self):
        source, target = self.folder / 'a.gif', self.folder / 'a.webp'
        frames = [Image.effect_noise((160, 120), 60 + index).convert('RGB') for index in range(12)]
        frames[0].save(source, save_all=True, append_images=frames[1:], duration=[50 + index * 10 for index in range(12)], loop=0)
        result = ImageCompressor().compress(str(source), str(target), 0.04)
        with Image.open(result) as image:
            self.assertEqual((image.n_frames, image.format), (12, 'WEBP'))
            self.assertLess(image.width, 160)
            image.seek(11)
            image.load()
            self.assertEqual(round(image.info['duration']), 160)
        seen = []

        class Stopped(ImageCompressor):
            is_cancelled = property(lambda self: seen.append(1) or len(seen) > 8, lambda self, value: None)

        self.assertIsNone(Stopped().compress(str(source), str(self.folder / 'b.webp'), 0.04))
        self.assertFalse((self.folder / 'b.webp').exists())

    def test_external_step_of_pdf_compression_stops_at_once(self):
        compressor = PdfCompressor()
        self.assertTrue(compressor._finished([sys.executable, '-c', '']))
        self.assertFalse(compressor._finished([sys.executable, '-c', 'raise SystemExit(1)']))
        self.assertFalse(compressor._finished([str(self.folder / 'missing.exe')]))
        threading.Timer(0.5, compressor.cancel).start()
        started = time.monotonic()
        self.assertFalse(compressor._finished([sys.executable, '-c', 'import time; time.sleep(30)']))
        self.assertLess(time.monotonic() - started, 5)

    def test_downloader_uses_the_bundled_ffmpeg(self):
        with mock.patch.object(ffmpeg, 'ffmpeg_path', return_value='C:/tools/ffmpeg.exe'):
            options = VideoDownloaderService(str(self.folder))._get_base_opts()
        self.assertEqual(options['ffmpeg_location'], 'C:/tools/ffmpeg.exe')
        with mock.patch.object(ffmpeg, 'ffmpeg_path', side_effect=ffmpeg.FFmpegError('missing')):
            self.assertNotIn('ffmpeg_location', VideoDownloaderService(str(self.folder))._get_base_opts())

    def test_model_download_needs_free_space(self):
        from app.services.model_files import fetch
        from app.services.speech import DownloadError
        with mock.patch('shutil.disk_usage', return_value=mock.Mock(free=10)), mock.patch('requests.get') as get:
            with self.assertRaises(DownloadError) as caught:
                fetch('https://example.com', self.folder / 'model.bin', {'size': 100, 'sha256': ''}, None, None, DownloadError)
        self.assertEqual(caught.exception.code, 'err_disk_full')
        get.assert_not_called()

    def test_idle_ocr_engine_is_released(self):
        with mock.patch.object(OCRService, '_rapid_engines', {'a': object()}):
            OCRService._rapid_used = time.monotonic()
            self.assertFalse(OCRService.release_idle_rapid(60))
            OCRService._rapid_used = time.monotonic() - 61
            self.assertTrue(OCRService.release_idle_rapid(60))
            self.assertFalse(OCRService._rapid_engines)


class RequestsTest(AppCase):
    def upload(self, name, data):
        return self.client.post('/api/upload', data={'file': (io.BytesIO(data), name)}).get_json()['data']

    def finished(self, file_id, output_format):
        job = self.client.post('/api/convert', json={'file_id': file_id, 'output_format': output_format}).get_json()['data']['job_id']
        for _ in range(200):
            state = self.client.get(f'/api/status/{job}').get_json()['data']
            if state['status'] in ('completed', 'failed', 'cancelled'):
                return state
            time.sleep(0.05)
        self.fail('The job did not finish')

    def test_pages_have_protective_headers(self):
        first, second = self.client.get('/'), self.client.get('/')
        policy = first.headers['Content-Security-Policy']
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertNotIn("'unsafe-inline'", policy.split('script-src')[1].split(';')[0])
        self.assertNotEqual(policy, second.headers['Content-Security-Policy'])
        for response in (first, self.client.get('/api/jobs'), self.client.get('/static/js/app.js')):
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(response.headers['X-Frame-Options'], 'DENY')

    def test_pages_have_no_code_the_policy_blocks(self):
        for path in ('/', '/youtube', '/sharepoint', '/pdf', '/compress', '/chat', '/anki', '/jobs', '/dashboard', '/about', '/settings', '/connect', '/api/docs'):
            page = self.client.get(path).get_data(as_text=True)
            with self.subTest(path):
                self.assertNotRegex(page, r'<script>')
                self.assertNotRegex(page, r'\son[a-z]+="')
        self.assertNotRegex(self.client.get('/static/offline.html').get_data(as_text=True), r'<script>|\son[a-z]+="')

    def test_empty_and_damaged_files_are_named(self):
        for name, data, output, code in (
            ('a.pdf', b'', 'docx', 'err_file_empty'), ('b.pdf', b'%PDF-1.7 nothing', 'txt', 'err_pdf_damaged'), ('c.png', b'', 'jpg', 'err_file_empty'),
        ):
            with self.subTest(name):
                self.assertEqual(self.finished(self.upload(name, data)['file_id'], output)['error_code'], code)

    def test_full_queue_is_shown_and_can_be_cancelled(self):
        data = FilesTest.png()
        file_id = self.upload('a.png', data)['file_id']
        slots = JobSlots(0)
        with mock.patch('app.routes.api_convert.light_slots', slots):
            send = lambda: self.client.post('/api/convert', json={'file_id': file_id, 'output_format': 'jpg'}).get_json()['data']['job_id']
            state = lambda job: self.client.get(f'/api/status/{job}').get_json()['data']
            first, second = send(), send()
            time.sleep(0.2)
            self.assertEqual((state(first)['waiting'], state(first)['queue_position']), (True, 1))
            self.assertEqual(state(second)['queue_position'], 2)
            self.client.post(f'/api/cancel/{first}')
            for _ in range(60):
                if state(first)['status'] == 'cancelled':
                    break
                time.sleep(0.05)
            self.assertEqual(state(first)['status'], 'cancelled')
            for _ in range(60):
                if state(second)['queue_position'] == 1:
                    break
                time.sleep(0.05)
            self.assertEqual(state(second)['queue_position'], 1)
            slots.limit = 1
            for _ in range(100):
                if state(second)['status'] == 'completed':
                    break
                time.sleep(0.05)
            self.assertEqual(state(second)['status'], 'completed')
            self.assertNotIn('waiting', state(second))
            self.assertEqual(slots.running, 0)

    def test_clearing_everything_removes_saved_cookies(self):
        cookies = '# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tFALSE\t0\ta\tb\n'
        self.assertTrue(self.client.post('/api/sharepoint/cookies', json={'content': cookies}).get_json()['present'])
        self.assertTrue(self.client.delete('/api/data').get_json()['data']['cookies'])
        self.assertFalse(self.client.get('/api/sharepoint/cookies').get_json()['present'])
        self.assertEqual(os.listdir(copies_folder(self.app)), [])

    def test_cookie_copies_left_by_a_crash_are_removed(self):
        old = Path(tempfile.gettempdir(), 'oc_cookies_left_by_test.txt')
        old.write_text('secret')
        os.utime(old, (1, 1))
        with self.app.app_context():
            left = cookie_copy(b'secret')
        clear_cookie_copies(self.app)
        self.assertFalse(os.path.exists(left) or old.exists())

    def test_odd_library_files_do_not_leave_an_empty_collection(self):
        before = len(self.client.get('/api/library').get_json()['data']['items'])
        self.assertEqual(self.client.post('/api/library', json={'file_ids': [{}, [], 5, None]}).status_code, 200)
        self.assertEqual(self.client.post('/api/library', json={'file_ids': ['missing']}).status_code // 100, 4)
        self.assertEqual(len(self.client.get('/api/library').get_json()['data']['items']), before + 1)

    def test_only_files_directly_in_the_folder_count_as_inside(self):
        from app.routes.api_convert import inside
        self.assertTrue(inside('C:/a/outputs/x.txt', 'C:/a/outputs'))
        self.assertFalse(inside('C:/a/outputs-other/x.txt', 'C:/a/outputs'))
        self.assertTrue(callable(api_common.start_job))


if __name__ == '__main__':
    unittest.main()
