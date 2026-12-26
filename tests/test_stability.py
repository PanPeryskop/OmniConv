import http.server
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

from PIL import Image

import run
from app.routes.api_common import conversion_jobs
from app.services.compressor import AudioCompressor, ImageCompressor
from app.services.ffmpeg import probe
from app.services.image import ImageConverter
from app.services.job_registry import registry
from app.services.llm import LLMService
from app.services.llm_queue import TurnCancelled
from app.services.office_links import quiet_objects
from app.services.shutdown import active_jobs, stop_jobs
from app.utils.client import LOCAL_OWNER
from app.utils.processes import stop_tree
from tests.test_anki import AppCase
from tests.test_conversions import ffmpeg
from tests.test_kept_data import FolderCase


class Answers(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({'name': self.server.title}).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        try:
            for number in range(self.server.pieces):
                self.wfile.write(b'event: message.delta\ndata: {"type": "message.delta", "content": "a"}\n\n')
                self.wfile.flush()
                self.server.sent = number + 1
                time.sleep(0.02)
            self.wfile.write(b'data: {"type": "chat.end", "result": {"output": [{"type": "message", "content": "Gotowe"}]}}\n\n')
        except OSError:
            self.server.dropped = True


class ServerCase(unittest.TestCase):
    def serve(self, title='OmniConv', pieces=3):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Answers)
        server.title, server.pieces, server.sent, server.dropped = title, pieces, 0, False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server


class PortTest(ServerCase):
    def test_only_omniconv_counts_as_running(self):
        self.assertTrue(run.is_omniconv(self.serve().server_port))
        self.assertFalse(run.is_omniconv(self.serve('Inny program').server_port))

    def test_a_foreign_program_is_named_and_not_opened(self):
        self.addCleanup(run.free_data)
        with (mock.patch.object(run, 'port_in_use', return_value=True), mock.patch.object(run, 'is_omniconv', return_value=False),
              mock.patch.object(run, 'setup_logging'), mock.patch.object(run, 'record_crashes'), mock.patch.object(run, 'enable_dpi_awareness'), mock.patch.object(run, 'show_message') as shown,
              mock.patch.object(run, 'open_url') as opened, self.assertRaises(SystemExit)):
            run.main()
        self.assertIn(str(run.PORT), shown.call_args[0][0])
        opened.assert_not_called()


class ModelStopTest(ServerCase):
    def service(self, server, stopped):
        service = LLMService(f'http://127.0.0.1:{server.server_port}/api/v1/chat', stopped=stopped)
        for name in ('ensure_model_ready', 'can_think'):
            patch = mock.patch.object(service, name, return_value=False)
            patch.start()
            self.addCleanup(patch.stop)
        return service

    def test_streamed_answer_is_complete(self):
        service = self.service(self.serve(), lambda: False)
        self.assertEqual(service.reply_text(service._send_request({'input': 'x'})), 'Gotowe')

    def test_cancelled_answer_ends_at_once(self):
        server = self.serve(pieces=500)
        service = self.service(server, lambda: server.sent > 5)
        started = time.monotonic()
        with self.assertRaises(TurnCancelled):
            service._send_request({'input': 'x'})
        self.assertLess(time.monotonic() - started, 5)


class CloseTest(AppCase):
    def test_closing_cancels_what_is_running(self):
        worker = mock.Mock()
        job = {'status': 'processing', '_worker': worker}
        worker.cancel.side_effect = lambda: job.update(status='cancelled')
        with mock.patch.dict(conversion_jobs, {'busy': job, 'idle': {'status': 'uploaded'}}, clear=True):
            self.assertEqual(len(active_jobs()), 1)
            stop_jobs(2)
            self.assertEqual(active_jobs(), [])
        self.assertTrue(job['cancel_requested'])


