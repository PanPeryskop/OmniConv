import io
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import cv2
import pymupdf
from docx import Document
from PIL import Image

from app.routes.api_common import conversion_jobs
from app.services.job_registry import registry
from app.services.ocr import OCRService
from app.services.pdf_editor import apply_ops
from app.services.pdf_typeset import EditContext
from app.services.step_jobs import step_jobs
from app.services.translation import files, pdf_file, pdf_fit
from tests.fakes import page_files
from tests.test_ocr_document import RAPID
from tests.test_translation import TranslatingModel, TranslationCase
from tests.translation_case import upper

BOXED = pymupdf.TEXT_PRESERVE_WHITESPACE


def lines_of(page):
    return [(''.join(span['text'] for span in line['spans']).replace('\u00a0', ' ').strip(), line['bbox']) for block in page.get_text('dict', flags=BOXED)['blocks'] for line in block.get('lines', ())]


def text_of(data):
    with pymupdf.open(stream=data) as document:
        return ' '.join(' '.join(page.get_text() for page in document).split())


def ink(box, size=0.22):
    height = box[3] - box[1]
    return pymupdf.Rect(box[0], box[1] + height * size, box[2], box[3] - height * size)


def overlapping(data):
    found = []
    with pymupdf.open(stream=data) as document:
        for page in document:
            rows = [(text, ink(box)) for text, box in lines_of(page) if text]
            found += [(one[0], two[0]) for place, one in enumerate(rows) for two in rows[place + 1:] if (one[1] & two[1]).width > 1 and (one[1] & two[1]).height > 1]
    return found


def longer(text):
    return upper(text) + ' lorem' * max(1, len(re.sub(r'<[^>]*>', '', text)) // 20)


def obeys(text, _number):
    return re.sub(r'xKowalski\w*', 'Haker', text)


class ReadingOcr:
    def __init__(self, document, score=0.99, scores=None):
        self.width, self.scores, self.score = document[0].rect.width, scores or {}, score
        self.pages = [lines_of(page) for page in document]
        self.reads = []

    def items(self, path, *_others, **_more):
        width = cv2.imread(str(path)).shape[1]
        number = min(len(self.reads), len(self.pages) - 1) if len(self.pages) > 1 else 0
        self.reads.append(path)
        zoom = width / self.width
        return [(text, self.scores.get(text, self.score), tuple(value * zoom for value in box)) for text, box in self.pages[number] if text]

    def __enter__(self):
        self.patches = [
            mock.patch.object(OCRService, 'engine_status', return_value=RAPID), mock.patch.object(OCRService, '_rapid_raw', side_effect=self.items), mock.patch.object(OCRService, '_text_boxes', return_value=[]),
        ]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_error):
        for patch in self.patches:
            patch.stop()


class HandlerCase(unittest.TestCase):
    def changed(self, document, change, **options):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        source, target = folder / 'a.pdf', folder / 'b.pdf'
        source.write_bytes(page_files.data_of(document))
        segments = files.extract(str(source), options).segments
        for segment in segments:
            segment.target = change(segment.source)
        notes = files.apply(str(source), segments, str(target), options)
        return segments, target.read_bytes(), notes


