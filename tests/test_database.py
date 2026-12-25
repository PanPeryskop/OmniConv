import builtins
import contextlib
import errno
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import run
from app import create_app
from app.config import Config
from app.services import database as module
from app.services.database import KEPT_COPIES, database, healthy
from app.services.job_registry import registry
from app.services.live_lecture import live_lectures
from app.services.recipes import recipes
from app.services.settings import settings
from app.services.step_jobs import step_jobs
from app.utils.client import LOCAL_OWNER
from tests.test_anki import AppCase


class DataCase(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='database_test_'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.data = self.folder / 'data'
        self.file = self.data / 'omniconv.db'
        self.config = type('DataConfig', (Config,), {
            'UPLOAD_FOLDER': self.folder / 'uploads', 'OUTPUT_FOLDER': self.folder / 'outputs', 'DATA_FOLDER': self.data})

    def start(self):
        return create_app(self.config)

    def titles(self):
        return [recipe['title'] for recipe in recipes.list(LOCAL_OWNER)]

    def copies(self):
        return sorted(path.name for path in (self.data / 'backups').glob('*')) if (self.data / 'backups').is_dir() else []

    def filled(self, count=300):
        self.start()
        recipes.save(LOCAL_OWNER, 'Moje', [{'id': 'scan', 'options': {}}])
        for number in range(count):
            registry.start(f'job{number}', LOCAL_OWNER, 'convert', 'x' * 200)
            registry.complete(f'job{number}', None)
        self.assertTrue(database.keep_copy(again=True))

    def damage(self, whole=False):
        with contextlib.closing(sqlite3.connect(self.file)) as db:
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        data = bytearray(self.file.read_bytes())
        if whole:
            data = bytearray(b'\0' * len(data))
        else:
            for place in range(4096, len(data) - 4096, 4096):
                data[place:place + 1500] = b'\x55' * 1500
        self.file.write_bytes(data)
        return bytes(data)


class DamagedTest(DataCase):
    def test_the_last_good_copy_is_loaded_and_the_damaged_file_stays(self):
        for whole in (True, False):
            with self.subTest(whole=whole):
                shutil.rmtree(self.data, ignore_errors=True)
                self.filled()
                broken = self.damage(whole)
                with self.assertLogs('app.services.database', 'ERROR'):
                    self.start()
                self.assertEqual(self.titles(), ['Moje'])
                self.assertEqual((Path(database.replaced['aside']) / 'omniconv.db').read_bytes(), broken)
                with mock.patch.object(run, 'show_message') as shown:
                    self.assertEqual(run.tell_about_start(), [])
                    self.assertTrue(run.wait_until(lambda: shown.called, 5))
                self.assertIn(database.replaced['aside'], shown.call_args.args[0])
                self.start()
                self.assertIsNone(database.replaced)
                self.assertEqual(self.titles(), ['Moje'])

    def test_a_missing_or_empty_file_is_brought_back(self):
        self.filled(1)
        for action in (self.file.unlink, lambda: self.file.write_bytes(b'')):
            for part in ('-wal', '-shm'):
                Path(f'{self.file}{part}').unlink(missing_ok=True)
            action()
            self.start()
            self.assertEqual(self.titles(), ['Moje'])

    def test_a_damaged_copy_is_skipped(self):
        self.filled(1)
        copies = self.data / 'backups'
        shutil.copyfile(copies / self.copies()[0], copies / 'omniconv-2020-01-01.db')
        (copies / 'omniconv-2099-01-01.db').write_bytes(b'nothing useful' * 900)
        self.damage(whole=True)
        self.start()
        self.assertEqual(self.titles(), ['Moje'])

    def test_without_a_copy_the_program_starts_empty(self):
        self.filled(1)
        shutil.rmtree(self.data / 'backups')
        broken = self.damage(whole=True)
        self.start()
        self.assertEqual(self.titles(), [])
        self.assertIsNone(database.replaced['copy'])
        self.assertEqual((Path(database.replaced['aside']) / 'omniconv.db').read_bytes(), broken)

    def test_a_file_that_can_still_be_read_loses_nothing(self):
        self.filled(1)
        recipes.save(LOCAL_OWNER, 'Nowszy niż kopia', [{'id': 'scan', 'options': {}}])
        checks = iter([False])
        with mock.patch.object(module, 'healthy', lambda path: next(checks, True)):
            self.start()
        self.assertEqual(sorted(self.titles()), ['Moje', 'Nowszy niż kopia'])
        self.assertIsNone(database.replaced)
        self.assertTrue(list((self.data / 'damaged').glob('*/omniconv.db')))

    def test_a_locked_file_is_not_taken_for_a_damaged_one(self):
        self.filled(1)
        with mock.patch.object(module, 'healthy', side_effect=sqlite3.OperationalError('database is locked')):
            self.assertFalse(database.lost())

    def test_files_newer_than_the_copy_are_not_deleted(self):
        self.filled(1)
        result, newer = self.folder / 'outputs' / 'wynik.pdf', self.folder / 'outputs' / 'nowy.pdf'
        registry.start('running', LOCAL_OWNER, 'convert', 'wynik')
        registry.expect('running', str(result))
        registry.start('expired', LOCAL_OWNER, 'convert', 'nowy')
        registry.complete('expired', str(newer))
        registry._write('UPDATE jobs SET expires_at = 1 WHERE id = ?', ('expired',))
        self.assertTrue(database.keep_copy(again=True))
        for path in (result, newer):
            path.write_bytes(b'work of the user')
            os.utime(path, (time.time() + 60, time.time() + 60))
        lecture = Path(live_lectures.folder) / 'abc.raw'
        lecture.write_bytes(b'\0' * 64000)
        night = Path(step_jobs.folder) / 'night1' / 'in'
        night.mkdir(parents=True)
        (night / '0_a.pdf').write_bytes(b'paper')
        self.damage(whole=True)
        self.start()
        self.assertTrue(result.exists() and newer.exists())
        self.assertEqual([item['id'] for item in live_lectures.list(LOCAL_OWNER)], ['abc'])
        self.assertEqual((Path(database.replaced['aside']) / 'steps' / 'night1' / 'in' / '0_a.pdf').read_bytes(), b'paper')
        self.start()
        self.assertTrue(lecture.exists())


class CopyTest(DataCase):
    def test_one_copy_a_day_and_seven_at_most(self):
        self.start()
        self.assertEqual(self.copies(), [])
        self.start()
        self.assertEqual(len(self.copies()), 1)
        self.assertFalse(database.keep_copy())
        for day in range(1, 10):
            shutil.copyfile(self.data / 'backups' / self.copies()[-1], self.data / 'backups' / f'omniconv-2020-01-0{day}.db')
        self.assertTrue(database.keep_copy(again=True))
        self.assertEqual(len(self.copies()), KEPT_COPIES)
        self.assertEqual(self.copies()[0], 'omniconv-2020-01-04.db')
        self.assertTrue(all(healthy(self.data / 'backups' / name) for name in self.copies()))

    def test_a_copy_is_made_before_the_file_changes(self):
        self.filled(1)
        shutil.rmtree(self.data / 'backups')
        step_jobs.query('ALTER TABLE night_jobs DROP COLUMN attempts')
        self.start()
        with contextlib.closing(sqlite3.connect(self.data / 'backups' / self.copies()[0])) as db:
            self.assertNotIn('attempts', [row[1] for row in db.execute('PRAGMA table_info(night_jobs)')])

    def test_no_copy_is_made_when_space_is_short(self):
        self.start()
        with mock.patch('shutil.disk_usage', return_value=mock.Mock(free=1000)), self.assertLogs('app.services.database', 'WARNING'):
            self.assertFalse(database.keep_copy())
        self.assertEqual(self.copies(), [])


class ClearedTest(AppCase):
    def test_deleted_data_leaves_the_copies_too(self):
        self.client.post('/api/recipes', json={'title': 'Tajne', 'steps': [{'id': 'scan'}]})
        self.assertTrue(database.keep_copy(again=True))
        shutil.copyfile(database.found_copies()[0], os.path.join(database.copies, 'omniconv-2020-01-01.db'))
        self.client.delete('/api/data')
        self.assertEqual(len(database.found_copies()), 1)
        with contextlib.closing(sqlite3.connect(database.found_copies()[0])) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM recipes').fetchone()[0], 0)


class FullDiskTest(DataCase):
    def full(self):
        plain_open, plain_connect = builtins.open, sqlite3.connect

        def no_space(path, mode='r', *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and any(letter in mode for letter in 'wax+') and str(self.folder) in str(path):
                raise OSError(errno.ENOSPC, 'No space left on device', str(path))
            return plain_open(path, mode, *args, **kwargs)

        def connect(path, *args, **kwargs):
            db = plain_connect(path, *args, **kwargs)
            pages = db.execute('PRAGMA page_count').fetchone()[0]
            db.execute(f'PRAGMA max_page_count = {pages}')
            return db
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch('builtins.open', no_space))
        stack.enter_context(mock.patch('sqlite3.connect', connect))
        return stack

    def test_a_full_disk_does_not_stop_the_start(self):
        self.filled(3)
        settings.update(retention_hours=72)
        code = settings.get('access_code')
        self.start()
        registry.start('cut', LOCAL_OWNER, 'convert', 'a.pdf')
        with self.full():
            client = self.start().test_client()
            self.assertEqual(client.get('/api/jobs').status_code, 200)
            self.assertEqual((settings.get('retention_hours'), settings.get('access_code')), (72, code))
        self.start()
        self.assertEqual((settings.get('retention_hours'), settings.get('access_code'), self.titles()), (72, code, ['Moje']))

    def test_unchanged_settings_are_not_written(self):
        self.start()
        self.start()
        before = {name: os.stat(self.data / name).st_mtime_ns for name in ('settings.json', 'settings.json.bak', 'secrets.bin')}
        self.start()
        self.assertEqual({name: os.stat(self.data / name).st_mtime_ns for name in before}, before)
        settings.update(retention_hours=6)
        self.start()
        self.assertEqual((self.data / 'settings.json').read_bytes(), (self.data / 'settings.json.bak').read_bytes())


if __name__ == '__main__':
    unittest.main()