class SuddenEndTest(AppCase):
    def restarted(self):
        registry.init_app(self.app)
        return list(registry.interrupted.values())

    def test_only_a_sudden_end_is_reported(self):
        self.restarted()
        registry.start('lost', LOCAL_OWNER, 'convert', 'umowa.pdf')
        self.assertEqual(self.restarted(), ['umowa.pdf'])
        self.assertEqual(self.restarted(), [])

    def test_closing_leaves_no_work_marked_as_running(self):
        registry.start('slow', LOCAL_OWNER, 'convert', 'wolny.pdf')
        with mock.patch.dict(conversion_jobs, {'slow': {'job_id': 'slow', 'status': 'converting', 'owner': LOCAL_OWNER}}, clear=True):
            stop_jobs(0.2)
        self.assertEqual(self.restarted(), [])

    def test_a_crash_leaves_a_trace(self):
        with tempfile.TemporaryDirectory() as folder:
            trace = os.path.join(folder, 'crash.log')
            script = f'import faulthandler, run\nrun.CRASH_FILE = {trace!r}\nrun.record_crashes()\nfaulthandler._sigsegv()'
            self.assertNotEqual(subprocess.run([sys.executable, '-W', 'ignore', '-c', script], cwd=run.APP_DIR, capture_output=True, timeout=60).returncode, 0)
            with open(trace, encoding='utf-8') as handle:
                self.assertIn('File "<string>", line 4', handle.read())

    def test_names_are_shortened(self):
        self.assertEqual(run.interrupted_names(['a', 'b']), 'a, b')
        self.assertEqual(run.interrupted_names(['a', 'b', 'c', 'd', 'e']), 'a, b, c, +2')
        longest = run.tr('ended_suddenly', names=run.interrupted_names(['x' * 200] * 9))
        self.assertLess(len(longest), 256)


class ZipTest(AppCase):
    def test_results_are_sent_without_a_temporary_copy(self):
        ids = []
        for number in range(2):
            path = self.folder / 'outputs' / f'wynik_{number}.bin'
            path.write_bytes(bytes([number]) * 3_000_000)
            registry.start(f'zip_{number}', LOCAL_OWNER, 'convert', 'żółw.txt')
            registry.complete(f'zip_{number}', str(path))
            ids.append(f'zip_{number}')
        with mock.patch('tempfile.TemporaryFile', side_effect=AssertionError):
            response = self.client.get(f'/api/jobs/zip?ids={",".join(ids)}')
            data = response.get_data()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), ['żółw.bin', 'żółw_2.bin'])
            self.assertEqual(archive.read('żółw_2.bin'), b'\1' * 3_000_000)

    def test_every_error_has_a_code(self):
        calls = [('post', '/api/convert', {}), ('post', '/api/compress', {}), ('get', '/api/status/none', None), ('delete', '/api/jobs/none', None),
                 ('post', '/api/pdf/tool', {}), ('get', '/api/jobs/none/download', None), ('post', '/api/upload', None), ('post', '/api/upload-url', {'url': 'http://127.0.0.1/a.pdf'})]
        for method, url, body in calls:
            with self.subTest(url):
                error = getattr(self.client, method)(url, json=body).get_json()['error']
                self.assertTrue(error.get('code') or error['message'] == 'Resource not found', error)

    def test_a_wrong_address_shows_a_page_only_in_the_browser(self):
        self.assertIn('text/html', self.client.get('/nie-ma', headers={'Accept': 'text/html'}).content_type)
        self.assertIn('json', self.client.get('/api/nie-ma', headers={'Accept': 'text/html'}).content_type)


class StartPageTest(AppCase):
    def test_chosen_page_opens_at_the_start(self):
        self.assertEqual(self.client.get('/start').location, '/')
        self.assertEqual(self.client.post('/api/settings', json={'start_page': '/pdf'}).get_json()['data']['start_page'], '/pdf')
        self.assertEqual(self.client.get('/start').location, '/pdf')
        self.assertEqual(self.client.post('/api/settings', json={'start_page': 'https://example.com'}).status_code, 400)
        self.client.post('/api/settings', json={'start_page': '/'})