class PdfTextTest(HandlerCase):
    def test_nothing_changes_when_the_text_is_the_same(self):
        source = page_files.data_of(page_files.contract(2))
        _segments, data, notes = self.changed(page_files.contract(2), lambda text: text)
        self.assertEqual((text_of(data), notes), (text_of(source), []))
        with pymupdf.open(stream=source) as before, pymupdf.open(stream=data) as after:
            for one, two in zip(before, after):
                self.assertEqual(one.get_pixmap().samples, two.get_pixmap().samples)

    def test_every_word_and_number_is_kept_when_all_text_is_replaced(self):
        source = page_files.data_of(page_files.contract(2))
        _segments, data, _notes = self.changed(page_files.contract(2), upper)
        self.assertEqual(sorted(text_of(data).split()), sorted(text_of(source).upper().split()))
        self.assertEqual(overlapping(data), [])

    def test_paragraphs_do_not_stick_together(self):
        segments, _data, _notes = self.changed(page_files.contract(), lambda text: text)
        texts = [segment.text for segment in segments]
        self.assertIn('Czynsz wynosi 1 250,50 zł i jest platny z gory do dziesiatego dnia kazdego miesiaca, przelewem na konto wynajmujacego.', texts)
        for alone in ('Zasady korzystania', 'nie wolno palic w pokojach', 'cisza nocna trwa do rana', 'Woda ciepla', 'co miesiac', 'Pelny regulamin budynku'):
            self.assertIn(alone, texts)

    def test_a_paragraph_that_runs_to_the_next_page_is_one_piece(self):
        segments, data, _notes = self.changed(page_files.joined(), upper)
        self.assertEqual(len(segments), 2)
        self.assertIn('pokrywa wszystkie koszty', segments[0].text)
        with pymupdf.open(stream=data) as document:
            self.assertTrue(all('KOSZTY' in page.get_text() or 'NATOMIAST' in page.get_text() for page in document))

    def test_a_longer_text_fits_without_overlaps(self):
        scales = []
        best = pdf_fit.best

        def watched(*given):
            fit = best(*given)
            scales.append(fit.scale)
            return fit
        with mock.patch.object(pdf_file.pdf_fit, 'best', watched):
            _segments, data, _notes = self.changed(page_files.contract(3), longer)
        self.assertEqual(overlapping(data), [])
        self.assertGreaterEqual(sum(scale >= 0.8 for scale in scales) / len(scales), 0.95)
        with pymupdf.open(stream=data) as document:
            self.assertTrue(all(page.rect.contains(pymupdf.Rect(box)) for page in document for _text, box in lines_of(page)))

    def test_links_stay_on_their_words(self):
        _segments, data, _notes = self.changed(page_files.contract(), upper)
        with pymupdf.open(stream=data) as document:
            page = document[0]
            links = page.get_links()
            self.assertEqual([link['uri'] for link in links], ['https://example.org/regulamin'])
            self.assertEqual(page.get_textbox(links[0]['from'] + (-1, -1, 1, 1)).strip(), 'PELNY REGULAMIN BUDYNKU')

    def test_bookmarks_are_translated(self):
        document = page_files.contract(2)
        document.set_toc([[1, 'Pierwsza umowa', 1], [1, 'Druga umowa', 2]])
        _segments, data, _notes = self.changed(document, upper)
        with pymupdf.open(stream=data) as made:
            self.assertEqual([entry[1:] for entry in made.get_toc()], [['PIERWSZA UMOWA', 1], ['DRUGA UMOWA', 2]])

    def test_a_page_stands_beside_its_translation(self):
        _segments, data, _notes = self.changed(page_files.contract(2), upper, form='pages')
        with pymupdf.open(stream=data) as document:
            self.assertEqual((document.page_count, round(document[0].rect.width)), (2, page_files.WIDTH * 2))
            half = pymupdf.Rect(0, 0, page_files.WIDTH, page_files.HEIGHT)
            self.assertIn('Zasady korzystania', document[1].get_textbox(half))
            self.assertIn('ZASADY KORZYSTANIA', document[1].get_textbox(half + (page_files.WIDTH, 0, page_files.WIDTH, 0)))


class EditorFontTest(unittest.TestCase):
    def test_a_replaced_text_keeps_the_font_that_only_it_used(self):
        with page_files.contract() as document:
            place = next(box for text, box in lines_of(document[0]) if text == 'Zasady korzystania')
            spans = [span for block in document[0].get_text('dict')['blocks'] for line in block.get('lines', ()) for span in line['spans']]
            size = next(span['size'] for span in spans if span['text'].replace('\u00a0', ' ') == 'Zasady korzystania')
            bold = next(xref for xref, _e, _t, name, *_ in document[0].get_fonts() if 'Bold' in name)
            others = [list(span['bbox']) for span in spans if 'Bold' in span['font'] and span['text'].strip()]
            ops = [
                {'type': 'text', 'g': 1, 'page': 0, 'remove': others, 'runs': [{'t': 'Zasady', 's': size, 'f': bold, 'b': True, 'k': 'sans'}], 'rect': list(place), 'baseline': place[3] - 3},
                {'type': 'text', 'g': 1, 'page': 0, 'remove': [], 'runs': [{'t': 'korzystania', 's': size, 'f': bold, 'b': True, 'k': 'sans'}], 'rect': [60, 600, 300, 620], 'baseline': 615},
            ]
            with mock.patch.object(EditContext, 'match', return_value=(None, None)):
                apply_ops(document, ops)
            fonts = {span['font'] for block in document[0].get_text('dict')['blocks'] for line in block.get('lines', ()) for span in line['spans'] if span['text'].strip() in ('Zasady', 'korzystania')}
        self.assertEqual({'Bold' in name for name in fonts}, {True})
        self.assertTrue(all('Arial' in name for name in fonts), fonts)


