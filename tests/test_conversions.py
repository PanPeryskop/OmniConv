import json
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import warnings
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import openpyxl
from docx import Document
from PIL import Image
from pptx import Presentation

from app.services import anki_bold, formats, markdown_doc, office
from app.services.ffmpeg import NO_WINDOW, ffmpeg_path, probe
from tests.test_anki import AppCase

AUDIO_ARGS = {'alac': ['-c:a', 'alac', '-f', 'ipod'], 'dts': ['-c:a', 'dca', '-strict', '-2'], 'tta': [], 'wma': []}
VIDEO_ARGS = {
    'webm': ['-c:v', 'libvpx-vp9', '-deadline', 'realtime'],
    '3gp': ['-c:v', 'libx264', '-c:a', 'aac'],
    'mpg': ['-r', '25'], 'mpeg': ['-r', '25'], 'vob': ['-r', '25'],
    'mts': ['-c:v', 'libx264', '-c:a', 'ac3', '-f', 'mpegts'],
    'flv': ['-c:v', 'libx264', '-c:a', 'aac'],
}
NO_ENCODER = {'ape', 'doc', 'ppt', 'xls', 'ods', 'odp', 'odt'}
MARKDOWN = '# Tytuł\n\nZażółć **gęślą** jaźń.\n\n- raz\n- dwa\n\n| A | B |\n|---|---|\n| 1 | 2 |\n'


def ffmpeg(*args):
    subprocess.run([ffmpeg_path(), '-y', '-v', 'error', *args], check=True, creationflags=NO_WINDOW,
                   stdin=subprocess.DEVNULL, capture_output=True)


def make_audio(path, extension):
    ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=440:duration=1:sample_rate=44100', '-ac', '2',
           *AUDIO_ARGS.get(extension, []), str(path))


def make_video(path, extension):
    ffmpeg('-f', 'lavfi', '-i', 'testsrc=duration=1:size=176x144:rate=25', '-f', 'lavfi', '-i', 'sine=duration=1:sample_rate=44100',
           '-pix_fmt', 'yuv420p', *VIDEO_ARGS.get(extension, []), str(path))


def make_image(path, extension):
    if extension == 'psd':
        from tests.test_drawings import layered
        layered(Path(path))
        return
    from pillow_heif import register_heif_opener
    register_heif_opener()
    image = Image.new('RGB', (80, 40), (200, 30, 30))
    names = {'jpg': 'JPEG', 'jpeg': 'JPEG', 'tif': 'TIFF', 'heic': 'HEIF', 'heif': 'HEIF'}
    image.save(path, names.get(extension, extension.upper()))


def make_pdf(path, extension=None):
    import pymupdf
    picture = io.BytesIO()
    Image.new('RGB', (30, 30), (0, 90, 200)).save(picture, 'PNG')
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), 'Hello table')
        for row in range(3):
            for column in range(2):
                page.draw_rect(pymupdf.Rect(72 + column * 100, 100 + row * 20, 172 + column * 100, 120 + row * 20))
                page.insert_text((76 + column * 100, 114 + row * 20), '=1+1' if (row, column) == (1, 1) else f'c{row}{column}')
        page.insert_image(pymupdf.Rect(72, 200, 102, 230), stream=picture.getvalue())
        doc.save(path)


def make_markdown(path, extension=None):
    Path(path).write_text(MARKDOWN, encoding='utf-8')


def make_word(path, extension=None):
    document = Document()
    document.add_heading('Tytuł', 1)
    document.add_paragraph('Zażółć gęślą jaźń')
    document.save(path)


def make_slides(path, extension=None):
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[5]).shapes.title.text = 'Zażółć'
    deck.save(path)


def make_book(path, extension=None):
    markdown_doc.write_epub(MARKDOWN, str(path), 'Tytuł')


