import http.server
import os
import stat
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import docx
import pymupdf
from PIL import Image
from pptx import Presentation

from app.routes.api_common import output_name
from app.services import anki_source, office, pdf_agent_tools, pdf_ai, speech
from app.services.compressor import PdfCompressor, VideoCompressor
from app.services.document import DocumentConverter
from app.services.ffmpeg import probe
from app.services.image import ImageConverter
from app.services.llm import PART_CHARS, LLMService, text_parts
from app.services.office_text import readable_images
from app.services.ocr import OCRService
from app.services.pdf_editor import apply_ops
from app.services.saved_files import keep_copy
from app.services.video import VideoConverter
from app.utils.slots import JobSlots
from tests.test_anki import AppCase
from tests.test_conversions import ffmpeg


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def convert(self, converter, source, target, options=None):
        output = self.folder / f'{Path(source).stem}_out.{target}'
        converter.convert(str(self.folder / source), str(output), target, options or {})
        return output, {note['code']: note['count'] for note in converter.notes}


class PicturesTest(FolderCase):
    def test_animation_keeps_every_frame_and_its_time(self):
        frames = [Image.new('RGB', (40, 30), (number * 20, 50, 90)) for number in range(5)]
        times = [50, 100, 150, 200, 250]
        frames[0].save(self.folder / 'a.gif', save_all=True, append_images=frames[1:], duration=times, loop=0)
        output, notes = self.convert(ImageConverter(), 'a.gif', 'webp')
        with Image.open(output) as image:
            found = []
            for number in range(image.n_frames):
                image.seek(number)
                image.load()
                found.append(image.info['duration'])
        self.assertEqual((found, notes), (times, {}))
        self.assertEqual(self.convert(ImageConverter(), 'a.gif', 'png')[1], {'note_frames': 4})

    def test_scan_keeps_every_page(self):
        pages = [Image.new('RGB', (60, 90), color) for color in ('red', 'green', 'blue')]
        pages[0].save(self.folder / 'p.tiff', save_all=True, append_images=pages[1:])
        output, notes = self.convert(ImageConverter(), 'p.tiff', 'pdf')
        with pymupdf.open(output) as document:
            self.assertEqual((len(document), notes), (3, {}))
        output, notes = self.convert(ImageConverter(), 'p.tiff', 'tiff')
        with Image.open(output) as image:
            self.assertEqual((image.n_frames, notes), (3, {}))
        self.assertEqual(self.convert(ImageConverter(), 'p.tiff', 'jpg')[1], {'note_pages': 2})

    def test_photo_keeps_its_date_and_camera(self):
        details = Image.Exif()
        details[271], details[306], details[274] = 'Camera', '2026:01:02 03:04:05', 6
        Image.new('RGB', (60, 40), 'red').save(self.folder / 'e.jpg', exif=details)
        output, notes = self.convert(ImageConverter(), 'e.jpg', 'webp')
        with Image.open(output) as image:
            found = image.getexif()
            self.assertEqual((found[271], found[306], image.size, notes), ('Camera', '2026:01:02 03:04:05', (40, 60), {}))
            self.assertIn(found.get(274, 1), (0, 1))
        self.assertEqual(self.convert(ImageConverter(), 'e.jpg', 'bmp')[1], {'note_metadata': 1})


