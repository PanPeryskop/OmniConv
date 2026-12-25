import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import run
from app.utils.data_lock import DataLock

HOLDER = """
import sys, time
from app.utils.data_lock import data_lock
print(data_lock.take(sys.argv[1]), flush=True)
time.sleep(60)
"""


class StartCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.data = os.path.join(folder.name, 'data')

    def hold(self):
        process = subprocess.Popen([sys.executable, '-W', 'ignore', '-c', HOLDER, self.data], cwd=run.APP_DIR, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), 'True')
        return process


class DataLockTest(StartCase):
    def test_the_same_data_cannot_be_used_twice(self):
        holder, lock = self.hold(), DataLock()
        self.addCleanup(lock.release)
        self.assertFalse(lock.take(self.data))
        self.assertTrue(lock.take(f'{self.data}_other'))
        lock.release()
        holder.kill()
        holder.wait()
        self.assertTrue(run.wait_until(lambda: lock.take(self.data), 5))
        self.assertTrue(lock.take(self.data))

    def test_a_child_does_not_keep_the_data(self):
        lock = DataLock()
        lock.take(self.data)
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], close_fds=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        lock.release()
        other = DataLock()
        self.addCleanup(other.release)
        self.assertTrue(other.take(self.data))

    def test_a_folder_that_cannot_be_reserved_does_not_stop_the_start(self):
        with open(self.data, 'w') as handle:
            handle.write('a file, not a folder')
        with self.assertLogs('app.utils.data_lock', 'WARNING'):
            self.assertTrue(DataLock().take(self.data))


class SecondStartTest(StartCase):
    def setUp(self):
        super().setUp()
        from app.config import Config
        self.addCleanup(run.free_data)
        self.tray = mock.Mock()
        self.port = False
        for patch in (
            mock.patch.object(Config, 'DATA_FOLDER', self.data), mock.patch.object(run, 'setup_logging'), mock.patch.object(run, 'record_crashes'),
            mock.patch.object(run, 'enable_dpi_awareness'), mock.patch.object(run, 'TrayApp', self.tray), mock.patch.object(run, 'TRAY_AVAILABLE', True),
            mock.patch.object(run, 'port_in_use', lambda: self.port), mock.patch.object(run, 'is_omniconv', return_value=True), mock.patch.object(run, 'OPEN_BROWSER', True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def main(self, *arguments, seconds=20):
        with mock.patch.object(run, 'ARGS', set(arguments)), mock.patch.object(run, 'START_SECONDS', seconds), mock.patch.object(run, 'open_url') as opened, mock.patch.object(run, 'show_message') as shown:
            run.main()
        return opened.call_count, shown.call_count, self.tray.return_value.run.call_count

    def test_a_normal_start(self):
        self.assertEqual(self.main(), (0, 0, 1))

    def test_a_second_click_waits_for_the_first_program_and_opens_it(self):
        self.hold()
        threading.Timer(1, lambda: setattr(self, 'port', True)).start()
        self.assertEqual(self.main(), (1, 0, 0))

    def test_a_silent_program_is_named(self):
        self.hold()
        self.assertEqual(self.main(seconds=1), (0, 1, 0))

    def test_a_first_program_that_fails_is_replaced(self):
        holder = self.hold()
        threading.Timer(1, holder.kill).start()
        self.assertEqual(self.main(), (0, 0, 1))

    def test_starting_again_waits_until_the_old_program_ends(self):
        holder, started = self.hold(), time.monotonic()
        threading.Timer(1.5, holder.kill).start()
        self.assertEqual(self.main('--wait-port', '--no-browser'), (0, 0, 1))
        self.assertGreater(time.monotonic() - started, 1)


if __name__ == '__main__':
    unittest.main()