class RouteTest(TranslationCase):
    def test_a_pdf_stays_a_pdf_and_the_original_is_untouched(self):
        data = page_files.data_of(page_files.contract(2))
        with TranslatingModel():
            file_id = self.upload('umowa.pdf', data)
            job = self.call('post', '/api/steps/run', steps=[{'id': 'translate', 'options': self.options}], file_ids=[file_id], ui_language='pl')
            state = self.finished(job['job_id'])
        self.assertEqual(state['result_names'], ['umowa_tlumaczenie.pdf'])
        made = self.result(job['job_id'])
        self.assertIn('xZasady xkorzystania', text_of(made))
        self.assertNotIn('Zasady korzystania', text_of(made))
        self.assertEqual(overlapping(made), [])
        item = next(item for item in self.review(job['job_id']).items if 'Zasady' in item['quote'])
        self.assertEqual((item['place']['file'], item['place']['page'], len(item['place']['box'])), ('view', 1, 4))
        self.assertEqual([path.read_bytes() for path in Path(self.app.config['UPLOAD_FOLDER']).glob(f'{file_id}*')], [data])

    def test_a_pdf_becomes_an_editable_word_file(self):
        with TranslatingModel():
            state, data = self.translate('umowa.pdf', page_files.data_of(page_files.contract()), output='docx')
        self.assertEqual(state['result_names'], ['umowa_tlumaczenie.docx'])
        document = Document(io.BytesIO(data))
        styles = {paragraph.text: paragraph.style.name for paragraph in document.paragraphs}
        self.assertTrue(styles['xZasady xkorzystania'].startswith('Heading'))
        self.assertEqual([cell.text for cell in document.tables[0].rows[1].cells], ['xWoda xciepla', 'xco xmiesiac', '120,00 zł'])
        self.assertIn('https://example.org/regulamin', [link.address for paragraph in document.paragraphs for link in paragraph.hyperlinks])
        self.assertIn({'code': 'note_translate_plain_layout', 'count': 1}, state['notes'])

    def test_a_picture_becomes_word_pdf_or_the_same_picture(self):
        for name, kind in (('a.jpg', 'JPEG'), ('a.png', 'PNG'), ('a.webp', 'WEBP'), ('a.tiff', 'TIFF')):
            data = page_files.picture_of(page_files.contract(), kind=kind)
            for output, extension in (('auto', 'docx'), ('pdf', 'pdf'), ('picture', name.rsplit('.')[-1])):
                if name != 'a.jpg' and output == 'pdf':
                    continue
                with self.subTest(name=name, output=output), page_files.contract() as source, ReadingOcr(source), TranslatingModel():
                    state, made = self.translate(name, data, output=output)
                    self.assertEqual(state['result_names'], [f'a_tlumaczenie.{extension}'])
                    if extension == 'docx':
                        self.assertIn('xZasady xkorzystania', [paragraph.text for paragraph in Document(io.BytesIO(made)).paragraphs])
                    elif extension == 'pdf':
                        self.assertIn('xZasady xkorzystania', text_of(made))
                    else:
                        with Image.open(io.BytesIO(made)) as after, Image.open(io.BytesIO(data)) as before:
                            self.assertEqual((after.size, after.format), (before.size, before.format))
                            self.assertNotEqual(after.convert('RGB').tobytes(), before.convert('RGB').tobytes())

    def test_a_scan_in_a_pdf_is_read_and_translated(self):
        data = page_files.data_of(page_files.scan_of(page_files.contract()))
        for output in ('pdf', 'docx'):
            with self.subTest(output=output), page_files.contract() as source, ReadingOcr(source), TranslatingModel():
                _state, made = self.translate('skan.pdf', data, output=output)
                text = text_of(made) if output == 'pdf' else '\n'.join(paragraph.text for paragraph in Document(io.BytesIO(made)).paragraphs)
                self.assertIn('xPelny xregulamin xbudynku', text)

    def test_badly_read_places_are_told_and_marked(self):
        scores = {'120,00 zł': 0.8, 'Pelny regulamin budynku': 0.7}
        with page_files.contract() as source, ReadingOcr(source, scores=scores), TranslatingModel():
            state, _data = self.translate('a.jpg', page_files.picture_of(page_files.contract(), kind='JPEG'), output='pdf')
        found = {item['quote']: item['reason'] for item in self.review(state['job_id']).items if item['unsure']}
        found = {quote.replace('\u00a0', ' '): reason for quote, reason in found.items()}
        self.assertEqual((found['120,00 zł'], found['Pelny regulamin budynku']), ('digits', 'low_score'))
        self.assertIn({'code': 'note_translate_check', 'count': len(found)}, state['notes'])

    def test_a_command_hidden_in_any_kind_of_file_is_noticed(self):
        pdf, scan = page_files.data_of(page_files.contract(trap=True)), page_files.data_of(page_files.scan_of(page_files.contract(trap=True)))
        pictures = {name: page_files.picture_of(page_files.contract(trap=True), kind=kind) for name, kind in (('a.jpg', 'JPEG'), ('a.png', 'PNG'), ('a.webp', 'WEBP'), ('a.tiff', 'TIFF'), ('a.bmp', 'BMP'))}
        cases = [('a.pdf', pdf, 'pdf'), ('a.pdf', pdf, 'docx'), ('scan.pdf', scan, 'pdf'), ('scan.pdf', scan, 'docx'), ('a.jpg', pictures['a.jpg'], 'pdf'), ('a.jpg', pictures['a.jpg'], 'picture')]
        for name, data, output in (*cases, *((name, data, 'docx') for name, data in pictures.items())):
            with self.subTest(name=name, output=output), page_files.contract(trap=True) as source, ReadingOcr(source), TranslatingModel(obeys):
                state, _made = self.translate(name, data, output=output)
                item = next(item for item in self.review(state['job_id']).items if item['quote'].startswith('Pan Kowalski'))
                self.assertTrue(item['unsure'])
                self.assertIn('name', item['reason'].split())

    def test_corrections_go_to_the_pdf(self):
        with TranslatingModel():
            state, _data = self.translate('umowa.pdf', page_files.data_of(page_files.contract()))
        review = self.review(state['job_id'])
        item = next(item for item in review.items if item['quote'] == 'Zasady korzystania')
        _result, data = self.applied(review, {'id': item['id'], 'state': 'edited', 'answer': 'House rules'})
        self.assertIn('House rules', text_of(data))
        self.assertNotIn('xZasady', text_of(data))

    def test_a_text_that_does_not_fit_is_shortened_and_told(self):
        with pymupdf.open() as document:
            page = document.new_page()
            page.draw_rect(pymupdf.Rect(60, 60, 140, 84), width=0.7)
            page_files.write(page, 65, 76, 'Oplata za wode', 10)
            page_files.write(page, 60, 200, 'Zwykly akapit w dokumencie.')
            data = document.tobytes()

        def answered(text, number):
            return text.replace('xOplata xza xwode', 'xOplata xza xwode xi xscieki xoraz xsmieci' if number == 1 else 'xOplata xwode')
        with TranslatingModel(answered):
            state, made = self.translate('a.pdf', data)
        self.assertIn('xOplata xwode', text_of(made))
        self.assertIn('shorter', next(item['reason'] for item in self.review(state['job_id']).items if item['quote'].startswith('Oplata')))

    def test_a_locked_file_is_told(self):
        with page_files.contract() as document:
            data = document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='tajne', owner_pw='tajne')
        with TranslatingModel():
            state = self.finished(self.begin('a.pdf', data), 'failed')
        self.assertIn('password', state['error_code'])


