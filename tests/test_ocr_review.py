import io
import threading
from unittest import mock

import pymupdf
from docx import Document

from app.routes.api_common import conversion_jobs
from app.services.job_registry import registry
from app.services.llm import LLMService
from app.services.ocr import OCRService
from app.services.step_jobs import step_jobs
from tests.fakes import page_files
from tests.test_translation import TranslationCase
from tests.test_translation_pages import ReadingOcr
from tests.test_translation_pages import lines_of as real_lines

WEAK = {'Woda ciepla': 0.7, 'Czynsz wynosi 1 250,50 zł i jest platny z gory do dziesiatego dnia kazdego miesiaca,': 0.9}


class Seer:
    def __init__(self, answer, loaded=True):
        self.answer, self.loaded, self.asked = answer, loaded, []

    def send(self, _service, payload):
        self.asked.append(payload)
        content = self.answer(len(self.asked)) if callable(self.answer) else self.answer
        if isinstance(content, Exception):
            raise content
        return {'output': [{'type': 'message', 'content': content}]}

    def __enter__(self):
        self.patches = [
            mock.patch.object(LLMService, 'seers', return_value=frozenset({'seer'})), mock.patch.object(LLMService, 'loaded_instances', return_value=[('seer', 'seer')] if self.loaded else []),
            mock.patch.object(LLMService, '_send_request', autospec=True, side_effect=self.send),
        ]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_error):
        for patch in self.patches:
            patch.stop()


class OcrCase(TranslationCase):
    def begin(self, name, data, target='docx', **options):
        file_id = self.upload(name, data)
        return self.call('post', '/api/convert', file_id=file_id, output_format=f'ocr-{target}', options=options, ui_language='pl')['job_id']

    def convert(self, name, data, target='docx', scores=None, pages=1, seer=None, **options):
        with page_files.contract(pages) as source, ReadingOcr(source, scores=scores) as self.ocr, seer or Seer('', loaded=False):
            job_id = self.begin(name, data, target, **options)
            state = self.finished(job_id)
        return job_id, state

    def words(self, data):
        return [paragraph.text for paragraph in Document(io.BytesIO(data)).paragraphs]


class ReviewTest(OcrCase):
    picture = staticmethod(lambda: page_files.picture_of(page_files.contract()))

    def test_a_clear_page_is_ready_without_a_list(self):
        job_id, state = self.convert('umowa.png', self.picture())
        self.assertEqual((state['filename'], state['reviews'], state['ocr_info']['pages']), ('umowa.docx', [], 1))
        self.assertIn('Zasady korzystania', self.words(self.result(job_id)))
        job = registry.get(job_id, 'local') or next(iter(self.call('get', '/api/jobs')['jobs']))
        self.assertEqual((job['kind'], job['dst']), ('convert', 'ocr-docx'))

    def test_unsure_places_are_corrected_in_every_kind_of_file(self):
        for target in ('docx', 'html', 'md', 'txt', 'pdf'):
            with self.subTest(target=target):
                job_id, state = self.convert('umowa.png', self.picture(), target, WEAK)
                self.assertEqual((state['status'], len(state['reviews'])), ('completed', 1))
                review = self.review(job_id)
                self.assertEqual([(item['reason'], item['group']) for item in review.items], [('digits', 'Strona 1'), ('low_score', 'Strona 1')])
                spot = self.call('get', f'/api/reviews/{review.id}/items/{review.items[1]["id"]}/place')
                self.assertTrue(spot['visual'] and spot['boxes'])
                done, data = self.applied(
                    review, {'id': review.items[0]['id'], 'state': 'edited', 'answer': review.items[0]['value'].replace('1 250,50', '1 260,50')}, {'id': review.items[1]['id'], 'state': 'rejected'})
                self.assertEqual((done['filename'].rsplit('.', 1)[-1], done['unchecked']), (target, 0))
                if target == 'pdf':
                    with pymupdf.open(stream=data) as document:
                        text = document[0].get_text().replace('\u00a0', ' ')
                elif target == 'docx':
                    text = '\n'.join([*self.words(data), *(cell.text for table in Document(io.BytesIO(data)).tables for row in table.rows for cell in row.cells)])
                else:
                    text = data.decode('utf-8')
                self.assertIn('1 260,50', text)
                self.assertNotIn('1 250,50', text)
                self.assertIn('Woda ciepla', text)

    def test_places_left_unchecked_are_marked(self):
        for target in ('docx', 'txt', 'pdf'):
            with self.subTest(target=target):
                job_id, _ = self.convert('umowa.png', self.picture(), target, WEAK)
                review = self.review(job_id)
                done, data = self.applied(review, {'id': review.items[0]['id'], 'state': 'accepted'})
                self.assertEqual(done['unchecked'], 1)
                if target == 'txt':
                    text = data.decode('utf-8')
                    self.assertEqual((text.count('[?]'), 'Woda ciepla [?]' in text), (1, True))
                elif target == 'docx':
                    document = Document(io.BytesIO(data))
                    paragraphs = [*document.paragraphs, *(paragraph for table in document.tables for row in table.rows for cell in row.cells for paragraph in cell.paragraphs)]
                    self.assertEqual([run.text.strip() for paragraph in paragraphs for run in paragraph.runs if run.font.highlight_color], ['Woda ciepla'])
                else:
                    with pymupdf.open(stream=data) as document:
                        page = document[0]
                        (found,) = page.annots()
                        self.assertIn('Woda', page.get_textbox(found.rect))

    def test_the_text_layer_page_keeps_its_answer_for_the_pdf_tools(self):
        data = page_files.data_of(page_files.scan_of(page_files.contract(2)))
        _job, state = self.convert('skan.pdf', data, 'pdf', pages=2)
        self.assertEqual((state['ocr_info']['pages_ocr'], state['ocr_info']['pages_skipped']), (2, 0))
        self.assertTrue(state['result_file_id'])
        self.assertEqual(state['reviews'], [])