class KeptDetailsTest(FolderCase):
    def test_compressed_photo_keeps_its_date(self):
        exif = Image.Exif()
        exif[271], exif[306], exif[274] = 'Aparat', '2024:05:06 07:08:09', 6
        Image.effect_noise((900, 600), 80).convert('RGB').save(self.folder / 'a.jpg', quality=98, exif=exif)
        for wanted in ('jpg', 'webp', 'png'):
            with self.subTest(wanted):
                result = ImageCompressor().compress(str(self.folder / 'a.jpg'), str(self.folder / f'b_{wanted}.jpg'), 0.1, {'image_format': wanted})
                with Image.open(result) as image:
                    self.assertEqual((image.getexif().get(271), image.getexif().get(306), image.getexif().get(274)), ('Aparat', '2024:05:06 07:08:09', None))

    def test_compressed_music_keeps_its_cover(self):
        Image.new('RGB', (64, 64), 'red').save(self.folder / 'c.jpg')
        source = self.folder / 'a.mp3'
        ffmpeg('-f', 'lavfi', '-i', 'sine=d=20', '-i', self.folder / 'c.jpg', '-map', '0:a', '-map', '1:v', '-c:v', 'copy', '-disposition:v', 'attached_pic', '-b:a', '320k', source)
        self.assertIsNotNone(probe(str(source))['cover'])
        result = AudioCompressor().compress(str(source), str(self.folder / 'b.mp3'), 0.2)
        self.assertIsNotNone(probe(result)['cover'])

    def test_long_animation_is_written_frame_by_frame(self):
        frames = [Image.new('RGB', (40, 30), (number * 8, 50, 90)) for number in range(30)]
        frames[0].save(self.folder / 'a.gif', save_all=True, append_images=frames[1:], duration=[40 + number * 10 for number in range(30)], loop=3)
        ImageConverter().convert(str(self.folder / 'a.gif'), str(self.folder / 'b.webp'), 'webp')
        with Image.open(self.folder / 'b.webp') as image:
            self.assertEqual((image.n_frames, image.info['loop']), (30, 3))


@unittest.skipUnless(os.name == 'nt', 'Only Windows has programs that start the real one')
class ProcessTreeTest(FolderCase):
    def test_program_started_by_a_shim_is_stopped_too(self):
        beats = self.folder / 'beats.txt'
        worker = f'import time\nwhile True:\n    open({str(beats)!r}, "a").write("x")\n    time.sleep(0.05)'
        shim = f'import subprocess, sys\nsubprocess.run([sys.executable, "-c", {worker!r}])'
        process = subprocess.Popen([sys.executable, '-c', shim])
        until = time.time() + 15
        while not beats.exists() and time.time() < until:
            time.sleep(0.1)
        stop_tree(process)
        size = beats.stat().st_size
        time.sleep(0.5)
        self.assertEqual(beats.stat().st_size, size)


@unittest.skipUnless(os.name == 'nt', 'Only Windows leaves programs running')
class SuddenDeathTest(FolderCase):
    def beating(self, start):
        beats = self.folder / f'{start}.txt'
        worker = f'import time\nfor _ in range(300):\n    open({str(beats)!r}, "a").write("x")\n    time.sleep(0.05)'
        parent = (f'import os, subprocess, sys, time\nfrom app.utils.processes import start_child\nstart = {start}\n'
                  f'start([sys.executable, "-c", {worker!r}], stderr=subprocess.DEVNULL)\nwhile not os.path.exists({str(beats)!r}):\n    time.sleep(0.05)\nos._exit(9)')
        self.assertEqual(subprocess.run([sys.executable, '-W', 'ignore', '-c', parent], cwd=run.APP_DIR, timeout=60).returncode, 9)
        time.sleep(1)
        size = beats.stat().st_size
        time.sleep(0.6)
        return beats.stat().st_size > size

    def test_helpers_end_with_the_program_and_other_programs_stay(self):
        self.assertFalse(self.beating('start_child'))
        self.assertTrue(self.beating('subprocess.Popen'))


class SlideLinksTest(unittest.TestCase):
    def record(self, kind, body, container=False):
        return struct.pack('<HHI', 0xF if container else 0, kind, len(body)) + body

    def test_linked_files_are_cut_off_and_web_links_stay(self):
        address = r'\\serwer\plik.avi'.encode('utf-16-le')
        web = 'https://example.com'.encode('utf-16-le')
        movie = self.record(0x1006, self.record(0x0FBA, address), container=True)
        link = self.record(0x0FD7, self.record(0x0FBA, web), container=True)
        text = self.record(0x0FA0, web)
        data = self.record(0x0409, movie + link, container=True) + text
        cleaned = quiet_objects(data, 0, len(data))
        self.assertEqual(len(cleaned), len(data))
        self.assertNotIn(address, cleaned)
        self.assertEqual(cleaned.count(web), 2)


if __name__ == '__main__':
    unittest.main()
