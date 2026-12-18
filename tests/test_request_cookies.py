import glob
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from unittest import mock

from tests.test_anki import AppCase

SECRET = 'FedAuth=secret-session'
PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


class SignedInSite(BaseHTTPRequestHandler):
    def do_GET(self):
        if SECRET not in (self.headers.get('Cookie') or ''):
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/pdf')
        self.send_header('Content-Disposition', 'attachment; filename="raport.pdf"')
        self.send_header('Content-Length', str(len(PDF)))
        self.end_headers()
        self.wfile.write(PDF)

    def do_HEAD(self):
        self.do_GET()

    def log_message(self, *args):
        pass


def cookie_text(host):
    return f'#HttpOnly_{host}\tFALSE\t/\tFALSE\t0\tFedAuth\tsecret-session\n'


def leftover_cookie_files():
    return set(glob.glob(os.path.join(tempfile.gettempdir(), 'oc_cookies_*')))


class RequestCookiesTest(AppCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private = mock.patch.dict(os.environ, {'OMNICONV_ALLOW_PRIVATE_URLS': '1'})
        cls.private.start()
        cls.site = ThreadingHTTPServer(('127.0.0.1', 0), SignedInSite)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.site.server_port}/sites/team/raport.pdf'

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        cls.site.server_close()
        cls.private.stop()
        super().tearDownClass()

    def test_info_without_cookies_asks_for_a_sign_in(self):
        response = self.client.post('/api/sharepoint/info', json={'url': self.url})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['category'], 'auth')

    def test_cookies_sent_with_the_request_sign_in_once(self):
        before = leftover_cookie_files()
        info = self.client.post('/api/sharepoint/info', json={'url': self.url, 'cookies': cookie_text('127.0.0.1')}).get_json()
        self.assertTrue(info['success'], info)
        self.assertEqual((info['kind'], info['has_cookies']), ('file', True))
        self.assertEqual(self.client.get('/api/sharepoint/cookies').get_json()['present'], False)
        self.assertEqual(leftover_cookie_files() - before, set())

    def test_download_with_cookies_saves_the_file_and_forgets_them(self):
        before = leftover_cookie_files()
        job = self.client.post('/api/sharepoint/download', json={
            'url': self.url, 'mode': 'file', 'cookies': cookie_text('127.0.0.1'),
        }).get_json()
        self.assertTrue(job['success'], job)
        for _ in range(200):
            status = self.client.get(f"/api/sharepoint/status/{job['job_id']}").get_json()
            if status['status'] in ('completed', 'error'):
                break
            time.sleep(0.05)
        self.assertEqual(status['status'], 'completed', status)
        self.assertEqual(self.client.get(f"/api/sharepoint/download-file/{job['job_id']}").data, PDF)
        self.assertEqual(leftover_cookie_files() - before, set())

    def test_text_that_is_not_cookies_is_ignored(self):
        response = self.client.post('/api/sharepoint/info', json={'url': self.url, 'cookies': 'nie cookies'})
        self.assertEqual(response.get_json()['category'], 'auth')

    def test_private_addresses_are_blocked_by_default(self):
        with mock.patch.dict(os.environ, {'OMNICONV_ALLOW_PRIVATE_URLS': '0'}):
            for route in ('/api/sharepoint/info', '/api/sharepoint/download', '/api/youtube/info', '/api/youtube/download'):
                response = self.client.post(route, json={'url': self.url, 'mode': 'file'})
                self.assertEqual((response.status_code, response.get_json()['category']), (400, 'invalid_url'), route)
            self.assertEqual(self.client.post('/api/upload-url', json={'url': self.url}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
