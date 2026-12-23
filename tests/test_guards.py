import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from flask import Flask

from app.services.settings import SettingsStore
from app.services.video_downloader import DownloadProgress
from app.utils.guarded_proxy import GuardedProxy
from app.utils.logs import LogFile, private_text
from tests.test_anki import AppCase, pdf_bytes


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f'{self.path} {self.headers.get("X-Test")}'.encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class GuardedProxyTest(unittest.TestCase):
    def setUp(self):
        self.site = ThreadingHTTPServer(('127.0.0.1', 0), Site)
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        with mock.patch('urllib.request.getproxies', return_value={}):
            self.proxy = GuardedProxy().address()

    def fetch(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({'http': self.proxy}))
        request = urllib.request.Request(f'http://127.0.0.1:{self.site.server_port}/a?b=1', headers={'X-Test': 'yes'})
        with opener.open(request, timeout=10) as response:
            return response.read()

    def connect(self):
        host, port = self.proxy.removeprefix('http://').split(':')
        client = socket.create_connection((host, int(port)), timeout=10)
        self.addCleanup(client.close)
        client.sendall(f'CONNECT 127.0.0.1:{self.site.server_port} HTTP/1.1\r\n\r\n'.encode())
        return client, client.recv(1000)

    def test_private_addresses_are_refused(self):
        with mock.patch.dict(os.environ, {'OMNICONV_ALLOW_PRIVATE_URLS': ''}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.fetch()
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()
            self.assertIn(b'403', self.connect()[1])

    def test_allowed_addresses_pass_through(self):
        with mock.patch.dict(os.environ, {'OMNICONV_ALLOW_PRIVATE_URLS': '1'}):
            self.assertEqual(self.fetch(), b'/a?b=1 yes')
            client, answer = self.connect()
            self.assertIn(b' 200 ', answer)
            client.sendall(b'GET /tunnel HTTP/1.0\r\n\r\n')
            data = b''
            while chunk := client.recv(1000):
                data += chunk
            self.assertIn(b'/tunnel None', data)


class LogTest(unittest.TestCase):
    def test_private_parts_are_left_out(self):
        for text, expected in (
            ('"GET /connect?code=ABCD1234 HTTP/1.1" 200', '"GET /connect?… HTTP/1.1" 200'),
            ('failed https://user:pass@x.example/a/b?token=1 now', 'failed https://x.example/… now'),
            ('at http://localhost:5000', 'at http://localhost:5000'),
            ('\x1b[31mred\x1b[0m', 'red'),
        ):
            with self.subTest(text):
                self.assertEqual(private_text(text), expected)

    def test_log_is_changed_for_a_new_one_while_running(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'x.log')
            log = LogFile(path, limit=100)
            for number in range(20):
                log.write(f'line {number} {"x" * 20}\n')
            log._file.close()
            self.assertLess(os.path.getsize(path), 200)
            self.assertTrue(os.path.exists(path + '.old'))
            self.assertIn('line 19', Path(path).read_text(encoding='utf-8'))


class SettingsStoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / 'settings.json'
        self.app = Flask(__name__)
        self.app.config['DATA_FOLDER'] = folder.name

    def store(self):
        store = SettingsStore()
        store.init_app(self.app)
        return store

    def test_new_install_keeps_other_devices_out(self):
        store = self.store()
        self.assertEqual((store.get('lan_access'), store.get('tailnet_access'), store.get('extensions')), (False, False, []))

    def test_old_plain_secrets_are_moved_and_protected(self):
        self.file.write_text(json.dumps({'access_code': 'OLDCODE2', 'secret': 'topsecret', 'tailnet_access': True}), encoding='utf-8')
        store = self.store()
        self.assertEqual((store.get('access_code'), store.get('secret'), store.get('tailnet_access')), ('OLDCODE2', 'topsecret', True))
        self.assertEqual(self.store().get('access_code'), 'OLDCODE2')
        for path in self.folder.iterdir():
            if os.name == 'nt' or path.suffix != '.bin':
                self.assertNotIn(b'OLDCODE2', path.read_bytes(), path.name)
                self.assertNotIn(b'topsecret', path.read_bytes(), path.name)

    def test_damaged_file_is_kept_and_the_copy_is_used(self):
        store = self.store()
        store.update(retention_hours=72)
        store.update(lan_access=True)
        code = store.get('access_code')
        self.file.write_text('{"broken', encoding='utf-8')
        with self.assertLogs('app.services.settings', 'ERROR'):
            restored = self.store()
        self.assertEqual((restored.get('retention_hours'), restored.get('access_code')), (72, code))
        self.assertEqual((self.folder / 'settings.json.broken').read_text(encoding='utf-8'), '{"broken')


class OddValuesTest(AppCase):
    def test_a_list_in_place_of_a_name_is_refused_kindly(self):
        file_id = self.source('a.pdf', pdf_bytes(['Tekst na stronie.']))['file_id']
        for path, data in (
            ('/api/compress', {'mode': []}), ('/api/anki/generate', {'file_ids': [file_id], 'language': {}}), ('/api/anki/card', {'action': []}),
            ('/api/pdf/private', {'kinds': 5}), ('/api/pdf/chapters', {'level': float('inf')}), ('/api/pdf/edit/ai', {'text': 'a', 'mode': []}),
        ):
            with self.subTest(path=path):
                self.assertIn(self.client.post(path, json={'file_id': file_id, **data}).status_code, (400, 503))


class ProgressTest(unittest.TestCase):
    def test_bar_never_goes_back(self):
        meter, seen = DownloadProgress(), []
        info = {'requested_formats': [{}, {}]}
        for _ in range(2):
            for done in (0, 50, 100):
                seen.append(meter.update({'status': 'downloading', 'downloaded_bytes': done, 'total_bytes': 100, 'info_dict': info}))
            seen.append(meter.update({'status': 'finished', 'info_dict': info}))
        self.assertEqual(seen, sorted(seen))
        self.assertEqual((seen[1], seen[3], seen[-1]), (23.75, 47.5, 95))


if __name__ == '__main__':
    unittest.main()