class TracksTest(FolderCase):
    def test_video_keeps_sound_tracks_and_subtitles(self):
        subtitles = self.folder / 's.srt'
        subtitles.write_text('1\n00:00:00,100 --> 00:00:00,900\nHello\n', encoding='utf-8')
        ffmpeg('-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=10:duration=1', '-f', 'lavfi', '-i', 'sine=duration=1',
               '-f', 'lavfi', '-i', 'sine=frequency=880:duration=1', '-i', str(subtitles), '-map', '0', '-map', '1', '-map', '2',
               '-map', '3', '-c:v', 'libx264', '-c:a', 'aac', '-c:s', 'srt', str(self.folder / 'v.mkv'))
        output, notes = self.convert(VideoConverter(), 'v.mkv', 'mp4')
        found = probe(str(output))
        self.assertEqual((len(found['audios']), len(found['subtitles']), notes), (2, 1, {}))
        self.assertEqual(self.convert(VideoConverter(), 'v.mkv', 'mp3')[1].get('note_audio_tracks'), 1)

    def test_a_smaller_film_keeps_its_subtitles(self):
        for name, lines in (('short', 1), ('long', 4000)):
            (self.folder / f'{name}.srt').write_text(''.join(
                f'{line + 1}\n00:00:00,{100 + line % 800} --> 00:00:01,900\n{line:09d} zażółć gęślą jaźń\n\n' for line in range(lines)), encoding='utf-8')
        for extension, codec in (('mkv', 'srt'), ('mp4', 'mov_text')):
            for subtitles, kept, notes in (('short', 1, []), ('long', 0, ['note_subtitles_big'])):
                source, target = self.folder / f'{subtitles}.{extension}', self.folder / f'{subtitles}_small.{extension}'
                ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=25:duration=2', '-i', str(self.folder / f'{subtitles}.srt'), '-map', '0', '-map', '1',
                       '-c:v', 'libx264', '-crf', '4', '-c:s', codec, '-metadata:s:s:0', 'language=pol', str(source))
                with self.subTest(extension=extension, subtitles=subtitles):
                    compressor = VideoCompressor()
                    compressor.compress(str(source), str(target), 0.5)
                    self.assertEqual(len(probe(str(target))['subtitles']), kept)
                    self.assertEqual([note['code'] for note in compressor.notes], notes)
                    self.assertLessEqual(target.stat().st_size, 0.5 * 1024 * 1024)


class DocumentPicturesTest(FolderCase):
    def setUp(self):
        super().setUp()
        Image.new('RGB', (300, 90), 'orange').save(self.folder / 'i.png')
        patch = mock.patch.object(office, 'engine_for', return_value=None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_word_pictures(self):
        document = docx.Document()
        document.add_paragraph('Text')
        document.add_picture(str(self.folder / 'i.png'), width=2000000)
        document.save(self.folder / 'w.docx')
        output, notes = self.convert(DocumentConverter(), 'w.docx', 'epub')
        with zipfile.ZipFile(output) as book:
            self.assertTrue([name for name in book.namelist() if '/images/' in name])
        self.assertNotIn('note_images', notes)
        self.assertEqual(self.convert(DocumentConverter(), 'w.docx', 'md')[1]['note_images'], 1)

    def test_slide_pictures(self):
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[5])
        slide.shapes.title.text = 'Slide'
        slide.shapes.add_picture(str(self.folder / 'i.png'), 0, 2000000, 3000000)
        slides.save(self.folder / 's.pptx')
        output, _notes = self.convert(DocumentConverter(), 's.pptx', 'docx')
        self.assertEqual(len(docx.Document(output).inline_shapes), 1)

    def test_pictures_browsers_cannot_show_become_png(self):
        for kind in ('bmp', 'tiff'):
            with Image.open(self.folder / 'i.png') as picture:
                picture.convert('RGB').save(self.folder / f'i.{kind}')
            document = docx.Document()
            document.add_paragraph('Text')
            document.add_picture(str(self.folder / f'i.{kind}'), width=2000000)
            document.save(self.folder / 'b.docx')
            with self.subTest(kind):
                output, notes = self.convert(DocumentConverter(), 'b.docx', 'epub')
                with zipfile.ZipFile(output) as book:
                    self.assertTrue([name for name in book.namelist() if name.endswith('images/1.png')])
                    self.assertFalse(any(b'data:image' in book.read(name) for name in book.namelist()))
                self.assertFalse(notes)

    def test_unreadable_pictures_are_left_out_and_counted(self):
        body, skipped = readable_images('<p>A<img alt="" src="data:image/x-emf;base64,AAAA"/>B</p><img src="data:image/png;base64,AAAA">')
        self.assertEqual((body, skipped), ('<p>AB</p><img src="data:image/png;base64,AAAA">', 1))


class CoveredTextTest(unittest.TestCase):
    def covered(self, **extra):
        document = pymupdf.open()
        self.addCleanup(document.close)
        document.new_page().insert_text((72, 100), 'SECRET 12345')
        apply_ops(document, [{'type': 'whiteout', 'page': 0, 'rect': [60, 80, 300, 110], **extra}])
        pixel = document[0].get_pixmap().pixel(80, 95)
        return document[0].get_text().strip(), pixel

    def test_text_is_removed_only_when_asked(self):
        self.assertEqual(self.covered()[0], 'SECRET 12345')
        self.assertEqual(self.covered(erase=True), ('', (255, 255, 255)))


