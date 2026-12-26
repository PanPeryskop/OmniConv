import contextlib
import csv
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from app.config import Config
from app.services import anki_export
from app.services.anki_card import build_cloze, card_key, is_duplicate, make_card, parse_cards
from app.services.anki_cards import CardGenerator, plan
from app.services.anki_text import build_chunks, locate, previous_text
from app.services.anki_scope import apply_scope, outline
from app.services.anki_similar import grouped, likely_pairs
from app.services.anki_source import can_split, from_text
from app.utils.exceptions import CodedError
from app.services.job_registry import registry
from app.services.llm import DEFAULT_MODEL, LLMService
from tests import other_browser
from app.services.ocr import OcrPage, OCRService
from scripts import set_model

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / 'fixtures'
RAPID = {
    'rapid': {'available': True, 'reason': None},
    'qwen': {'available': False, 'reason': 'llm_offline'},
    'correction': {'available': False, 'reason': 'llm_offline'},
}
OFFLINE_URL = 'http://127.0.0.1:1/api/v1/chat'
FACTS = [f'Fact number {name} describes the {name} element of the list.' for name in ('alpha', 'beta', 'gamma', 'delta', 'epsilon', 'zeta')]


def basic(front='What is alpha?', back='The first element', quote=FACTS[0], passage=1, **extra):
    return {'front': front, 'back': back, 'quote': quote, 'passage': passage, **extra}


def paged_source(pages, chapters=()):
    segments = [{'page': n, 'unit': n, 'text': text} for n, text in enumerate(pages, 1)]
    return {'name': 'a.pdf', 'pages': len(pages), 'paged': True, 'headings': [], 'chapters': list(chapters), 'segments': segments}


def scope_reply(limited=False, ranges=(), terms=()):
    return json.dumps({'limited': limited, 'ranges': list(ranges), 'terms': list(terms)})


def book_bytes():
    with pymupdf.open() as doc:
        for text in FACTS:
            doc.new_page().insert_text((50, 80), text)
        doc.set_toc([[1, 'Start', 1], [1, 'Middle', 3], [1, 'End', 5]])
        return doc.tobytes()


def pdf_bytes(pages, password=None):
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            if text is None:
                image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), False)
                image.clear_with(200)
                page.insert_image(page.rect, pixmap=image)
            elif text:
                page.insert_textbox(page.rect + (40, 40, -40, -40), text)
        options = {'encryption': pymupdf.PDF_ENCRYPT_AES_256, 'user_pw': password, 'owner_pw': password} if password else {}
        return doc.tobytes(**options)


def png_bytes(text='', size=(900, 220)):
    image = Image.new('RGB', size, 'white')
    if text:
        ImageDraw.Draw(image).text((30, 70), text, fill='black', font=ImageFont.load_default(56))
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


class FakeModel:
    def __init__(self, replies, models=(DEFAULT_MODEL,), status=200):
        self.replies, self.models, self.status, self.requests = list(replies), models, status, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, status, kind, body):
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                models = [{'key': key, 'loaded_instances': []} for key in fake.models]
                self.reply(200, 'application/json', json.dumps({'models': models}).encode())

            def do_POST(self):
                fake.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                if fake.status != 200:
                    return self.reply(fake.status, 'application/json', b'{"error": "secret server detail"}')
                text = fake.replies.pop(0) if fake.replies else '{"cards": []}'
                text = text if isinstance(text, str) else json.dumps({'cards': text}, ensure_ascii=False)
                deltas = [{'reasoning_content': 'PRIVATE REASONING'}] + [{'content': text[i:i + 40]} for i in range(0, len(text), 40)]
                body = ''.join(f'data: {json.dumps({"choices": [{"index": 0, "delta": delta}]})}\n\n' for delta in deltas)
                self.reply(200, 'text/event-stream', (body + 'data: [DONE]\n\n').encode())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/api/v1/chat'

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.env = mock.patch.dict(os.environ, {'LMSTUDIO_API_URL': self.url})
        self.env.start()
        for name in ('LLM_MODEL', 'LLM_ANKI_MODEL'):
            os.environ.pop(name, None)
        self.forget_models()
        return self

    def __exit__(self, *args):
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        self.forget_models()

    @staticmethod
    def forget_models():
        with LLMService._models_lock:
            LLMService._models_cache.update(checked=False, at=LLMService._models_cache['at'] - 1)


class AppCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.filterwarnings('ignore')
        from app import create_app
        cls.folder = Path(tempfile.mkdtemp(prefix='anki_test_'))
        cls.registry_path = registry.path

        class IsolatedConfig(Config):
            UPLOAD_FOLDER = cls.folder / 'uploads'
            OUTPUT_FOLDER = cls.folder / 'outputs'
            DATA_FOLDER = cls.folder / 'data'

        cls.app = create_app(IsolatedConfig)

    @classmethod
    def tearDownClass(cls):
        registry.path = cls.registry_path
        shutil.rmtree(cls.folder, ignore_errors=True)

    def setUp(self):
        self.client = self.app.test_client()
        self.client.get('/api/jobs')

    def upload(self, name, data):
        return self.client.post('/api/anki/sources', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')

    def source(self, name, data):
        response = self.upload(name, data)
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['data']

    def wait(self, url):
        for _ in range(600):
            data = self.client.get(url).get_json()['data']
            if data['status'] not in ('processing', 'converting'):
                return data
            time.sleep(0.05)
        self.fail('The job did not finish')

    def run_job(self, url, payload):
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.get_json())
        return self.wait(f"/api/anki/jobs/{response.get_json()['data']['job_id']}")

    def assertError(self, response, code, status=400):
        self.assertEqual(response.status_code, status, response.get_json())
        self.assertEqual(response.get_json()['error']['code'], code)
        return response.get_json()['error']