def make_sheet(path, extension=None):
    if extension != 'xlsx':
        Path(path).write_text('Imię;Kwota\nŻółć;1,5\n'.replace(';', '\t' if extension == 'tsv' else ';'), encoding='utf-8')
        return
    book = openpyxl.Workbook()
    book.active.append(['Zażółć', 1.5])
    book.save(path)


def make_page(path, _extension=None):
    Path(path).write_text('<html><head><title>Strona</title></head><body><h1>Zażółć</h1><p>Tekst strony.</p></body></html>', encoding='utf-8')


def make_text(path, _extension=None):
    Path(path).write_text('Zażółć gęślą jaźń.\n', encoding='cp1250')


def make_open(path, _extension=None):
    Path(path).write_bytes(rb'{\rtf1\ansi\ansicpg1250 Za\'bf\'f3\'b3\'e6\par}')


def make_notebook(path, _extension=None):
    cells = [{'cell_type': 'markdown', 'source': '# Zażółć'}, {'cell_type': 'code', 'source': 'print(1)', 'outputs': [{'output_type': 'stream', 'text': '1'}]}]
    Path(path).write_text(json.dumps({'nbformat': 4, 'metadata': {}, 'cells': cells}), encoding='utf-8')


def make_drawing(path, _extension=None):
    Path(path).write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"><rect width="9" height="9"/></svg>', encoding='utf-8')


MAKERS = {
    'drawing': make_drawing,
    'notebook': make_notebook,
    'text': make_text,
    'open': make_open,
    'page': make_page,
    'sheet': make_sheet,
    'word': make_word, 'slides': make_slides, 'ebook': make_book,
    'audio': make_audio, 'video': make_video, 'image': make_image, 'pdf': make_pdf, 'markdown': make_markdown,
}


