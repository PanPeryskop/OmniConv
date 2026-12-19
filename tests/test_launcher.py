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
        for patch in (
            mock.patch.object(run, 'YTDLP_UPDATE_FILE', self.update_file),
            mock.patch.object(run, 'YTDLP_WHEELS', self.wheels),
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
        with mock.patch.object(run, 'newest_release', return_value='2026.2.1'), mock.patch.object(run, 'run_quietly') as command:
            self.assertEqual(run.download_update(), '2026.2.1')
        self.assertIn(self.wheels, command.call_args.args[0])
        self.assertEqual(run.pending_update(), '2026.2.1')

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

    def test_tray_texts_exist_in_both_languages(self):
        for language in ('pl', 'de'):
            self.assertEqual(set(run.TEXTS[language]), set(run.TEXTS['en']), language)


if __name__ == '__main__':
    unittest.main()