class SourceTest(AppCase):
    def test_pdf_docx_and_txt_give_text_without_ocr(self):
        pdf = self.source('wykład.pdf', pdf_bytes([FACTS[0], FACTS[1]]))
        self.assertEqual((pdf['status'], pdf['pages'], pdf['filename']), ('ready', 2, 'wykład.pdf'))
        from docx import Document
        document = Document()
        document.add_paragraph('Paragraph before the table')
        document.add_table(1, 2).rows[0].cells[0].text = 'Cell value'
        output = io.BytesIO()
        document.save(output)
        self.assertEqual(self.source('notes.docx', output.getvalue())['status'], 'ready')
        self.assertEqual(self.source('notes.txt', 'Zażółć gęślą jaźń'.encode('cp1250'))['status'], 'ready')
        self.assertEqual(self.source('empty.txt', b'  \n')['status'], 'empty')

    def test_unsupported_and_damaged_files_are_explained(self):
        error = self.assertError(self.upload('table.xlsx', b'data'), 'err_anki_format')
        self.assertEqual(error['details'], {'name': 'table.xlsx', 'format': 'XLSX'})
        for name in ('broken.pdf', 'broken.png'):
            self.assertError(self.upload(name, b'not really a file'), 'err_anki_damaged')
        self.assertError(self.upload('locked.pdf', pdf_bytes([FACTS[0]], 'secret')), 'err_pdf_password', 423)
        leftovers = [path for path in (self.folder / 'uploads').iterdir() if path.read_bytes() == b'not really a file']
        self.assertEqual(leftovers, [])

    def test_sources_belong_to_one_browser(self):
        file_id = self.source('a.txt', b'Some text here')['file_id']
        other = other_browser(self.app)
        self.assertEqual(self.client.get(f'/api/anki/sources/{file_id}').status_code, 200)
        self.assertEqual(other.get(f'/api/anki/sources/{file_id}').status_code, 404)
        self.assertEqual(other.post('/api/anki/generate', json={'file_ids': [file_id]}).status_code, 404)

    def test_page_lists_supported_formats(self):
        page = self.client.get('/anki').get_data(as_text=True)
        accepted = re.search(r'accept="([^"]+)"', page).group(1).split(',')
        self.assertLessEqual({'.pdf', '.docx', '.txt', '.pptx', '.epub', '.mp3', '.mp4'}, set(accepted))
        self.assertIn('href="/anki"', self.client.get('/').get_data(as_text=True))