class ModelTextTest(unittest.TestCase):
    def test_long_text_goes_in_parts(self):
        text = '\n\n'.join(f'{number} ' + 'word ' * 300 for number in range(12))
        parts = [part for _, part in text_parts(text)]
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(part) <= PART_CHARS for part in parts))
        self.assertEqual('\n\n'.join(parts), text)
        self.assertEqual(''.join(part for _, part in text_parts('x' * (PART_CHARS * 2 + 5))), 'x' * (PART_CHARS * 2 + 5))

    def test_a_long_page_is_not_cut_inside_a_word(self):
        for gap in ('\n', ' '):
            text = gap.join(f'word{number}' for number in range(2500))
            service = LLMService()
            with mock.patch.object(service, '_send_request', side_effect=lambda payload: {'output': [{'type': 'message', 'content': payload['input']}]}) as sent:
                self.assertEqual(service.correct_text(text), text)
            self.assertGreater(sent.call_count, 2)

    def test_failed_part_leaves_the_original(self):
        service = LLMService()
        with mock.patch.object(service, '_send_request', side_effect=[{'output': [{'type': 'message', 'content': 'a'}]}, OSError('off')]):
            self.assertIsNone(service.correct_text('x' * (PART_CHARS + 5)))

    def test_html_from_the_model_cannot_run_code(self):
        page = '<h1 onclick="a()">T</h1><img src=x onerror="a()"><a href="javascript:a()">l</a><a href="https://example.com">k</a><script>a()'
        safe = OCRService._safe_fragment(page)
        self.assertNotIn('a()', safe)
        self.assertIn('<a href="https://example.com">k</a>', safe)

    def test_html_without_the_model_is_plain_and_reported(self):
        service = OCRService()
        with mock.patch.object(service.llm, 'correct_text', side_effect=[None, '```html\n<h1>Title</h1>\n```']):
            pages = service._correct_pages(['a < b\n\nc', 'Title'], 'html', 0, 100)
        self.assertEqual((pages, service.correction_failures), (['<p>a &lt; b</p><p>c</p>', '<h1>Title</h1>'], 1))


class QueueTest(unittest.TestCase):
    def test_a_failed_check_frees_its_place(self):
        slots = JobSlots(1)
        with self.assertRaises(ZeroDivisionError):
            slots.enter(lambda: 1 / 0)
        self.assertTrue(slots.enter())
        self.assertFalse(slots.queue)

    def test_places_move_up_in_order(self):
        slots, order, places = JobSlots(1), [], {'b': [], 'c': []}
        slots.enter()

        def work(name):
            slots.enter(on_position=places[name].append)
            order.append(name)
            slots.leave()

        threads = []
        for name in 'bc':
            threads.append(threading.Thread(target=work, args=(name,)))
            threads[-1].start()
            while len(slots.queue) < len(threads):
                time.sleep(0.01)
        time.sleep(0.05)
        slots.leave()
        for thread in threads:
            thread.join(3)
        self.assertEqual((order, places['b'], places['c'][0], slots.running), (['b', 'c'], [1], 2, 0))


class SlowFile(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Disposition', 'attachment; filename="big.mp3"')
        self.end_headers()
        try:
            for _ in range(200):
                self.wfile.write(b'x' * 1024)
                self.wfile.flush()
                time.sleep(0.05)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class LinkCancelTest(AppCase):
    def test_cancelled_link_stops_and_leaves_no_file(self):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), SlowFile)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        uploads = self.client.application.config['UPLOAD_FOLDER']
        before = set(os.listdir(uploads))
        answers = []
        other = self.app.test_client()

        def fetch():
            answers.append(self.client.post('/api/upload-url', json={'url': f'http://127.0.0.1:{server.server_port}/big', 'request_id': 'one'}))

        with mock.patch.dict(os.environ, OMNICONV_ALLOW_PRIVATE_URLS='1'):
            thread = threading.Thread(target=fetch)
            thread.start()
            stopped = False
            for _ in range(60):
                stopped = other.post('/api/upload-url/cancel', json={'request_id': 'one'}).get_json()['data']['cancelled']
                if stopped:
                    break
                time.sleep(0.05)
            thread.join(5)
        self.assertTrue(stopped)
        self.assertEqual((answers[0].status_code, answers[0].get_json()['error']['code']), (409, 'err_cancelled'))
        self.assertEqual(set(os.listdir(uploads)), before)