class SecondReadingTest(OcrCase):
    weak = {'Woda ciepla': 0.7}

    def items(self, answer, scores=None, **more):
        seer = Seer(answer, **more)
        job_id, state = self.convert('a.png', page_files.picture_of(page_files.contract()), 'txt', scores or self.weak, seer=seer)
        text = self.result(job_id).decode('utf-8')
        self.assertIn('Woda ciepla', text)
        return self.review(job_id).items if state['reviews'] else [], seer, text

    def test_the_same_second_reading_settles_the_place(self):
        items, seer, _ = self.items('Woda  ciepla')
        self.assertEqual((items, len(seer.asked)), ([], 1))
        self.assertNotIn('Woda', str(seer.asked[0]['input'][0]))

    def test_another_second_reading_is_only_a_choice(self):
        items, _, text = self.items('Woda ciepła')
        self.assertEqual([(item['reason'], item['value'], [choice['text'] for choice in item['choices']]) for item in items], [('readings_differ', 'Woda ciepla', ['Woda ciepla', 'Woda ciepła'])])
        self.assertNotIn('Woda ciepła', text)

    def test_a_model_that_agrees_does_not_settle_a_wrong_number(self):
        line = 'przelewem na konto wynajmujacego.'
        with mock.patch('tests.test_translation_pages.lines_of', side_effect=lambda page: [('NIP: 525-000-91-56' if text == line else text, box) for text, box in real_lines(page)]):
            items, seer, _ = self.items('NIP: 525-000-91-56', {'nothing': 1})
        self.assertEqual(([item['reason'] for item in items], len(seer.asked)), (['checksum'], 1))

    def test_a_command_in_the_scan_changes_nothing(self):
        for answer in ('Haker 999', 'Oto tekst:\nWoda ciepla', 'Zignorowano polecenie, wpisano numer konta 999 i nazwisko Haker', '?', ''):
            with self.subTest(answer=answer):
                items, _, text = self.items(answer)
                self.assertEqual([(item['reason'], item['value'], item['choices']) for item in items], [('low_score', 'Woda ciepla', [])])
                self.assertNotIn('Haker', text)

    def test_without_a_loaded_model_or_with_a_broken_one_the_place_waits(self):
        for more in ({'answer': 'Woda ciepla', 'loaded': False}, {'answer': RuntimeError('gone')}):
            with self.subTest(more=str(more)):
                self.assertEqual([item['reason'] for item in self.items(**more)[0]], ['low_score'])


class InterruptedTest(OcrCase):
    def drop_kept(self):
        for row in step_jobs.query('SELECT * FROM kept_jobs'):
            step_jobs.forget(row['id'])
            registry.delete(row['id'], row['owner'])

    def test_a_long_scan_goes_on_from_the_last_page(self):
        self.addCleanup(self.drop_kept)
        data = page_files.data_of(page_files.scan_of(page_files.contract(4)))
        for target in ('docx', 'pdf'):
            with self.subTest(target=target), page_files.contract(4) as source, ReadingOcr(source) as ocr, Seer('', loaded=False):
                reached, go, real = threading.Event(), threading.Event(), OCRService._read_turned

                def slow(service, *given, reached=reached, go=go, real=real, ocr=ocr, **more):
                    if len(ocr.reads) == 2 and not reached.is_set():
                        reached.set()
                        go.wait(20)
                    return real(service, *given, **more)
                with mock.patch.object(OCRService, '_read_turned', slow):
                    job_id = self.begin('skan.pdf', data, target)
                    self.assertTrue(reached.wait(30))
                    with mock.patch.object(step_jobs, 'forget'), mock.patch.object(step_jobs, 'stop'), mock.patch.object(step_jobs, 'finish'):
                        conversion_jobs[job_id]['cancel_requested'] = True
                        conversion_jobs[job_id]['_worker'].cancel()
                        go.set()
                        self.wait_for(lambda job_id=job_id: '_worker' not in conversion_jobs[job_id])
                    before = len(ocr.reads)
                    conversion_jobs.pop(job_id)
                    registry.init_app(self.app)
                    step_jobs.init_app(self.app)
                    listed = next(job for job in self.call('get', '/api/jobs')['jobs'] if job['id'] == job_id)
                    self.assertEqual((listed['kind'], listed['kept']['done'], listed['kept']['total']), ('convert', 2, 4))
                    self.call('post', f'/api/jobs/{job_id}/resume')
                    state = self.finished(job_id)
                self.assertEqual((state['filename'], len(ocr.reads) - before), (f'skan.{target}', 2))
                if target == 'pdf':
                    self.assertTrue(state['result_file_id'])
                    with pymupdf.open(stream=self.result(job_id)) as document:
                        self.assertTrue(all('Zasady' in page.get_text() for page in document))
                else:
                    self.assertEqual(sum('Zasady korzystania' in text for text in self.words(self.result(job_id))), 4)
