import io
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from app.services import pdf_guard as guards
from app.services.pdf_guard import pdf_guard
from app.utils.exceptions import CodedError
from tests import broken_files as broken
from tests.test_anki import AppCase

FAKE = '''
import json, os, sys, time
print(json.dumps({'event': 'ready'}), flush=True)
for line in sys.stdin:
    path = json.loads(line)['path']
    data = open(path, 'rb').read()
    log = open(sys.argv[0] + '.log', 'a'); log.write(os.path.basename(path) + '\\n'); log.close()
    if b'CRASH' in data or (b'ONCE' in data and not os.path.exists(path + '.seen')):
        open(path + '.seen', 'w').close()
        os._exit(3)
    if b'HANG' in data:
        time.sleep(30)
    for _ in range(30 if b'LONG' in data else 1):
        print(json.dumps({'event': 'page'}), flush=True)
        time.sleep(0.1)
    print(json.dumps({'event': 'done'}), flush=True)
'''


class GuardTest(AppCase):
    def setUp(self):
        super().setUp()
        pdf_guard.stop()
        self.worker = self.folder / 'fake_look.py'
        self.worker.write_text(FAKE, encoding='utf-8')
        Path(f'{self.worker}.log').unlink(missing_ok=True)
        for patch in (mock.patch.object(guards, 'WORKER', self.worker), mock.patch.object(guards, 'STUCK_SECONDS', 1.5)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(pdf_guard.stop)

    def file(self, name, mark=b''):
        path = Path(self.app.config['UPLOAD_FOLDER'], name)
        path.write_bytes(broken.pdf() + b'\n%' + mark)
        return str(path)

    def looked(self):
        return Path(f'{self.worker}.log').read_text().split()

    def test_a_file_that_kills_the_reader_never_reaches_the_program(self):
        with self.assertRaises(CodedError) as caught:
            pymupdf.open(self.file('zly.pdf', b'CRASH'))
        self.assertEqual((caught.exception.code, self.looked()), ('err_pdf_damaged', ['zly.pdf'] * 2))
        with pymupdf.open(self.file('dobry.pdf')) as doc:
            self.assertGreater(doc.page_count, 0)
        with self.assertRaises(CodedError):
            pymupdf.open(str(Path(self.app.config['UPLOAD_FOLDER'], 'zly.pdf')))
        self.assertEqual(self.looked(), ['zly.pdf', 'zly.pdf', 'dobry.pdf'])

    def test_a_file_that_hangs_is_refused(self):
        with self.assertRaises(CodedError) as caught:
            pymupdf.open(self.file('wisi.pdf', b'HANG'))
        self.assertEqual((caught.exception.code, len(self.looked())), ('err_pdf_damaged', 1))

    def test_one_accident_is_not_the_fault_of_the_file(self):
        with pymupdf.open(self.file('raz.pdf', b'ONCE')) as doc:
            self.assertGreater(doc.page_count, 0)

    def test_a_long_good_file_does_not_wait_for_the_end(self):
        began = time.monotonic()
        with pymupdf.open(self.file('dlugi.pdf', b'LONG')):
            self.assertLess(time.monotonic() - began, 2.8)

    def test_work_on_one_file_looks_at_it_once(self):
        sent = self.client.post('/api/upload', data={'file': (io.BytesIO(broken.pdf()), 'umowa.pdf')}, content_type='multipart/form-data').get_json()
        for _ in range(3):
            found = self.client.post('/api/pdf/edit/search', json={'file_id': sent['data']['file_id'], 'ops': [], 'query': 'a'})
            self.assertEqual(found.status_code, 200)
            time.sleep(0.02)
        self.assertEqual(len(self.looked()), 1)

    def test_our_own_files_are_not_looked_at(self):
        path = self.folder / 'wlasny.pdf'
        path.write_bytes(broken.pdf())
        pymupdf.open(str(path)).close()
        pymupdf.open(stream=path.read_bytes(), filetype='pdf').close()
        self.assertFalse(Path(f'{self.worker}.log').exists())

    def test_when_the_reader_cannot_start_work_goes_on(self):
        self.worker.write_text('raise SystemExit(1)', encoding='utf-8')
        pymupdf.open(self.file('dobry.pdf')).close()

    def test_the_page_says_that_the_file_is_damaged_and_lives_on(self):
        data = broken.pdf() + b'\n%CRASH'
        sent = self.client.post('/api/upload', data={'file': (io.BytesIO(data), 'zly.pdf')}, content_type='multipart/form-data').get_json()
        answer = self.client.post('/api/anki/sources', data={'file': (io.BytesIO(data), 'zly.pdf')}, content_type='multipart/form-data')
        self.assertEqual((answer.status_code, answer.get_json()['error']['code']), (400, 'err_anki_damaged'), sent)
        self.assertEqual(self.client.get('/api/jobs').status_code, 200)


class RealReaderTest(AppCase):
    def test_every_kind_of_damaged_pdf_ends_with_an_answer(self):
        whole = broken.pdf(True)
        files = {'caly': whole, 'pol': broken.cut(whole, 0.5), 'poczatek': whole[:200], 'smieci': b'%PDF-1.7\n' + os.urandom(5000), 'pusty': b''}
        for name, data in files.items():
            path = Path(self.app.config['UPLOAD_FOLDER'], f'{name}.pdf')
            path.write_bytes(data)
            look = pdf_guard.expect(str(path))
            self.assertTrue(look.done.wait(20), name)
            self.assertEqual(look.bad, '', name)
            os.remove(path)


if __name__ == '__main__':
    unittest.main()