class NamesTest(unittest.TestCase):
    def test_conversion_keeps_the_original_name(self):
        self.assertEqual(output_name('/x/skan_20240101_2.jpg', 'convert', 'skan_20240101.png'), 'skan_20240101.jpg')
        self.assertEqual(output_name('/x/film_0d81b948.mp4', 'pdf', 'film.mp4'), 'film_0d81b948.mp4')


class SmallThingsTest(FolderCase):
    def test_subtitle_time_is_rounded_to_the_next_second(self):
        self.assertEqual(speech.clock(5.9996, ','), '00:00:06,000')
        self.assertEqual(speech.clock(59.9999, ','), '00:01:00,000')
        self.assertEqual(speech.clock(5.25, ','), '00:00:05,250')
        self.assertEqual(speech.clock(3725.9), '01:02:05')

    def test_equal_cells_of_a_word_table_stay(self):
        document = docx.Document()
        table = document.add_table(2, 3)
        for cell, text in zip(table.rows[0].cells, ('Kraków', '5', '5'), strict=True):
            cell.text = text
        table.cell(1, 0).merge(table.cell(1, 1)).text = 'Razem'
        table.cell(1, 2).text = '10'
        document.save(self.folder / 'table.docx')
        text = anki_source.read_docx(self.folder / 'table.docx')['segments'][0]['text']
        self.assertEqual(text.splitlines(), ['Kraków | 5 | 5', 'Razem | 10'])

    def test_a_copy_of_a_read_only_file_can_be_deleted(self):
        source, target = self.folder / 'source.txt', self.folder / 'copy.txt'
        source.write_text('text')
        source.chmod(stat.S_IREAD)
        self.addCleanup(source.chmod, stat.S_IWRITE)
        keep_copy(source, target)
        target.unlink()
        self.assertEqual((source.read_text(), os.access(source, os.W_OK)), ('text', False))

    def small_pdf(self):
        path = self.folder / 'small.pdf'
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 72), 'Hello', color=(1, 0, 0), fontsize=40)
            doc.set_metadata({'author': 'Secret Author', 'title': 'Secret'})
            doc.save(path, garbage=4, deflate=True, use_objstms=1)
        return path

    def compress(self, **options):
        target, compressor = self.folder / 'out.pdf', PdfCompressor()
        compressor.compress(str(self.small_pdf()), str(target), 1, {'mode': 'lossless', **options})
        return target, compressor.info

    def test_metadata_is_removed_even_when_the_file_does_not_get_smaller(self):
        with mock.patch.object(PdfCompressor, 'find_ghostscript', return_value=None):
            target, info = self.compress(strip_metadata=True)
        with pymupdf.open(target) as doc:
            self.assertFalse(doc.metadata['author'] or doc.metadata['title'])
        self.assertFalse(info['kept_original'])

    def test_grey_is_grey_even_when_the_file_does_not_get_smaller(self):
        with mock.patch.object(PdfCompressor, 'find_ghostscript', return_value=None):
            for options in ({}, {'mode': 'target'}):
                target, _info = self.compress(grayscale=True, **options)
                with pymupdf.open(target) as doc:
                    self.assertTrue(self.is_grey(doc[0].get_pixmap()))

    @staticmethod
    def is_grey(pixels):
        return pixels.samples[0::3] == pixels.samples[1::3] == pixels.samples[2::3]

    def test_a_long_text_is_not_cut_by_the_helper(self):
        text = '\n\n'.join(f'Akapit {number}. ' + 'słowo ' * 200 for number in range(12))
        with mock.patch.object(pdf_ai, 'ask', side_effect=lambda _prompt, part: part.upper()) as ask:
            for work in (lambda: pdf_ai.rewrite(text, 'fix'), lambda: pdf_ai.rewrite(text, 'translate', 'English'), lambda: pdf_ai.fix_text(text, 'Polish')):
                self.assertEqual(work().split(), text.upper().split())
        self.assertGreater(ask.call_count, 3)
        with self.assertRaises(pdf_agent_tools.ToolError):
            pdf_agent_tools.as_text({'text': text}, 'text')


if __name__ == '__main__':
    unittest.main()