class OcrTest(AppCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(OCRService, 'engine_status', return_value=RAPID)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_image_needs_ocr_and_then_becomes_material(self):
        source = self.source('scan.png', png_bytes('x'))
        self.assertEqual(source['status'], 'needs_ocr')
        self.assertError(self.client.post('/api/anki/generate', json={'file_ids': [source['file_id']]}), 'err_anki_needs_ocr')
        with mock.patch.object(OCRService, '_recognize_rapid', return_value=OcrPage(FACTS[0])):
            job = self.run_job(f"/api/anki/sources/{source['file_id']}/ocr", {'options': {'ocr_engine': 'rapid'}})
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(job['result']['source']['status'], 'ready')
        self.assertEqual(job['result']['source']['file_id'], source['file_id'])

    def test_only_pages_without_text_are_recognized(self):
        source = self.source('mixed.pdf', pdf_bytes([FACTS[0], None, '']))
        self.assertEqual((source['status'], source['missing_pages']), ('partial', 1))
        seen = []

        def recognize(service, page, *args, **kwargs):
            seen.append(page.number)
            return OcrPage(FACTS[1])

        with mock.patch.object(OCRService, '_ocr_pdf_page', recognize):
            self.run_job(f"/api/anki/sources/{source['file_id']}/ocr", {})
        self.assertEqual(seen, [1])
        with FakeModel([[basic('What is beta?', 'The second', FACTS[1], 2)]]) as model:
            job = self.run_job('/api/anki/generate', {'file_ids': [source['file_id']], 'count': 1})
        self.assertEqual(job['result']['cards'][0]['source'], {'file': 'mixed.pdf', 'file_id': source['file_id'], 'page': 2, 'unit': 2, 'chapter': ''})
        self.assertIn(FACTS[0], model.requests[0]['messages'][1]['content'])

    def test_no_text_after_ocr_keeps_the_file(self):
        source = self.source('scan.pdf', pdf_bytes([None]))
        self.assertEqual(source['status'], 'needs_ocr')
        with mock.patch.object(OCRService, '_ocr_pdf_page', return_value=OcrPage('')):
            job = self.run_job(f"/api/anki/sources/{source['file_id']}/ocr", {})
        self.assertEqual((job['status'], job['error']['code']), ('failed', 'err_ocr_no_text'))
        kept = self.client.get(f"/api/anki/sources/{source['file_id']}").get_json()['data']
        self.assertEqual((kept['filename'], kept['status']), ('scan.pdf', 'needs_ocr'))


@unittest.skipUnless(os.environ.get('PE_SKIP_RAPID') is None, 'real RapidOCR disabled')
class RealOcrTest(AppCase):
    def test_scan_is_read_by_rapidocr(self):
        source = self.source('scan.png', png_bytes('Mitochondria make ATP'))
        job = self.run_job(f"/api/anki/sources/{source['file_id']}/ocr", {'options': {'ocr_quality': 'fast'}})
        self.assertEqual(job['status'], 'completed', job)
        from app.routes.api_common import conversion_jobs
        self.assertIn('mitochondria', conversion_jobs[source['file_id']]['anki']['segments'][0]['text'].lower())


class GenerationTest(AppCase):
    def generate(self, replies, **payload):
        with FakeModel(replies) as model:
            job = self.run_job('/api/anki/generate', {'text': '\n\n'.join(FACTS), 'count': 1, 'text_name': 'Notatki', **payload})
        return job, model

    def test_localhost_does_not_wait_for_ipv6(self):
        self.assertEqual(LLMService('http://localhost:9/api/v1/chat').base_url, 'http://127.0.0.1:9')

    def test_cards_keep_their_source_and_hide_reasoning(self):
        job, model = self.generate([[basic()]])
        self.assertEqual(job['status'], 'completed')
        card = job['result']['cards'][0]
        self.assertEqual({**card, 'uid': len(card['uid'])}, {
            'type': 'basic', 'front': 'What is alpha?', 'back': 'The first element', 'weight': 2, 'uid': 16, 'weak': None,
            'source': {'file': 'Notatki', 'file_id': None, 'page': None, 'unit': 1, 'chapter': ''}, 'quote': FACTS[0],
        })
        self.assertNotIn('REASONING', json.dumps(job))
        request = model.requests[0]
        self.assertEqual((request['model'], request['reasoning_effort']), (DEFAULT_MODEL, 'none'))
        self.assertEqual(request['response_format']['type'], 'json_schema')

    def test_unfounded_incomplete_and_repeated_cards_are_dropped(self):
        job, _model = self.generate([[
            basic('Capital of France?', 'Paris', 'Paris is the capital city of France'),
            basic(back=''), {'front': 'No other fields'}, basic(thoughts='extra field'),
            basic(), basic('What is ALPHA'), basic('What is beta?', 'The second', FACTS[1]),
        ]], count=7)
        self.assertEqual([card['front'] for card in job['result']['cards']], ['What is alpha?', 'What is beta?'])
        self.assertEqual(job['result']['requested'], 7)

    def test_generating_more_skips_existing_cards(self):
        existing = [{'front': 'What is alpha?', 'quote': FACTS[0]}]
        job, model = self.generate([[basic(), basic('What is beta?', 'The second', FACTS[1])]], existing=existing)
        self.assertEqual([card['front'] for card in job['result']['cards']], ['What is beta?'])
        self.assertIn('- What is alpha?', model.requests[0]['messages'][1]['content'])

    def test_cloze_and_language(self):
        item = {'text': FACTS[0], 'hidden': ['alpha'], 'quote': FACTS[0], 'passage': 1}
        job, model = self.generate([[item]], card_type='cloze', language='de')
        self.assertEqual(job['result']['cards'][0]['text'], 'Fact number {{c1::alpha}} describes the alpha element of the list.')
        self.assertIn('in German', model.requests[0]['messages'][0]['content'])

    def test_unusable_output_is_retried_and_reported(self):
        job, model = self.generate(['sorry, no JSON', '{"broken":'])
        self.assertEqual((job['status'], job['error']['code']), ('failed', 'err_anki_bad_output'))
        self.assertEqual(len(model.requests), 2)

    def test_unavailable_model(self):
        payload = {'text': FACTS[0]}
        with mock.patch.dict(os.environ, {'LMSTUDIO_API_URL': OFFLINE_URL}):
            LLMService._models_cache['checked'] = False
            self.assertError(self.client.post('/api/anki/generate', json=payload), 'err_anki_llm_offline', 503)
        with FakeModel([], models=('another/model',)):
            error = self.assertError(self.client.post('/api/anki/generate', json=payload), 'err_anki_model_missing', 503)
            self.assertEqual(error['details']['model'], LLMService.anki_model())
        with FakeModel([], status=500):
            job = self.run_job('/api/anki/generate', payload)
        self.assertEqual(job['error']['code'], 'err_anki_model_failed')
        self.assertNotIn('secret', json.dumps(job))

    def test_a_model_added_a_moment_ago_is_used_at_once(self):
        with mock.patch('app.services.llm.machine.hardware', return_value=mock.Mock(card_gb=0, ram_gb=16)):
            for before in (('another/model',), None):
                with self.subTest(before), FakeModel([]):
                    LLMService._models_cache.update(keys=before and set(before), last=(before and set(before), frozenset()))
                    self.assertEqual(LLMService().chosen_status(LLMService.anki_model, max_age=2), ('ok', DEFAULT_MODEL))

    def test_bad_requests(self):
        cases = (
            ({}, 'err_anki_no_material'), ({'text': 'abc', 'count': 0}, 'err_anki_count'), ({'text': 'abc', 'count': True}, 'err_anki_count'),
            ({'text': 'abc', 'card_type': 'x'}, 'err_anki_options'), ({'text': 'abc', 'language': 'x'}, 'err_anki_options'),
        )
        for payload, code in cases:
            self.assertError(self.client.post('/api/anki/generate', json=payload), code)

    def test_cancel(self):
        release = threading.Event()

        def wait(*_args):
            release.wait(5)
            return '{"cards": []}'

        with FakeModel([]), mock.patch.object(CardGenerator, 'request', wait):
            job_id = self.client.post('/api/anki/generate', json={'text': FACTS[0]}).get_json()['data']['job_id']
            self.client.post(f'/api/cancel/{job_id}')
            self.assertEqual(self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data']['status'], 'cancelled')
            release.set()


class InstructionsTest(AppCase):
    def generate(self, replies, **payload):
        with FakeModel(replies) as model:
            return self.run_job('/api/anki/generate', {'count': 1, **payload}), model

    def test_requested_pages_limit_the_material(self):
        source = self.source('book.pdf', book_bytes())
        replies = [scope_reply(True, [{'file': 1, 'from': 3, 'to': 3}]), [basic('What is gamma?', 'The third', FACTS[2])]]
        job, model = self.generate(replies, file_ids=[source['file_id']], instructions='only page 3')
        self.assertEqual(job['result']['scope'], [{'file': 'book.pdf', 'from': 3, 'to': 3, 'last': 6, 'paged': True}])
        self.assertEqual(job['result']['cards'][0]['source'], {'file': 'book.pdf', 'file_id': source['file_id'], 'page': 3, 'unit': 3, 'chapter': 'Middle'})
        scope_request, card_request = (request['messages'][1]['content'] for request in model.requests[:2])
        self.assertIn('page 3 | Middle', scope_request)
        self.assertIn('only page 3', card_request)
        self.assertNotIn(FACTS[0], card_request)

    def test_missing_part_and_unclear_instructions_are_reported(self):
        payload = {'text': '\n'.join(FACTS), 'instructions': 'pages 50-60'}
        job, _model = self.generate([scope_reply(True, [{'file': 1, 'from': 50, 'to': 60}])], **payload)
        self.assertEqual(job['error']['code'], 'err_anki_scope_empty')
        job, model = self.generate(['nothing', 'nothing'], **payload)
        self.assertEqual((job['error']['code'], len(model.requests)), ('err_anki_scope_failed', 2))
        job, _model = self.generate([scope_reply()], **payload)
        self.assertEqual(job['error']['code'], 'err_anki_no_match')

    def test_topic_is_searched_first(self):
        pages = ['Rocks and minerals. ' * 200] * 9 + [f'Glycolysis. {FACTS[0]} ' + 'Sugar. ' * 600]
        generator, seen = CardGenerator(), []
        replies = [scope_reply(terms=['glycolysis']), json.dumps({'cards': [basic()]})]

        def request(_output, _system, user, *_args):
            seen.append(user)
            return replies.pop(0) if replies else '{"cards": []}'

        with mock.patch.object(generator, 'request', request):
            generator.generate([paged_source(pages)], 'basic', 'auto', 1, (), 'only glycolysis')
        self.assertIn('Glycolysis', seen[1])
        self.assertNotIn('Rocks', seen[1].split('<material>')[1])

    def test_file_without_chapters_is_split_into_topics(self):
        source = self.source('notes.pdf', pdf_bytes(FACTS))
        self.assertEqual((source['can_split'], source['topics'], source['chapters']), (True, False, []))
        url = f"/api/anki/sources/{source['file_id']}"
        topics = [{'start': 2, 'title': ' First  half '}, {'start': 4, 'title': 'Second half'}, {'start': 4, 'title': 'Repeated'}, {'start': 90, 'title': 'Outside'}]
        with FakeModel(['nothing', json.dumps({'topics': topics}), [basic('What is delta?', 'The fourth', FACTS[3])]]) as model:
            found = self.run_job(f'{url}/topics', {})['result']['source']
            self.assertEqual([(c['title'], c['start'], c['end']) for c in found['chapters']], [('First half', 1, 3), ('Second half', 4, 6)])
            self.assertEqual((found['topics'], found['can_split']), (True, False))
            self.assertEqual(self.client.get(url).get_json()['data']['chapters'], found['chapters'])
            job = self.run_job('/api/anki/generate', {'count': 1, 'file_ids': [source['file_id']], 'chapters': {source['file_id']: [1]}})
        self.assertEqual(job['result']['cards'][0]['source']['chapter'], 'Second half')
        self.assertNotIn(FACTS[0], model.requests[-1]['messages'][1]['content'])
        self.assertError(self.client.post(f'{url}/topics'), 'err_anki_topics_failed')

    def test_topics_are_offered_only_when_they_help(self):
        chapters = [{'title': str(n), 'start': n, 'end': n} for n in range(1, 7)]
        for pages, count, offered in ((6, 0, True), (5, 0, False), (6, 4, True), (6, 3, False)):
            with self.subTest(pages=pages, count=count):
                self.assertEqual(can_split(paged_source(FACTS[:pages], chapters[:count])), offered)
        source = self.source('notes.pdf', pdf_bytes(FACTS))
        with FakeModel([json.dumps({'topics': [{'start': 1, 'title': 'Everything'}]})] * 2):
            job = self.run_job(f"/api/anki/sources/{source['file_id']}/topics", {})
        self.assertEqual(job['error']['code'], 'err_anki_topics_failed')

    def test_repeated_cards_are_found_but_not_deleted(self):
        cards = [
            basic('What is a precondition of a function?', 'A requirement that should be true before it starts'),
            basic('When was the castle built?', 'In 1350'),
            basic('What are preconditions of functions?', 'Requirements that should be true before they start'),
            basic('Who won the battle?', 'The northern army'),
            {'text': 'The {{c1::northern army}} won the {{c2::battle}}'},
        ]
        pairs = likely_pairs(cards)
        self.assertIn((0, 2), pairs)
        self.assertNotIn((0, 1), pairs)
        verdict = {'pairs': [{'pair': number, 'repeated': pair == (0, 2)} for number, pair in enumerate(pairs, 1)] + [{'pair': 99, 'repeated': True}]}
        with FakeModel(['nothing', json.dumps(verdict)]) as model:
            job = self.run_job('/api/anki/similar', {'cards': cards})
        self.assertEqual((job['stage'], job['result']), ('similar', {'groups': [[0, 2]]}))
        self.assertIn('What is a precondition of a function? => A requirement', model.requests[0]['messages'][1]['content'])
        with FakeModel([]) as model:
            self.assertEqual(self.run_job('/api/anki/similar', {'cards': cards[:2]})['result'], {'groups': []})
            self.assertEqual(model.requests, [])
            self.assertError(self.client.post('/api/anki/similar', json={'cards': cards[:1]}), 'err_anki_options')
            self.assertEqual(self.run_job('/api/anki/similar', {'cards': [None, 'x', {'front': 5}]})['result'], {'groups': []})
        self.assertEqual(grouped([(0, 1), (2, 3), (1, 3), (7, 8)]), [[0, 1, 2, 3], [7, 8]])

    def test_outline_and_scope_of_plain_text(self):
        material = {**from_text('Chapter 1\nFirst text\nChapter 2\nSecond text'), 'name': 'a.txt'}
        self.assertIn('part 2 | Chapter 2', outline([material]))
        kept, used = apply_scope([material], {'limited': True, 'ranges': [{'file': 1, 'from': 2, 'to': 9}], 'terms': []})
        self.assertEqual([segment['text'] for segment in kept[0]['segments']], ['Chapter 2\nSecond text'])
        self.assertEqual((used[0]['from'], used[0]['to'], used[0]['paged']), (2, 2, False))


class ProgressTest(unittest.TestCase):
    def test_only_accepted_cards_are_counted(self):
        generator, seen = CardGenerator(lambda **values: seen.append(values)), []
        items = [basic(), basic(), basic('Unknown?', 'x', 'This quote is nowhere in the text'), basic('What is beta?', 'b', FACTS[1])]
        text = json.dumps({'cards': items})

        def request(*args):
            on_text = args[-1]
            for end in range(1, len(text) + 1):
                on_text(text[:end], text[end - 1] == '}')
            return text

        with mock.patch.object(generator, 'request', request):
            generator.generate([paged_source(FACTS)], 'basic', 'auto', 2)
        self.assertEqual([values['cards_ready'] for values in seen if 'cards_ready' in values], [0, 1, 2])

    def test_loading_the_model_is_a_separate_phase(self):
        seen = []
        with FakeModel([[basic()]]):
            CardGenerator(lambda **values: seen.append(values.get('phase'))).generate([paged_source(FACTS)], 'basic', 'auto', 1)
        phases = [phase for phase in dict.fromkeys(seen) if phase]
        self.assertEqual(phases, ['reading', 'loading', 'writing', 'checking'])


class ChapterTest(AppCase):
    def test_chapters_are_found_in_every_text_format(self):
        pdf = self.source('book.pdf', book_bytes())['chapters']
        self.assertEqual([(c['title'], c['start'], c['end']) for c in pdf], [('Start', 1, 2), ('Middle', 3, 4), ('End', 5, 6)])
        txt = self.source('a.txt', 'Rozdział 1\nTekst\nRozdział 2\nInny tekst'.encode())['chapters']
        self.assertEqual([c['title'] for c in txt], ['Rozdział 1', 'Rozdział 2'])
        from docx import Document
        document = Document()
        for title in ('Wstęp', 'Teoria'):
            document.add_heading(title, 1)
            document.add_paragraph('Treść')
        output = io.BytesIO()
        document.save(output)
        self.assertEqual([c['title'] for c in self.source('a.docx', output.getvalue())['chapters']], ['Wstęp', 'Teoria'])
        self.assertEqual(self.source('plain.txt', b'Just some text')['chapters'], [])

    def test_only_selected_chapters_are_used(self):
        source = self.source('book.pdf', book_bytes())
        with FakeModel([[basic('What is epsilon?', 'The fifth', FACTS[4])]]) as model:
            payload = {'file_ids': [source['file_id']], 'chapters': {source['file_id']: [2]}, 'count': 1}
            job = self.run_job('/api/anki/generate', payload)
        self.assertEqual(job['result']['cards'][0]['source']['chapter'], 'End')
        prompt = model.requests[0]['messages'][1]['content']
        self.assertIn('chapter: End', prompt)
        self.assertNotIn(FACTS[0], prompt)
        empty = {'file_ids': [source['file_id']], 'chapters': {source['file_id']: []}}
        self.assertError(self.client.post('/api/anki/generate', json=empty), 'err_anki_no_material')

    def test_every_chapter_gets_cards(self):
        chapters = [{'title': 'Long', 'start': 1, 'end': 18}, {'title': 'Short', 'start': 19, 'end': 19}, {'title': 'Last', 'start': 20, 'end': 20}]
        chunks = build_chunks([paged_source(['x' * 4000] * 18 + ['y' * 100, 'z' * 100], chapters)])
        for count in (3, 5, 20, 40):
            steps = plan(chunks, [0] * len(chunks), count)
            self.assertEqual({chunks[index][0]['chapter'] for index, _ in steps}, {'Long', 'Short', 'Last'}, count)
            self.assertLessEqual(sum(want for _, want in steps), count)

    def test_the_most_important_cards_are_chosen_from_the_whole_material(self):
        chapters = [{'title': 'One', 'start': 1, 'end': 1}, {'title': 'Two', 'start': 2, 'end': 2}]
        generator = CardGenerator()
        replies = [json.dumps({'cards': [basic(f'Question {name} about it?', name, FACTS[0]) for name in ('red', 'green', 'blue')]}),
                   json.dumps({'cards': [basic('What is beta?', 'b', FACTS[1])]}), '{"best": [3, 1]}']
        with mock.patch.object(generator, 'request', lambda *_args: replies.pop(0) if replies else '{}'):
            result = generator.generate([paged_source(FACTS[:2], chapters)], 'basic', 'auto', 2)
        self.assertEqual([card['source']['chapter'] for card in result['cards']], ['One', 'Two'])

    def test_whole_material_is_read_before_giving_up(self):
        generator = CardGenerator()
        answers = {'1 fact': basic(quote=FACTS[0]), '9 fact': basic('What is beta?', 'b', FACTS[1])}
        pages = [f'{n} fact. {FACTS[0] if n == 1 else FACTS[1] if n == 9 else ""} ' + 'filler ' * 600 for n in range(1, 11)]

        def request(_output, _system, user, *_args):
            found = [card for mark, card in answers.items() if f'\n{mark}' in user]
            return json.dumps({'cards': found})

        with mock.patch.object(generator, 'request', request):
            result = generator.generate([paged_source(pages)], 'basic', 'auto', 3)
        self.assertEqual([card['source']['page'] for card in result['cards']], [1, 9])
        self.assertEqual((result['parts_used'], result['parts_total']), (10, 10))

    def test_finishing_early_keeps_the_cards(self):
        generator = CardGenerator()

        def request(*_args):
            generator.finish()
            return json.dumps({'cards': [basic()]})

        with mock.patch.object(generator, 'request', request):
            result = generator.generate([paged_source(FACTS)], 'basic', 'auto', 5)
        self.assertEqual((len(result['cards']), result['finished_early'], result['warning']), (1, True, None))

    def test_model_sees_the_end_of_the_previous_passage(self):
        chunks = build_chunks([paged_source(['a' * 4000 + ' ending', 'b' * 4000])])
        self.assertTrue(previous_text(chunks, 1).endswith('ending'))
        self.assertEqual(previous_text(chunks, 0), '')


class CardRulesTest(unittest.TestCase):
    def test_parse_cards(self):
        self.assertEqual(parse_cards('<think>[1]</think>```json\n{"cards": [{"a": 1}]}\n```'), [{'a': 1}])
        self.assertEqual(parse_cards('{"cards": [{"a": 1}, {"b": '), [{'a': 1}])
        self.assertEqual(parse_cards('{"cards": []}'), [])
        self.assertIsNone(parse_cards('nothing'))

    def test_quote_decides_the_page(self):
        passages = [{'file': 'a.pdf', 'page': n, 'chapter': '', 'text': text} for n, text in enumerate(FACTS[:3], 1)]
        card = make_card('basic', basic(quote='fact number  GAMMA describes', passage=1), passages)
        self.assertEqual(card['source']['page'], 3)
        self.assertIsNone(locate('the', passages))
        self.assertIsNone(locate('Something that is not in there at all', passages))

    def test_reworded_question_with_the_same_answer_is_a_duplicate(self):
        def key(front, back):
            return card_key({'front': front, 'back': back})

        known = [key('Gdzie w chloroplastach przebiega faza jasna fotosyntezy?', 'W błonach tylakoidów')]
        self.assertTrue(is_duplicate(key('Gdzie przebiega faza jasna fotosyntezy?', 'W błonach tylakoidów.'), known))
        self.assertFalse(is_duplicate(key('Gdzie przebiega faza ciemna fotosyntezy?', 'W stromie'), known))

    def test_build_cloze(self):
        self.assertEqual(build_cloze('Cats eat fish and cats sleep', ['fish', 'Cats']), '{{c1::Cats}} eat {{c2::fish}} and cats sleep')
        self.assertEqual(build_cloze('ATP is {{c1::energy}}', []), 'ATP is {{c1::energy}}')
        self.assertIsNone(build_cloze('energy', ['energy']))
        self.assertIsNone(build_cloze('ATP is energy', ['missing']))

    def test_cards_are_spread_over_long_material(self):
        chunks = build_chunks([paged_source(['x' * 4000] * 20)])
        self.assertEqual(len(chunks), 20)
        self.assertEqual(plan(chunks, [0] * 20, 5), [(0, 1), (4, 1), (8, 1), (12, 1), (16, 1)])
        self.assertNotIn(0, [index for index, _ in plan(chunks, [1] + [0] * 19, 5)])

    def test_partial_result_survives_a_failure(self):
        generator = CardGenerator()
        replies = [json.dumps({'cards': [basic()]})]

        def request(*_args):
            if not replies:
                raise CodedError('err_anki_llm_offline')
            return replies.pop()

        with mock.patch.object(generator, 'request', request):
            result = generator.generate([paged_source([FACTS[0]])], 'basic', 'auto', 3)
        self.assertEqual((len(result['cards']), result['warning']), (1, 'err_anki_llm_offline'))


class ExportTest(AppCase):
    SOURCE = {'file': 'a <b>.pdf', 'page': 3}

    def export(self, cards, **extra):
        return self.client.post('/api/anki/export', json={'cards': cards, 'deck_name': 'Biologia: część 1', 'ui_language': 'pl', **extra})

    def test_deck_leaves_no_copy_in_the_temporary_folder(self):
        before = set(os.listdir(tempfile.gettempdir()))
        package = self.download(self.export([{'type': 'basic', 'front': 'Pytanie', 'back': 'Odpowiedź', 'source': self.SOURCE}]))
        self.assertEqual(set(os.listdir(tempfile.gettempdir())) - before, set())
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            self.assertEqual(sorted(archive.namelist()), ['collection.anki2', 'media'])

    def download(self, response):
        self.assertEqual(response.status_code, 200, response.get_json())
        with self.client.get(response.get_json()['data']['download_url']) as result:
            self.assertEqual(result.status_code, 200)
            return result.get_data()

    def read_collection(self, package):
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(json.loads(archive.read('media')), {})
            path = self.folder / 'collection.anki2'
            path.write_bytes(archive.read('collection.anki2'))
        with contextlib.closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            notes = [fields.split('\x1f') for (fields,) in db.execute('SELECT flds FROM notes ORDER BY id')]
            cards = db.execute('SELECT count(*) FROM cards').fetchone()[0]
            decks, models = (json.loads(value) for value in db.execute('SELECT decks, models FROM col').fetchone())
        return notes, cards, decks, models

    def test_basic_package(self):
        cards = [{'type': 'basic', 'front': 'Czy 1 < 2?', 'back': 'Tak\n& zawsze', 'source': self.SOURCE}]
        notes, count, decks, models = self.read_collection(self.download(self.export(cards)))
        self.assertEqual(notes, [['Czy 1 &lt; 2?', 'Tak<br>&amp; zawsze', 'a &lt;b&gt;.pdf, s. 3']])
        self.assertEqual(count, 1)
        self.assertIn('Biologia: część 1', [deck['name'] for deck in decks.values()])
        self.assertEqual([field['name'] for field in models[str(anki_export.BASIC_MODEL_ID)]['flds']], ['Front', 'Back', 'Source'])
        job = self.client.get('/api/jobs').get_json()['data']['jobs'][0]
        self.assertEqual((job['kind'], job['dst'], job['file_available']), ('anki', 'apkg', True))

    def test_cloze_package_makes_a_card_per_gap(self):
        cards = [{'type': 'cloze', 'text': '{{c1::ATP}} powstaje w {{c2::mitochondrium}}', 'source': {}}]
        notes, count, _decks, models = self.read_collection(self.download(self.export(cards)))
        self.assertEqual(notes, [['{{c1::ATP}} powstaje w {{c2::mitochondrium}}', '']])
        self.assertEqual(count, 2)
        self.assertEqual(models[str(anki_export.CLOZE_MODEL_ID)]['type'], 1)

    def test_chapters_become_subdecks(self):
        cards = [{'type': 'basic', 'front': title or 'None', 'back': 'x', 'source': {'file': 'a', 'chapter': title}} for title in ('Część::1', 'Część 2', '')]
        _notes, count, decks, _models = self.read_collection(self.download(self.export(cards, by_chapter=True)))
        self.assertEqual(count, 3)
        names = {deck['name'] for deck in decks.values()}
        self.assertLessEqual({'Biologia: część 1', 'Biologia: część 1::Część:1', 'Biologia: część 1::Część 2'}, names)

    def test_csv(self):
        cards = [{'type': 'basic', 'front': 'A, "b"', 'back': 'C\nd', 'source': self.SOURCE}]
        lines = self.download(self.export(cards, format='csv')).decode('utf-8')
        header = '#separator:Comma\n#html:false\n#columns:Front,Back,Source,Tags\n#tags column:4\n'
        self.assertTrue(lines.startswith(header), lines)
        self.assertEqual(list(csv.reader(io.StringIO(lines[len(header):], newline=''))), [['A, "b"', 'C\nd', 'a <b>.pdf, s. 3', 'strona::3']])

    def test_csv_with_formulas_and_formatting(self):
        rows = lambda cards: list(csv.reader(io.StringIO(self.download(self.export(cards, format='csv')).decode('utf-8'), newline='')))
        card = {'type': 'basic', 'front': 'Wzór na $E$?', 'back': '$$E = mc^2$$', 'source': self.SOURCE}
        found = rows([card])
        self.assertEqual((found[1], found[4][:3]), (['#html:false'], ['Wzór na \\(E\\)?', '\\[E = mc^2\\]', 'a <b>.pdf, s. 3']))
        found = rows([card, {**card, 'front': '**Ważne** & krótkie?'}])
        self.assertEqual((found[1], found[5][0], found[5][2]), (['#html:true'], '<b>Ważne</b> &amp; krótkie?', 'a &lt;b&gt;.pdf, s. 3'))

    def test_formulas_and_gaps_reach_the_package(self):
        cards = [{'type': 'cloze', 'text': 'To {{c1::$\\frac{a}{b^{2}}$}} i **tyle**.', 'source': self.SOURCE}]
        notes, *_rest = self.read_collection(self.download(self.export(cards)))
        self.assertIn('To {{c1::\\(\\frac{a}{b^{2} }\\)}} i <b>tyle</b>.', str(notes[0]).replace('\\\\', '\\'))

    def test_incomplete_cards_are_pointed_out(self):
        cards = [
            {'type': 'basic', 'front': 'A', 'back': 'B'}, {'type': 'basic', 'front': 'A', 'back': ' '},
            {'type': 'cloze', 'text': 'no gap'}, {'type': 'cloze', 'text': '{{c1::a}} and {{c2:broken'},
        ]
        self.assertEqual(self.assertError(self.export(cards), 'err_anki_card_invalid')['details']['indexes'], [1, 2, 3])
        self.assertError(self.export([]), 'err_anki_nothing_to_export')


class PdfToolsHandoffTest(AppCase):
    def process(self, **payload):
        with open(FIXTURES / 'pe_test.pdf', 'rb') as handle:
            file_id = self.client.post('/api/upload', data={'file': (handle, 'pe_test.pdf')}).get_json()['data']['file_id']
        url = '/api/convert' if 'output_format' in payload else '/api/pdf/process'
        job_id = self.client.post(url, json={'file_id': file_id, **payload}).get_json()['data']['job_id']
        self.assertEqual(self.wait(f'/api/status/{job_id}')['status'], 'completed')
        return job_id

    def test_saved_pdf_becomes_the_selected_material(self):
        job_id = self.process(tool='metadata', options={'title': 'T'})
        source = self.client.post('/api/anki/sources', json={'job_id': job_id}).get_json()['data']
        self.assertEqual((source['filename'], source['status'], source['kind']), ('pe_test_metadata.pdf', 'ready', 'pdf'))
        self.assertEqual(other_browser(self.app).post('/api/anki/sources', json={'job_id': job_id}).status_code, 404)

    def test_converted_text_keeps_a_readable_name(self):
        job_id = self.process(output_format='txt')
        source = self.client.post('/api/anki/sources', json={'job_id': job_id}).get_json()['data']
        self.assertEqual((source['filename'], source['status']), ('pe_test.txt', 'ready'))

    def test_open_file_and_its_split_points_are_handed_over(self):
        with open(FIXTURES / 'pe_test.pdf', 'rb') as handle:
            file_id = self.client.post('/api/upload', data={'file': (handle, 'pe_test.pdf')}).get_json()['data']['file_id']
        starts = [{'start': 0, 'title': 'Pierwsza'}, {'start': 1, 'title': 'Druga'}]
        source = self.client.post('/api/anki/sources', json={'file_id': file_id, 'chapters': starts}).get_json()['data']
        self.assertEqual([c['title'] for c in source['chapters']], ['Pierwsza', 'Druga'])
        self.assertEqual(source['filename'], 'pe_test.pdf')
        self.assertEqual(other_browser(self.app).post('/api/anki/sources', json={'file_id': file_id}).status_code, 404)

    def test_unsupported_result_is_explained(self):
        job_id = self.process(output_format='html')
        self.assertError(self.client.post('/api/anki/sources', json={'job_id': job_id}), 'err_anki_format')

    def test_shortcut_is_on_the_pdf_page(self):
        page = self.client.get('/pdf').get_data(as_text=True)
        self.assertIn('id="pdfResultCards"', page)
        self.assertIn('id="chaptersCards"', page)
        script = (ROOT / 'app/static/js/pdf-tools-view.js').read_text(encoding='utf-8')
        self.assertIn('/anki?job=${encodeURIComponent(', script)
        self.assertIn("'flashcards'", script)


class ExtensionHandoffTest(AppCase):
    def test_page_text_from_the_extension_opens_in_anki(self):
        text = 'Fotosynteza\n\n' + 'Rośliny zamieniają światło w energię chemiczną w chloroplastach. ' * 20
        upload = self.upload('Fotosynteza.txt', text.encode('utf-8'))
        self.assertEqual(upload.status_code, 200, upload.get_json())
        file_id = upload.get_json()['data']['file_id']
        source = self.client.post('/api/anki/sources', json={'file_id': file_id}).get_json()['data']
        self.assertEqual((source['filename'], source['status'], source['kind']), ('Fotosynteza.txt', 'ready', 'txt'))
        self.assertEqual(other_browser(self.app).post('/api/anki/sources', json={'file_id': file_id}).status_code, 404)

    def test_pdf_from_the_extension_opens_in_pdf_tools(self):
        data = (FIXTURES / 'pe_test.pdf').read_bytes()
        upload = self.client.post('/api/upload', data={'file': (io.BytesIO(data), 'pe_test.pdf')}).get_json()['data']
        self.assertEqual(upload['size'], len(data))
        info = self.client.post('/api/pdf/info', json={'file_id': upload['file_id']}).get_json()
        self.assertTrue(info['success'], info)
        self.assertIn("get('file')", (ROOT / 'app/static/js/pdf-tools.js').read_text(encoding='utf-8'))

    def test_image_from_the_extension_is_compressed_to_the_chosen_level(self):
        image = Image.effect_noise((900, 700), 90).convert('RGB')
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        upload = self.client.post('/api/upload', data={'file': (io.BytesIO(buffer.getvalue()), 'szum.png')}).get_json()['data']
        target = round(upload['size'] / 1048576 * 0.45, 2)
        job_id = self.client.post('/api/compress', json={'file_id': upload['file_id'], 'target_size_mb': target}).get_json()['data']['job_id']
        for _ in range(600):
            status = self.client.get(f'/api/status/{job_id}').get_json()['data']
            if status['status'] not in ('compressing', 'processing'):
                break
            time.sleep(0.05)
        self.assertEqual(status['status'], 'completed', status)
        download = self.client.get(f'/api/download/{job_id}')
        self.assertEqual(download.status_code, 200)
        self.assertLess(len(download.data), upload['size'])


class EnvScriptTest(unittest.TestCase):
    def run_script(self, content):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '.env'
            if content is not None:
                path.write_bytes(content)
            result = set_model.set_variable(path, 'LLM_MODEL', 'new/model', set_model.ROLES)
            self.assertEqual(os.listdir(folder), ['.env'])
            return (*result, path.read_bytes())

    def test_other_entries_stay_untouched(self):
        self.assertEqual(self.run_script(None), ('added', [], b'LLM_MODEL=new/model\n'))
        self.assertEqual(
            self.run_script(b'# note\r\nTOKEN="a=b\\1"'),
            ('added', [], b'# note\r\nTOKEN="a=b\\1"\r\nLLM_MODEL=new/model\r\n'),
        )
        self.assertEqual(
            self.run_script(b'A=1\nLLM_MODEL = old\nMY_LLM_MODEL=x\n'),
            ('updated', [], b'A=1\nLLM_MODEL=new/model\nMY_LLM_MODEL=x\n'),
        )

    def test_old_settings_for_single_tasks_are_removed(self):
        self.assertEqual(
            self.run_script(b'LLM_TEXT_MODEL=old\r\nLLM_OCR_MODEL=eyes\r\nTOKEN=1\r\nLLM_ANKI_MODEL=old'),
            ('added', ['LLM_TEXT_MODEL', 'LLM_ANKI_MODEL'], b'LLM_OCR_MODEL=eyes\r\nTOKEN=1\r\nLLM_MODEL=new/model\r\n'),
        )

    def test_output_never_contains_the_file(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(output):
            (Path(folder) / '.env').write_text('TOKEN=secret-value\nLLM_TEXT_MODEL=old\n')
            with mock.patch.object(set_model, '__file__', str(Path(folder) / 'scripts' / 'set_model.py')):
                self.assertEqual(set_model.main([]), 0)
        self.assertEqual(output.getvalue(), 'LLM_MODEL: added\nLLM_TEXT_MODEL: removed\n')


if __name__ == '__main__':
    unittest.main()
