import contextlib
import csv
import io
import json
import os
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

import fitz
from PIL import Image, ImageDraw, ImageFont

from app.config import Config
from app.services import anki_export
from app.services.anki_cards import CardGenerator, build_chunks, build_cloze, locate, make_card, parse_cards, plan
from app.services.anki_source import AnkiError
from app.services.job_registry import registry
from app.services.llm import DEFAULT_ANKI_MODEL, LLMService
from app.services.ocr import OcrPage, OCRService
from scripts import set_anki_model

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


def pdf_bytes(pages, password=None):
    with fitz.open() as doc:
        for text in pages:
            page = doc.new_page()
            if text is None:
                image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 80), False)
                image.clear_with(200)
                page.insert_image(page.rect, pixmap=image)
            elif text:
                page.insert_textbox(page.rect + (40, 40, -40, -40), text)
        options = {'encryption': fitz.PDF_ENCRYPT_AES_256, 'user_pw': password, 'owner_pw': password} if password else {}
        return doc.tobytes(**options)


def png_bytes(text='', size=(900, 220)):
    image = Image.new('RGB', size, 'white')
    if text:
        ImageDraw.Draw(image).text((30, 70), text, fill='black', font=ImageFont.load_default(56))
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


class FakeModel:
    def __init__(self, replies, models=(DEFAULT_ANKI_MODEL,), status=200):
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
        os.environ.pop('LLM_ANKI_MODEL', None)
        LLMService._models_cache['checked'] = False
        return self

    def __exit__(self, *args):
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        LLMService._models_cache['checked'] = False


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
        error = self.assertError(self.upload('slides.pptx', b'data'), 'err_anki_format')
        self.assertEqual(error['details'], {'name': 'slides.pptx', 'format': 'PPTX'})
        for name in ('broken.pdf', 'broken.docx', 'broken.png'):
            self.assertError(self.upload(name, b'not really a file'), 'err_anki_damaged')
        self.assertError(self.upload('locked.pdf', pdf_bytes([FACTS[0]], 'secret')), 'err_pdf_password')
        leftovers = [path for path in (self.folder / 'uploads').iterdir() if path.read_bytes() == b'not really a file']
        self.assertEqual(leftovers, [])

    def test_sources_belong_to_one_browser(self):
        file_id = self.source('a.txt', b'Some text here')['file_id']
        other = self.app.test_client()
        self.assertEqual(self.client.get(f'/api/anki/sources/{file_id}').status_code, 200)
        self.assertEqual(other.get(f'/api/anki/sources/{file_id}').status_code, 404)
        self.assertEqual(other.post('/api/anki/generate', json={'file_ids': [file_id]}).status_code, 404)

    def test_page_lists_supported_formats(self):
        page = self.client.get('/anki').get_data(as_text=True)
        self.assertIn('accept=".pdf,.docx,.txt,', page)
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
        self.assertEqual(job['result']['cards'][0]['source'], {'file': 'mixed.pdf', 'page': 2})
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

    def test_default_model_comes_from_the_environment(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('LLM_ANKI_MODEL', None)
            self.assertEqual(LLMService.anki_model(), 'google/gemma-4-26b-a4b-qat')
            os.environ['LLM_ANKI_MODEL'] = 'other/model'
            self.assertEqual(LLMService.anki_model(), 'other/model')

    def test_cards_keep_their_source_and_hide_reasoning(self):
        job, model = self.generate([[basic()]])
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(job['result']['cards'], [{
            'type': 'basic', 'front': 'What is alpha?', 'back': 'The first element',
            'source': {'file': 'Notatki', 'page': None}, 'quote': FACTS[0],
        }])
        self.assertNotIn('REASONING', json.dumps(job))
        request = model.requests[0]
        self.assertEqual((request['model'], request['reasoning_effort']), (DEFAULT_ANKI_MODEL, 'none'))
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
        self.assertEqual(error['details']['model'], DEFAULT_ANKI_MODEL)
        with FakeModel([], status=500):
            job = self.run_job('/api/anki/generate', payload)
        self.assertEqual(job['error']['code'], 'err_anki_model_failed')
        self.assertNotIn('secret', json.dumps(job))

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


class CardRulesTest(unittest.TestCase):
    def test_parse_cards(self):
        self.assertEqual(parse_cards('<think>[1]</think>```json\n{"cards": [{"a": 1}]}\n```'), [{'a': 1}])
        self.assertEqual(parse_cards('{"cards": [{"a": 1}, {"b": '), [{'a': 1}])
        self.assertEqual(parse_cards('{"cards": []}'), [])
        self.assertIsNone(parse_cards('nothing'))

    def test_quote_decides_the_page(self):
        passages = [{'file': 'a.pdf', 'page': n, 'text': text} for n, text in enumerate(FACTS[:3], 1)]
        card = make_card('basic', basic(quote='fact number  GAMMA describes', passage=1), passages)
        self.assertEqual(card['source']['page'], 3)
        self.assertIsNone(locate('the', passages))
        self.assertIsNone(locate('Something that is not in there at all', passages))

    def test_build_cloze(self):
        self.assertEqual(build_cloze('Cats eat fish and cats sleep', ['fish', 'Cats']), '{{c1::Cats}} eat {{c2::fish}} and cats sleep')
        self.assertEqual(build_cloze('ATP is {{c1::energy}}', []), 'ATP is {{c1::energy}}')
        self.assertIsNone(build_cloze('energy', ['energy']))
        self.assertIsNone(build_cloze('ATP is energy', ['missing']))

    def test_cards_are_spread_over_long_material(self):
        chunks = build_chunks([{'name': 'a', 'segments': [{'page': n, 'text': 'x' * 4000} for n in range(1, 21)]}])
        self.assertEqual(len(chunks), 20)
        self.assertEqual(plan(chunks, [0] * 20, 5), [(0, 1), (4, 1), (8, 1), (12, 1), (16, 1)])
        self.assertNotIn(0, [index for index, _ in plan(chunks, [1] + [0] * 19, 5)])

    def test_partial_result_survives_a_failure(self):
        generator = CardGenerator()
        replies = [json.dumps({'cards': [basic()]})]

        def request(*_args):
            if not replies:
                raise AnkiError('err_anki_llm_offline')
            return replies.pop()

        with mock.patch.object(generator, 'request', request):
            result = generator.generate([{'name': 'a', 'segments': [{'page': 1, 'text': FACTS[0]}]}], 'basic', 'auto', 3)
        self.assertEqual((len(result['cards']), result['warning']), (1, 'err_anki_llm_offline'))


class ExportTest(AppCase):
    SOURCE = {'file': 'a <b>.pdf', 'page': 3}

    def export(self, cards, **extra):
        return self.client.post('/api/anki/export', json={'cards': cards, 'deck_name': 'Biologia: część 1', 'ui_language': 'pl', **extra})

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

    def test_csv(self):
        cards = [{'type': 'basic', 'front': 'A, "b"', 'back': 'C\nd', 'source': self.SOURCE}]
        lines = self.download(self.export(cards, format='csv')).decode('utf-8')
        header = '#separator:Comma\n#html:false\n#columns:Front,Back,Source\n'
        self.assertTrue(lines.startswith(header), lines)
        self.assertEqual(list(csv.reader(io.StringIO(lines[len(header):], newline=''))), [['A, "b"', 'C\nd', 'a <b>.pdf, s. 3']])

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
        self.assertEqual(self.app.test_client().post('/api/anki/sources', json={'job_id': job_id}).status_code, 404)

    def test_converted_text_keeps_a_readable_name(self):
        job_id = self.process(output_format='txt')
        source = self.client.post('/api/anki/sources', json={'job_id': job_id}).get_json()['data']
        self.assertEqual((source['filename'], source['status']), ('pe_test.txt', 'ready'))

    def test_unsupported_result_is_explained(self):
        job_id = self.process(output_format='html')
        self.assertError(self.client.post('/api/anki/sources', json={'job_id': job_id}), 'err_anki_format')

    def test_shortcut_is_on_the_pdf_page(self):
        page = self.client.get('/pdf').get_data(as_text=True)
        self.assertIn('id="pdfResultCards"', page)
        self.assertIn('/anki?job=${encodeURIComponent(', page)


class EnvScriptTest(unittest.TestCase):
    def run_script(self, content):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '.env'
            if content is not None:
                path.write_bytes(content)
            result = set_anki_model.set_variable(path, 'LLM_ANKI_MODEL', 'new/model')
            self.assertEqual(os.listdir(folder), ['.env'])
            return result, path.read_bytes()

    def test_other_entries_stay_untouched(self):
        self.assertEqual(self.run_script(None), ('added', b'LLM_ANKI_MODEL=new/model\n'))
        self.assertEqual(
            self.run_script(b'# note\r\nTOKEN="a=b\\1"'),
            ('added', b'# note\r\nTOKEN="a=b\\1"\r\nLLM_ANKI_MODEL=new/model\r\n'),
        )
        self.assertEqual(
            self.run_script(b'A=1\nLLM_ANKI_MODEL = old\nMY_LLM_ANKI_MODEL=x\n'),
            ('updated', b'A=1\nLLM_ANKI_MODEL=new/model\nMY_LLM_ANKI_MODEL=x\n'),
        )

    def test_output_never_contains_the_file(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(output):
            (Path(folder) / '.env').write_text('TOKEN=secret-value\n')
            with mock.patch.object(set_anki_model, '__file__', str(Path(folder) / 'scripts' / 'set_anki_model.py')):
                self.assertEqual(set_anki_model.main([]), 0)
        self.assertEqual(output.getvalue(), 'LLM_ANKI_MODEL: added\n')


if __name__ == '__main__':
    unittest.main()