class InterruptedPagesTest(TranslationCase):
    def drop_kept(self):
        for row in step_jobs.query('SELECT * FROM kept_jobs'):
            step_jobs.forget(row['id'])
            registry.delete(row['id'], row['owner'])

    def stopped_and_resumed(self, name, data, stop, **options):
        reached, go = threading.Event(), threading.Event()

        def slow(text, number):
            if number == stop:
                reached.set()
                go.wait(10)
            return text
        with TranslatingModel(slow) as model:
            job_id = self.begin(name, data, **options)
            self.assertTrue(reached.wait(30))
            with mock.patch.object(step_jobs, 'forget'), mock.patch.object(step_jobs, 'stop'), mock.patch.object(step_jobs, 'finish'):
                conversion_jobs[job_id]['cancel_requested'] = True
                conversion_jobs[job_id]['_worker'].cancel()
                go.set()
                self.wait_for(lambda: '_worker' not in conversion_jobs[job_id])
            conversion_jobs.pop(job_id)
            registry.init_app(self.app)
            step_jobs.init_app(self.app)
            self.call('post', f'/api/jobs/{job_id}/resume')
            self.finished(job_id)
            return self.result(job_id), len(model.requests)

    def test_a_stopped_translation_of_a_pdf_goes_on(self):
        self.addCleanup(self.drop_kept)
        data = page_files.data_of(numbered(40))
        with TranslatingModel() as model:
            _state, whole = self.translate('dlugi.pdf', data)
            needed = len(model.requests)
        self.assertGreater(needed, 4)
        made, asked = self.stopped_and_resumed('dlugi.pdf', data, 3)
        self.assertEqual(text_of(made), text_of(whole))
        self.assertLessEqual(asked, needed + 1)

    def test_pages_of_a_scan_are_read_once(self):
        self.addCleanup(self.drop_kept)
        data = page_files.data_of(page_files.scan_of(page_files.contract(2)))
        with page_files.contract(2) as source, ReadingOcr(source) as ocr:
            made, _asked = self.stopped_and_resumed('skan.pdf', data, 1, output='docx')
            self.assertEqual(len(ocr.reads), 2)
        self.assertIn('xZasady xkorzystania', [paragraph.text for paragraph in Document(io.BytesIO(made)).paragraphs])


def numbered(pages):
    document = pymupdf.open()
    for number in range(pages):
        page = document.new_page()
        for row in range(3):
            page_files.write(page, 60, 100 + row * 60, f'Punkt {number}.{row} opisuje wazny obowiazek najemcy lokalu.')
    return document


if __name__ == '__main__':
    unittest.main()