class ConversionCase(AppCase):
    @classmethod
    def setUpClass(cls):
        warnings.filterwarnings('ignore')
        super().setUpClass()
        cls.samples = Path(tempfile.mkdtemp(prefix='conversions_'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.samples, ignore_errors=True)
        super().tearDownClass()

    def upload(self, path, name=None):
        with open(path, 'rb') as handle:
            response = self.client.post('/api/upload', data={'file': (handle, name or os.path.basename(path))})
        body = response.get_json()
        self.assertTrue(body['success'], body)
        return body['data']

    def wait(self, job_id, seconds=90):
        deadline = time.time() + seconds
        while time.time() < deadline:
            data = self.client.get(f'/api/status/{job_id}').get_json()['data']
            if data['status'] in ('completed', 'failed', 'cancelled'):
                return data
            time.sleep(0.05)
        self.fail('The job did not finish')

    def convert(self, file_id, output_format, options=None):
        body = self.client.post('/api/convert', json={'file_id': file_id, 'output_format': output_format, 'options': options or {}}).get_json()
        self.assertTrue(body['success'], body)
        return body['data']['job_id']

    def result(self, job_id):
        response = self.client.get(f'/api/download/{job_id}')
        self.assertEqual(response.status_code, 200)
        data = response.data
        response.close()
        return data


class OfferedConversionsTest(ConversionCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(office, 'engine_for', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_pairs(self, pairs):
        jobs = [(source, target, self.convert(file_id, target)) for source, file_id, target in pairs]
        for source, target, job_id in jobs:
            with self.subTest(source=source, target=target):
                status = self.wait(job_id)
                self.assertEqual(status['status'], 'completed', status)
                self.assertGreater(status['output_size'], 0)

    def prepare(self, group, extensions):
        paths = [(extension, self.samples / f'{group}_{extension}.{extension}') for extension in extensions]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda item: MAKERS[group](item[1], item[0]), paths))
        return paths

    def test_every_input_converts_to_its_default_format(self):
        for group, inputs in formats.INPUTS.items():
            pairs = []
            for extension, path in self.prepare(group, [e for e in inputs if e not in NO_ENCODER]):
                uploaded = self.upload(path)
                self.assertEqual(uploaded['group'], group)
                pairs.append((extension, uploaded['file_id'], uploaded['default_format']))
            self.run_pairs(pairs)

    def test_every_offered_output_works(self):
        for group, source in (('audio', 'flac'), ('video', 'mp4'), ('image', 'png'), ('pdf', 'pdf'), ('markdown', 'md'), ('word', 'docx'), ('slides', 'pptx'), ('ebook', 'epub'), ('sheet', 'xlsx'), ('page', 'html'), ('text', 'txt'), ('open', 'rtf'), ('notebook', 'ipynb'), ('drawing', 'svg')):
            uploaded = self.upload(self.prepare(group, [source])[0][1])
            targets = [target for target in uploaded['output_formats'] if not formats.split_target(target)[0] and target != formats.TRANSLATE]
            self.assertEqual(set(targets) | set(formats.OUTPUTS[group]), set(formats.OUTPUTS[group]))
            self.run_pairs([(source, uploaded['file_id'], target) for target in targets])

    def test_old_format_names_still_work(self):
        path = self.samples / 'alias.png'
        make_image(path, 'png')
        self.run_pairs([('png', self.upload(path)['file_id'], 'jpeg')])


class ConversionDetailsTest(ConversionCase):
    def test_phone_photo_keeps_its_rotation(self):
        path = self.samples / 'phone.jpg'
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB', (400, 200), (10, 120, 10)).save(path, exif=exif)
        job = self.convert(self.upload(path)['file_id'], 'png')
        self.wait(job)
        self.assertEqual(Image.open(io.BytesIO(self.result(job))).size, (200, 400))

    def test_icon_has_all_sizes(self):
        path = self.samples / 'icon.png'
        Image.new('RGBA', (600, 300), (10, 120, 10, 128)).save(path)
        job = self.convert(self.upload(path)['file_id'], 'ico')
        self.wait(job)
        icon = Image.open(io.BytesIO(self.result(job)))
        self.assertEqual(icon.info['sizes'], {(n, n) for n in (16, 24, 32, 48, 64, 128, 256)})

    def test_matching_streams_are_copied(self):
        path = self.samples / 'copy.mp4'
        make_video(path, 'mp4')
        file_id = self.upload(path)['file_id']
        before = probe(str(path))
        job = self.convert(file_id, 'mkv')
        self.wait(job)
        target = self.samples / 'copy_out.mkv'
        target.write_bytes(self.result(job))
        self.assertEqual(probe(str(target))['video']['codec'], before['video']['codec'])
        trimmed = self.convert(file_id, 'mp4', {'start': 0.2, 'end': 0.7, 'width': 88})
        self.wait(trimmed)
        target = self.samples / 'trim.mp4'
        target.write_bytes(self.result(trimmed))
        info = probe(str(target))
        self.assertEqual(info['video']['width'], 88)
        self.assertLess(info['duration'], 0.8)

    def test_unsafe_options_are_refused(self):
        path = self.samples / 'limits.mp4'
        make_video(path, 'mp4')
        file_id = self.upload(path)['file_id']
        for options in ({'width': 10 ** 9}, {'fps': 100000}, {'fps': 'x;'}, {'preset': 'evil'}):
            self.assertEqual(self.wait(self.convert(file_id, 'mp4', options))['status'], 'failed', options)

    def test_silent_video_gives_a_clear_error(self):
        path = self.samples / 'silent.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc=duration=1:size=64x64:rate=10', '-pix_fmt', 'yuv420p', str(path))
        status = self.wait(self.convert(self.upload(path)['file_id'], 'mp3'))
        self.assertEqual((status['status'], status['error_code']), ('failed', 'err_no_audio'))

    def test_cancel_stops_a_long_conversion(self):
        path = self.samples / 'long.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=duration=60:size=1280x720:rate=30', '-c:v', 'libx264', '-preset', 'ultrafast', str(path))
        job = self.convert(self.upload(path)['file_id'], 'webm', {'preset': 'slow'})
        time.sleep(1)
        started = time.time()
        self.client.post(f'/api/cancel/{job}')
        self.assertEqual(self.wait(job, 20)['status'], 'cancelled')
        self.assertLess(time.time() - started, 10)
        path = Path(self.app.config['OUTPUT_FOLDER']) / 'long.webm'
        while path.exists() and time.time() - started < 15:
            time.sleep(0.2)
        self.assertFalse(path.exists())

    def test_spreadsheets_have_no_formulas_and_no_empty_results(self):
        import openpyxl
        path = self.samples / 'table.pdf'
        make_pdf(path)
        file_id = self.upload(path)['file_id']
        job = self.convert(file_id, 'xlsx')
        self.wait(job)
        cells = [cell for row in openpyxl.load_workbook(io.BytesIO(self.result(job))).active.iter_rows() for cell in row]
        self.assertEqual([(cell.value, cell.data_type) for cell in cells if cell.value == '=1+1'], [('=1+1', 's')])
        job = self.convert(file_id, 'csv')
        self.wait(job)
        data = self.result(job)
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b"'=1+1", data)
        import pymupdf
        plain = self.samples / 'plain.pdf'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72, 72), 'no tables')
            doc.save(plain)
        status = self.wait(self.convert(self.upload(plain)['file_id'], 'csv'))
        self.assertEqual(status['error_code'], 'err_pdf_no_tables')

    def grey_ramp(self):
        path = self.samples / 'ramp16.png'
        image = Image.new('I;16', (64, 64))
        image.putdata([column * 1000 for column in range(64)] * 64)
        image.save(path)
        return path

    def assert_ramp(self, picture, name):
        values = [picture.convert('RGB').resize((64, 64)).getpixel((column, 32))[0] for column in (4, 32, 60)]
        for value, expected in zip(values, (16, 125, 233)):
            self.assertAlmostEqual(value, expected, delta=12, msg=name)

    def test_sixteen_bit_images_keep_their_greys(self):
        from app.services.ocr import OCRService
        path = self.grey_ramp()
        file_id = self.upload(path)['file_id']
        for output_format in ('jpg', 'webp', 'gif', 'bmp', 'ico'):
            job = self.convert(file_id, output_format)
            self.wait(job)
            self.assert_ramp(Image.open(io.BytesIO(self.result(job))), output_format)
        job = self.convert(file_id, 'tiff')
        self.wait(job)
        self.assertEqual(Image.open(io.BytesIO(self.result(job))).getpixel((60, 5)), 60000)
        self.assert_ramp(OCRService._padded_image(str(path)).crop((0, 0, 64, 64)), 'ocr')

    def test_low_rate_recordings_become_ogg(self):
        for rate, channels in ((8000, 1), (22050, 2), (44100, 1)):
            path = self.samples / f'voice{rate}.wav'
            ffmpeg('-f', 'lavfi', '-i', f'sine=duration=1:sample_rate={rate}', '-ac', str(channels), str(path))
            file_id = self.upload(path)['file_id']
            for options in ({}, {'bitrate': '320k'}):
                status = self.wait(self.convert(file_id, 'ogg', options))
                self.assertEqual(status['status'], 'completed', (rate, channels, options, status))

    def test_start_after_the_end_is_refused(self):
        path = self.samples / 'short.mp4'
        make_video(path, 'mp4')
        status = self.wait(self.convert(self.upload(path)['file_id'], 'mp4', {'start': 50}))
        self.assertEqual(status['status'], 'failed')

    def test_one_broken_image_does_not_stop_the_others(self):
        import pymupdf
        path = self.samples / 'images.pdf'
        with pymupdf.open() as doc:
            page = doc.new_page()
            for index, colour in enumerate(((255, 0, 0), (0, 255, 0))):
                picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
                picture.set_rect(picture.irect, colour)
                page.insert_image(pymupdf.Rect(10, 10 + 100 * index, 60, 60 + 100 * index), pixmap=picture)
            xref = page.get_images()[0][0]
            doc.update_stream(xref, b'rubbish', compress=False)
            doc.xref_set_key(xref, 'Filter', '/JPXDecode')
            doc.save(path)
        job = self.convert(self.upload(path)['file_id'], 'images')
        self.assertEqual(self.wait(job)['status'], 'completed')
        self.assertEqual(len(zipfile.ZipFile(io.BytesIO(self.result(job))).namelist()), 1)

    def test_markdown_lists_survive_the_conversion(self):
        from docx import Document
        from app.services import markdown_doc
        text = 'Wstep:\n- a\n- b\n  - c\n\n1. x\n2. y\n\nkoniec\n\n1. z\n\n   dalej\n2. $a_1*b*c\\,d$\n'
        body = markdown_doc.render(text)
        self.assertEqual(body.count('<li>'), 7)
        self.assertEqual(body.count('<ul>'), 2)
        self.assertIn('$a_1*b*c\\,d$', body)
        self.assertIn('- z', markdown_doc.plain_text(text))
        path = self.samples / 'lists.docx'
        markdown_doc.write_docx(text, str(path))
        document = Document(str(path))
        numbers = {}
        for paragraph in document.paragraphs:
            properties = paragraph._p.pPr
            if properties is not None and properties.numPr is not None:
                numbers[paragraph.text] = properties.numPr.numId.val
        self.assertEqual(numbers['x'], numbers['y'])
        self.assertNotEqual(numbers['x'], numbers['z'])
        self.assertIn('dalej', [paragraph.text for paragraph in document.paragraphs])

    def test_spaces_between_formatted_words_stay(self):
        source = self.samples / 'spaces.docx'
        document = Document()
        paragraph = document.add_paragraph()
        for text, bold in (('Jan', True), (' ', False), ('Kowalski', False), (' ma ', False), ('10', True), (' ', False), ('zł', False)):
            run = paragraph.add_run(text)
            run.bold, run.italic = bold, text == 'Kowalski'
        document.save(source)
        job = self.convert(self.upload(source)['file_id'], 'txt')
        self.assertEqual(self.wait(job)['status'], 'completed')
        self.assertEqual(self.result(job).decode().strip(), 'Jan Kowalski ma 10 zł')
        self.assertEqual(markdown_doc.plain_text('| a | **b** *c* |\n|--|--|\n| 1 | 2 |\n'), 'a\tb c\n1\t2\n')
        self.assertEqual(markdown_doc.plain_text('- **a** *b*\n- c\n\n**x**\n*y*  \nz\n\n```\nkod  x\n  y\n```\n'), '- a b\n- c\n\nx y\nz\n\nkod  x\n  y\n')
        self.assertEqual(markdown_doc.as_text('<ul> <li> <p>a</p> </li> <li><b>b</b> <i>c</i> </li> </ul> <p> x <b>y</b> </p>'), '- a\n\n- b c\n\nx y\n')
        self.assertEqual(anki_bold.phrases(markdown_doc.outline('Pisze **Jan** **Kowalski** dzisiaj')['lines'])[0]['text'], 'Jan Kowalski')

    def test_a_web_page_named_pdf_is_named_in_the_editor_and_tools(self):
        fake = self.samples / 'invoice.pdf'
        fake.write_text('<!DOCTYPE html><html><body><h1>Log in</h1></body></html>', encoding='utf-8')
        file_id = self.upload(fake)['file_id']
        for path in ('/api/pdf/info', '/api/pdf/edit/pages', '/api/pdf/edit/page'):
            with self.subTest(path=path):
                response = self.client.post(path, json={'file_id': file_id})
                self.assertEqual((response.status_code, response.get_json()['error']['code']), (400, 'err_pdf_not_pdf'))
        response = self.client.post('/api/pdf/process', json={'file_id': file_id, 'tool': 'compress'})
        self.assertEqual(response.get_json()['error']['code'], 'err_pdf_not_pdf')
        self.assertEqual(self.wait(self.convert(file_id, 'txt'))['error_code'], 'err_pdf_not_pdf')

    def picture_pdf(self, name, image, options=None, **saving):
        import pymupdf
        source = self.samples / name
        image.save(source, **saving)
        job = self.convert(self.upload(source)['file_id'], 'pdf', options)
        self.assertEqual(self.wait(job)['status'], 'completed')
        pages = []
        with pymupdf.open('pdf', self.result(job)) as doc:
            for page in doc:
                info = page.get_image_info(xrefs=True)[0]
                shot = page.get_pixmap(dpi=72)
                pages.append({
                    'size': tuple(round(side) for side in page.rect[2:]), 'box': pymupdf.Rect(info['bbox']), 'pixels': (info['width'], info['height']),
                    'color': lambda x, y, shot=shot: shot.pixel(x, y), 'stream': doc.xref_stream_raw(info['xref']), 'kind': doc.xref_get_key(info['xref'], 'Filter')[1],
                })
        return source, pages

    def test_a_photo_becomes_an_a4_page_with_every_pixel(self):
        photo = Image.effect_noise((1600, 1200), 40).convert('RGB')
        photo.paste((220, 0, 0), (0, 0, 800, 600))
        exif = Image.Exif()
        exif[0x0112], exif[0x010F] = 6, 'Secret camera'
        source, pages = self.picture_pdf('photo.jpg', photo, exif=exif, quality=90)
        self.assertEqual((pages[0]['size'], pages[0]['pixels']), ((595, 842), (1600, 1200)))
        self.assertNotIn(b'Secret camera', pages[0]['stream'])
        self.assertEqual(list(Image.open(io.BytesIO(pages[0]['stream'])).getdata()), list(Image.open(source).getdata()))
        self.assertGreater(pages[0]['color'](500, 200)[0], 200)
        self.assertLess(pages[0]['color'](500, 200)[1], 40)
        self.assertTrue(pages[0]['box'].x0 >= -1 and pages[0]['box'].y1 <= 843)

    def test_other_pictures_fit_their_page(self):
        clear = Image.new('RGBA', (1000, 500), (0, 0, 200, 255))
        clear.paste((0, 0, 0, 0), (500, 0, 1000, 500))
        _, pages = self.picture_pdf('clear.png', clear)
        self.assertEqual((pages[0]['size'], pages[0]['kind']), ((842, 595), '/FlateDecode'))
        self.assertEqual(pages[0]['color'](600, 297), (255, 255, 255))
        self.assertEqual(pages[0]['color'](200, 297), (0, 0, 200))
        _, pages = self.picture_pdf('icon.png', Image.new('RGB', (96, 96), (0, 90, 0)))
        self.assertAlmostEqual(pages[0]['box'].width, 72, delta=0.1)
        _, pages = self.picture_pdf('long.png', Image.new('RGB', (300, 3000), (0, 90, 0)))
        self.assertEqual(pages[0]['size'], (595, 5950))
        scans = [Image.new('RGB', size, (0, 90, 0)) for size in ((620, 877), (877, 620))]
        _, pages = self.picture_pdf('scans.tiff', scans[0], save_all=True, append_images=scans[1:])
        self.assertEqual([page['size'] for page in pages], [(595, 842), (842, 595)])
        _, pages = self.picture_pdf('smaller.jpg', Image.new('RGB', (1600, 1200), (0, 90, 0)), {'max_dimension': 800})
        self.assertEqual(pages[0]['pixels'], (800, 600))

    def test_big_embedded_pictures_do_not_slow_the_text_down(self):
        data = 'A+/b' * 100 + '=='
        text = (
            f'# T ![x](data:image/png;base64,{data})\n\n| a | ![y](data:image/jpeg;base64,{data} "t\\"t") |\n|--|--|\n| b | `data:image/png;base64,{data}` |\n\n'
            f'<data:image/png;base64,{data}> ![s](data:image/svg+xml;base64,{data}) ![r][q]\n\n[q]: data:image/png;base64,{data}\n'
        )
        self.assertEqual(markdown_doc.render(text), markdown_doc.PARSER.render(text))
        seen = []
        with mock.patch.object(markdown_doc, 'PARSER') as parser:
            parser.render.side_effect = lambda given: seen.append(len(given)) or given
            whole = f'![x](data:image/png;base64,{data * 5000})'
            self.assertEqual(markdown_doc.render(whole), whole)
        self.assertLess(seen[0], 200)

    def test_links_and_line_breaks_stay_in_their_table_cell(self):
        path = self.samples / 'cells.docx'
        markdown_doc.write_docx('Before [here](https://example.com/a).\n\n| A | [B](https://example.com/b) |\n|---|---|\n| [**x** y](https://example.com/x) z | one<br>two [m](mailto:a@b.pl) |\n\nAfter\n', str(path))
        document = Document(str(path))
        self.assertEqual([paragraph.text for paragraph in document.paragraphs], ['Before here (https://example.com/a).', 'After'])
        self.assertEqual([[cell.text for cell in row.cells] for row in document.tables[0].rows], [
            ['A', 'B (https://example.com/b)'], ['x y (https://example.com/x) z', 'one\ntwo m'],
        ])

    def test_big_wide_table_is_tried_on_a_few_rows_and_stops_on_request(self):
        from app.services import story_pdf
        cells = lambda number: ''.join(f'<td>{"dlugiewyrazybezprzerwy" * (number == 150)}{number}</td>' for _ in range(14))
        body = '<table>' + ''.join(f'<tr>{cells(number)}</tr>' for number in range(300)) + '</table>'
        tried = []
        fits = story_pdf.fits
        with mock.patch.object(story_pdf, 'fits', lambda table, stop: tried.append(table.count('<tr>')) or fits(table, stop)):
            story_pdf.write_pdf(body, str(self.samples / 'big.pdf'))
            self.assertLessEqual(sum(count == 300 for count in tried), 6)
            tried.clear()
            self.assertIsNone(story_pdf.write_pdf(body, str(self.samples / 'stopped.pdf'), lambda: len(tried) >= 2))
        self.assertEqual(len(tried), 2)
        self.assertFalse((self.samples / 'stopped.pdf').exists())

    def test_markdown_pdf_keeps_all_text(self):
        import pymupdf
        from app.services.document import DocumentConverter
        words = lambda count: [f's{number}' for number in range(count)]
        table = lambda cells, value: f"|{'|'.join(cells)}|\n|{'---|' * len(cells)}\n|{'|'.join([value] * len(cells))}|\n"
        cases = {
            'code': f"```\n{' '.join(words(60))}\n{'y' * 300}s60\n```",
            'wide': 'przed\n\n' + table(words(14), 'wartość komórki'),
            'widest': table(words(40), 'wartość komórki'),
            'tall': f"| a | b |\n|---|---|\n| {' '.join(words(3000))} | b |\n",
            'address': table(['s0', 's1', 's2'], 'https://example.com/' + 'a1' * 60 + '&amp;b'),
            'long': '| strona | dwa |\n|---|---|\n' + ''.join(f'| s{number} | trzy |\n' for number in range(400)),
        }
        for name, text in cases.items():
            with self.subTest(name):
                source, target = self.samples / f'{name}.md', self.samples / f'{name}.pdf'
                source.write_text(text, encoding='utf-8')
                DocumentConverter().convert(str(source), str(target), 'pdf')
                shown = ''
                with pymupdf.open(target) as doc:
                    for page in doc:
                        shown += ''.join(word[4] + ' ' for word in page.get_text('words') if pymupdf.Rect(word[:4]) in page.rect + (50, 50, -50, -50))
                found = set(re.findall(r's\d+', shown.replace('\u200b', '')))
                self.assertEqual(set(re.findall(r's\d+', text)) - found, set())
                if name == 'address':
                    self.assertEqual(''.join(shown.split()).replace('\u200b', '').count('a1' * 60), 3)
                if name == 'long':
                    self.assertIn('strona', shown)

    def test_odd_request_bodies_are_refused(self):
        for path in ('/api/convert', '/api/ocr', '/api/compress', '/api/upload-url', '/api/smart-rename', '/api/pdf/process', '/api/pdf/info',
                     '/api/youtube/info', '/api/youtube/download', '/api/sharepoint/info', '/api/sharepoint/download'):
            for body in ([1], 'text', {'url': 5, 'title': 7, 'label': [], 'format_id': 3, 'tool': [], 'mode': [], 'file_id': {}, 'lang': 4}):
                status = self.client.post(path, json=body).status_code
                self.assertIn(status, (400, 404), (path, body))

    def test_results_can_be_downloaded_as_one_zip(self):
        path = self.samples / 'same.png'
        make_image(path, 'png')
        jobs = [self.convert(self.upload(path)['file_id'], 'jpg') for _ in range(3)]
        for job in jobs:
            self.wait(job)
        response = self.client.get('/api/jobs/zip?ids=' + ','.join(jobs))
        names = zipfile.ZipFile(io.BytesIO(response.data)).namelist()
        response.close()
        self.assertEqual(sorted(names), ['same.jpg', 'same_2.jpg', 'same_3.jpg'])


