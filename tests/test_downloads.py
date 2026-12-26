import io
import os
import subprocess
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from spotdl.utils.config import DEFAULT_CONFIG

from app.services.ffmpeg import ffmpeg_path
from app.services.job_registry import registry
from app.services.scheduler import scheduled_cleanup
from app.services.video_downloader import GuardedYoutubeDL, VideoDownloaderService
from tests import other_browser
from tests.test_anki import AppCase


class MediaSite(BaseHTTPRequestHandler):
    video = b''
    asked = {}

    playlist = ('clip', 'gone', 'sound', 'broken')

    def send_playlist(self):
        address = f'http://{self.headers["Host"]}'
        items = ''.join(f'<item><title>Film {name}</title><link>{address}/{name}.mp4</link></item>' for name in self.playlist)
        body = f'<?xml version="1.0"?><rss version="2.0"><channel><title>Lectures</title><link>{address}</link>{items}</channel></rss>'.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/rss+xml')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_media(self, body):
        self.send_response(200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command == 'HEAD':
            return
        if 'slow' in self.path:
            for start in range(0, len(body), 64):
                self.wfile.write(body[start:start + 64])
                self.wfile.flush()
                time.sleep(0.05)
        else:
            self.wfile.write(body)

    def do_GET(self):
        status = {'/gone.mp4': 404, '/busy.mp4': 429, '/locked.mp4': 401}.get(self.path)
        if status:
            self.send_error(status)
            return
        if self.path == '/list.xml':
            self.send_playlist()
            return
        self.asked[self.path] = self.asked.get(self.path, 0) + 1
        if self.path == '/broken.mp4' and self.asked[self.path] > 1:
            self.send_error(403)
            return
        try:
            self.send_media(self.video)
        except OSError:
            self.close_connection = True

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class DownloadTest(AppCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = cls.folder / 'sample.mp4'
        subprocess.run([ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=5:duration=1',
                        '-f', 'lavfi', '-i', 'sine=duration=1', '-shortest', str(path)], check=True)
        MediaSite.video = path.read_bytes()
        cls.site = ThreadingHTTPServer(('127.0.0.1', 0), MediaSite)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.patches = [
            mock.patch.dict(os.environ, {'OMNICONV_ALLOW_PRIVATE_URLS': '1'}),
            mock.patch.object(VideoDownloaderService, 'RETRY_DELAY', 0.01),
        ]
        for patch in cls.patches:
            patch.start()

    @classmethod
    def tearDownClass(cls):
        for patch in cls.patches:
            patch.stop()
        cls.site.shutdown()
        cls.site.server_close()
        super().tearDownClass()

    def url(self, name):
        return f'http://127.0.0.1:{self.site.server_port}/{name}'

    def start(self, name, **extra):
        response = self.client.post('/api/youtube/download', json={'url': self.url(name), **extra})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['job_id']

    def status(self, job_id):
        return self.client.get(f'/api/youtube/status/{job_id}').get_json()

    def wait(self, job_id, states=('completed', 'error', 'cancelled'), timeout=40):
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self.status(job_id)
            if state['status'] in states:
                return state
            time.sleep(0.05)
        self.fail(f'The download did not finish: {state}')

    def outputs(self):
        return set(os.listdir(self.app.config['OUTPUT_FOLDER']))

    def test_video_is_downloaded(self):
        job_id = self.start('clip.mp4')
        state = self.wait(job_id)
        self.assertEqual(state['status'], 'completed', state)
        response = self.client.get(f'/api/youtube/download-file/{job_id}')
        self.addCleanup(response.close)
        self.assertGreater(len(response.data), 500)
        self.assertNotIn('.work_', ' '.join(self.outputs()))

    def test_audio_is_extracted(self):
        state = self.wait(self.start('sound.mp4', format_id='bestaudio/best'))
        self.assertEqual(state['status'], 'completed', state)
        self.assertTrue(state['filename'].endswith('.mp3'))

    def test_same_titles_do_not_overwrite_each_other(self):
        jobs = [self.start('same.mp4') for _ in range(2)]
        names = {self.wait(job_id).get('filename') for job_id in jobs}
        self.assertEqual(len(names), 2, names)
        self.assertLessEqual(names, self.outputs())

    def test_cancel_stops_the_download(self):
        job_id = self.start('slow.mp4')
        self.wait(job_id, ('downloading',))
        self.assertEqual(self.client.post(f'/api/youtube/cancel/{job_id}').status_code, 200)
        self.assertEqual(self.wait(job_id)['status'], 'cancelled')
        self.assertFalse([name for name in self.outputs() if 'slow' in name or name.startswith('.work_')])

    def test_errors_are_classified(self):
        for name, category in (('gone.mp4', 'not_found'), ('busy.mp4', 'rate_limited'), ('locked.mp4', 'auth')):
            with self.subTest(name):
                state = self.wait(self.start(name))
                self.assertEqual((state['status'], state.get('category')), ('error', category))

    def test_page_address_does_not_change_the_error(self):
        for text, category in (
            ('ERROR: Unsupported URL: https://login.example.com/session?next=403', 'unsupported'),
            ('ERROR: [generic] private: Unable to download webpage: HTTP Error 404: Not Found', 'not_found'),
            ('ERROR: [twitter] 404: Sign in to continue', 'auth'),
            ('ERROR: [youtube] abc: Sign in to confirm your age', 'age_restricted'),
        ):
            with self.subTest(text):
                self.assertEqual(VideoDownloaderService._classify_error(Exception(text))[0], category)

    def test_jobs_belong_to_one_browser(self):
        job_id = self.start('mine.mp4')
        self.wait(job_id)
        stranger = other_browser(self.app)
        for path in ('status', 'download-file'):
            self.assertEqual(stranger.get(f'/api/youtube/{path}/{job_id}').status_code, 404)
        self.assertEqual(stranger.post(f'/api/youtube/cancel/{job_id}').status_code, 404)

    def test_a_playlist_names_the_films_that_are_missing(self):
        job_id = self.start('list.xml', is_playlist=True)
        state = self.wait(job_id)
        self.assertEqual(state['status'], 'completed', state)
        self.assertEqual((state.get('wanted'), state.get('missing')), (4, [{'number': 2, 'title': 'Film gone'}, {'number': 4, 'title': 'Film broken'}]))
        response = self.client.get(f'/api/youtube/download-file/{job_id}')
        self.addCleanup(response.close)
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual([name[:3] for name in archive.namelist()], ['001', '003'])

    def test_a_full_playlist_says_nothing_about_missing_films(self):
        with mock.patch.object(MediaSite, 'playlist', ('clip', 'sound')):
            state = self.wait(self.start('list.xml', is_playlist=True))
        self.assertEqual((state['status'], 'missing' in state), ('completed', False), state)

    def test_node_can_read_the_players_of_films(self):
        opts = VideoDownloaderService(str(self.folder / 'outputs'))._get_base_opts()
        with GuardedYoutubeDL(opts, lambda: None) as ydl:
            self.assertEqual(set(ydl.params['js_runtimes']), {'deno', 'node'})

    def test_spotify_shows_the_real_quality(self):
        shown = VideoDownloaderService(str(self.folder / 'outputs')).get_video_info('https://open.spotify.com/track/abc')['formats'][0]
        self.assertIn(DEFAULT_CONFIG['bitrate'].replace('k', ' kbps'), shown['resolution'])
        self.assertNotIn('320', str(shown))

    def test_playlist_zip_has_every_file(self):
        service = VideoDownloaderService(str(self.folder / 'outputs'))

        def fetch(operation, url, opts, max_retries=None):
            folder = Path(opts['outtmpl']).parent
            for name in ('001 - a.mp4', '002 - b.mp4', '003 - c.mp4.part'):
                (folder / name).write_bytes(b'data')
            return {'title': 'My: list?'}

        with mock.patch.object(service, '_execute_with_retry', side_effect=fetch):
            path = service.download_playlist(self.url('list'))
        self.assertEqual(os.path.basename(path), 'My list.zip')
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ['001 - a.mp4', '002 - b.mp4'])


class SchedulerTest(AppCase):
    def test_running_downloads_survive_cleanup(self):
        from app.routes.sharepoint import JOBS as sharepoint_jobs
        from app.routes.youtube import JOBS as video_jobs
        old = time.time() - 30 * 24 * 3600
        owner = 'scheduler-test'
        stores = {'sp': sharepoint_jobs, 'yt': video_jobs}
        for name, store in stores.items():
            for status in ('downloading', 'completed'):
                job_id = f'{name}-{status}'
                store[job_id] = {'status': status, 'created_at': old}
                self.addCleanup(store.pop, job_id, None)
                if status == 'downloading':
                    registry.start(job_id, owner, 'video', job_id)
        registry.start('orphan', owner, 'video', 'orphan')
        scheduled_cleanup(self.app)
        for name, store in stores.items():
            self.assertIn(f'{name}-downloading', store)
            self.assertNotIn(f'{name}-completed', store)
        running = registry.running_ids()
        self.assertIn('sp-downloading', running)
        self.assertIn('yt-downloading', running)
        self.assertNotIn('orphan', running)


if __name__ == '__main__':
    unittest.main()
