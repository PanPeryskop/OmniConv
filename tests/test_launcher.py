import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import run


def release(days, yanked=False):
    uploaded = datetime.now(timezone.utc) - timedelta(days=days)
    return [{'yanked': yanked, 'upload_time_iso_8601': uploaded.isoformat().replace('+00:00', 'Z')}]


class LauncherTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.update_file = os.path.join(folder.name, 'update.json')
        self.wheels = os.path.join(folder.name, 'wheels')
        self.requirements = os.path.join(folder.name, 'requirements.txt')
        for patch in (
            mock.patch.object(run, 'YTDLP_UPDATE_FILE', self.update_file),
            mock.patch.object(run, 'YTDLP_WHEELS', self.wheels),
            mock.patch.object(run, 'YTDLP_REQUIREMENTS', self.requirements),
            mock.patch.object(run, 'updates_disabled', return_value=False),
            mock.patch.object(run, 'installed_version', return_value='2026.1.1'),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def save_update(self, data):
        with open(self.update_file, 'w', encoding='utf-8') as file:
            json.dump(data, file)

    def test_fresh_yanked_and_test_releases_are_skipped(self):
        releases = {'2026.1.1': release(90), '2026.2.1': release(10), '2026.2.9': release(1),
                    '2026.3.1': release(5, yanked=True), '2026.4.1rc1': release(5), '2026.5.1': []}
        body = contextlib.nullcontext(io.BytesIO(json.dumps({'releases': releases}).encode()))
        with mock.patch('urllib.request.urlopen', return_value=body):
            self.assertEqual(run.newest_release('yt-dlp'), '2026.2.1')

    def test_only_a_newer_valid_version_is_installed(self):
        self.assertIsNone(run.pending_update())
        for value, expected in (({'version': '2026.2.1'}, '2026.2.1'), ({'version': '2025.1.1'}, None),
                                ({'version': '2026.2.1 --index-url http://evil'}, None), ([], None), ({}, None)):
            self.save_update(value)
            self.assertEqual(run.pending_update(), expected, value)

    def test_failed_install_does_not_block_the_next_start(self):
        self.save_update({'version': '2026.2.1'})
        os.makedirs(self.wheels)
        with mock.patch.object(run, 'run_quietly', side_effect=RuntimeError('broken')), self.assertLogs(level='ERROR'):
            self.assertIsNone(run.install_pending_update())
        self.assertFalse(os.path.exists(self.update_file))
        self.assertFalse(os.path.exists(self.wheels))

    def test_download_only_prepares_the_update(self):
        with mock.patch.object(run, 'newest_release', return_value='2026.2.1'), mock.patch.object(run, 'run_quietly') as command, \
                mock.patch.object(run, 'published_by_project', return_value=True):
            self.assertEqual(run.download_update(), '2026.2.1')
        self.assertIn(self.wheels, command.call_args.args[0])
        self.assertIn('--require-hashes', command.call_args.args[0])
        self.assertEqual(run.pending_update(), '2026.2.1')

    def test_release_from_someone_else_is_skipped(self):
        with mock.patch.object(run, 'newest_release', return_value='2026.2.1'), mock.patch.object(run, 'run_quietly') as command, \
                mock.patch.object(run, 'published_by_project', return_value=False), self.assertLogs(level='WARNING'):
            self.assertIsNone(run.download_update())
        command.assert_not_called()

    def test_publisher_is_read_from_pypi(self):
        def answers(publisher):
            pages = ({'urls': [{'filename': 'a.whl'}, {'filename': 'a.tar.gz'}]}, {'attestation_bundles': [{'publisher': publisher}]})
            return [contextlib.nullcontext(io.BytesIO(json.dumps(page).encode())) for page in pages]
        for publisher, expected in (({'kind': 'GitHub', 'repository': 'yt-dlp/yt-dlp'}, True), ({'kind': 'GitHub', 'repository': 'evil/yt-dlp'}, False)):
            with self.subTest(publisher), mock.patch('urllib.request.urlopen', side_effect=answers(publisher)):
                self.assertEqual(run.published_by_project('yt-dlp', '2026.2.1'), expected)

    def test_wheels_get_their_checksums(self):
        os.makedirs(self.wheels)
        with open(os.path.join(self.wheels, 'some_name-1.2-py3-none-any.whl'), 'wb') as file:
            file.write(b'abc')
        self.assertEqual(run.wheel_hashes(self.wheels), 'some_name==1.2 --hash=sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n')

    def test_server_listens_only_on_this_computer(self):
        app = mock.Mock()
        run.run_server(app)
        self.assertEqual(app.socketio.run.call_args.kwargs['host'], '127.0.0.1')

    def test_modules_used_at_start_can_be_imported_first(self):
        processes = [
            subprocess.Popen([sys.executable, '-W', 'ignore', '-c', f'import {name}'], cwd=run.APP_DIR, stderr=subprocess.PIPE, text=True)
            for name in ('app.utils.network', 'app.utils.remote', 'app.services.settings')
        ]
        for process in processes:
            _, errors = process.communicate(timeout=60)
            self.assertEqual(process.returncode, 0, errors)

    def test_tray_texts_exist_in_every_language(self):
        for language in ('pl', 'de', 'es'):
            self.assertEqual(set(run.TEXTS[language]), set(run.TEXTS['en']), language)


if __name__ == '__main__':
    unittest.main()