class CompressionTest(ConversionCase):
    def compress(self, path, megabytes, **options):
        file_id = self.upload(path)['file_id']
        body = self.client.post('/api/compress', json={'file_id': file_id, 'target_size_mb': megabytes, **options}).get_json()
        self.assertTrue(body['success'], body)
        return body['data']['job_id']

    def test_small_files_are_returned_unchanged(self):
        for name, make in (('a.mp3', make_audio), ('v.mp4', make_video), ('i.png', make_image)):
            path = self.samples / name
            make(path, name.rsplit('.')[1])
            status = self.wait(self.compress(path, 10))
            self.assertEqual(status['output_size'], path.stat().st_size, name)
            self.assertTrue(status['compression_info']['kept_original'])
            self.assertTrue(status['filename'].endswith(path.suffix))

    def test_targets_are_reached(self):
        video = self.samples / 'big.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=duration=8:size=1280x720:rate=30', '-f', 'lavfi', '-i', 'sine=duration=8',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-pix_fmt', 'yuv420p', str(video))
        audio = self.samples / 'big.wav'
        ffmpeg('-f', 'lavfi', '-i', 'anoisesrc=duration=20', '-ac', '2', str(audio))
        image = self.samples / 'big.png'
        Image.effect_noise((1200, 900), 90).convert('RGB').save(image)
        for path, target in ((video, 0.8), (audio, 0.3), (image, 0.2)):
            status = self.wait(self.compress(path, target))
            self.assertEqual(status['status'], 'completed', status)
            self.assertLessEqual(status['output_size'], target * 1024 * 1024 * 1.01, path.name)
            self.assertGreater(status['output_size'], target * 1024 * 1024 * 0.4, path.name)

    def test_transparency_is_kept(self):
        path = self.samples / 'alpha.png'
        image = Image.effect_noise((500, 500), 90).convert('RGBA')
        image.putalpha(Image.linear_gradient('L').resize((500, 500)))
        image.save(path)
        job = self.compress(path, 0.05)
        self.assertTrue(self.wait(job)['filename'].endswith('.webp'))
        self.assertEqual(Image.open(io.BytesIO(self.result(job))).mode, 'RGBA')

    def test_parallel_jobs_with_one_name_do_not_collide(self):
        path = self.samples / 'twin.png'
        Image.effect_noise((800, 800), 90).convert('RGB').save(path)
        jobs = [self.compress(path, 0.1) for _ in range(4)]
        results = [self.wait(job) for job in jobs]
        self.assertEqual({r['status'] for r in results}, {'completed'})
        self.assertEqual(len({r['filename'] for r in results}), 4)


if __name__ == '__main__':
    unittest.main()
