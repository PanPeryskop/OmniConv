import contextlib
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date, datetime

from ..utils.exceptions import shortage_code

logger = logging.getLogger(__name__)

NAME = 'omniconv.db'
PARTS = ('', '-wal', '-shm')
KEPT_COPIES = 7
SPARE_BYTES = 200 * 1024 ** 2
MOVE_TRIES = 20
HARMLESS = re.compile(r'ok$|\S+ value in |CHECK constraint failed')


def is_damage(error):
    return (getattr(error, 'sqlite_errorcode', None) or 0) & 0xFF in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def healthy(path):
    try:
        with closing(sqlite3.connect(path, timeout=10)) as db:
            found = [row[0] for row in db.execute('PRAGMA quick_check')]
    except sqlite3.DatabaseError as error:
        if is_damage(error):
            return False
        raise
    return all(HARMLESS.match(line) for line in found)


def has_tables(path):
    with closing(sqlite3.connect(path, timeout=10)) as db:
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1").fetchone())


class Database:
    def __init__(self):
        self.path = None
        self.copies = None
        self.replaced = None
        self.lock = threading.Lock()

    def init_app(self, app):
        data = str(app.config['DATA_FOLDER'])
        os.makedirs(data, exist_ok=True)
        self.path = os.path.join(data, NAME)
        self.copies = os.path.join(data, 'backups')
        self.replaced = None
        if self.lost():
            self.replace()
        else:
            self.keep_copy()

    def lost(self):
        if not os.path.exists(self.path) or not os.path.getsize(self.path):
            return bool(self.found_copies())
        try:
            return not healthy(self.path)
        except sqlite3.Error:
            logger.warning('The database could not be checked', exc_info=True)
            return False

    def found_copies(self):
        if not os.path.isdir(self.copies):
            return []
        return sorted((os.path.join(self.copies, name) for name in os.listdir(self.copies) if name.endswith('.db')), reverse=True)

    def replace(self):
        draft = f'{self.path}.new'
        self.drop(draft)
        rebuilt = self.rebuilt(draft)
        copy = None if rebuilt else next((path for path in self.found_copies() if self.usable_copy(path, draft)), None)
        aside = self.new_folder()
        for part in PARTS:
            if os.path.exists(self.path + part):
                self.move(self.path + part, os.path.join(aside, NAME + part))
        if rebuilt or copy:
            self.move(draft, self.path)
        if rebuilt:
            logger.error('The database was damaged. Everything in it could be read, so it was written again. The old file is in %s', aside)
            return
        self.replaced = {'copy': datetime.fromtimestamp(os.path.getmtime(copy)) if copy else None, 'aside': aside}
        logger.error('The database was damaged. It was moved to %s and %s was loaded', aside, os.path.basename(copy) if copy else 'nothing')

    def new_folder(self):
        base = os.path.join(os.path.dirname(self.path), 'damaged', f'{datetime.now():%Y-%m-%d_%H-%M-%S}')
        number = 1
        while True:
            path = base if number == 1 else f'{base}_{number}'
            try:
                os.makedirs(path)
                return path
            except FileExistsError:
                number += 1

    def rebuilt(self, draft):
        if not os.path.exists(self.path):
            return False
        try:
            with closing(sqlite3.connect(self.path, timeout=10)) as db:
                db.execute('VACUUM INTO ?', (draft,))
            if has_tables(draft) and healthy(draft):
                return True
        except sqlite3.Error:
            logger.info('The damaged database cannot be read to the end', exc_info=True)
        self.drop(draft)
        return False

    def set_aside(self, path):
        with contextlib.suppress(OSError):
            os.makedirs(os.path.join(self.replaced['aside'], 'steps'), exist_ok=True)
            os.replace(path, os.path.join(self.replaced['aside'], 'steps', os.path.basename(path)))

    @staticmethod
    def move(source, target):
        for attempt in range(MOVE_TRIES):
            try:
                os.replace(source, target)
                return
            except PermissionError:
                if attempt == MOVE_TRIES - 1:
                    raise
                time.sleep(0.25)

    @staticmethod
    def usable_copy(copy, draft):
        try:
            shutil.copyfile(copy, draft)
            if not healthy(draft) or not has_tables(draft):
                return False
            made = os.path.getmtime(copy)
            with contextlib.suppress(sqlite3.OperationalError), closing(sqlite3.connect(draft)) as db, db:
                for job_id, status, path in db.execute('SELECT id, status, output_path FROM jobs WHERE output_path IS NOT NULL').fetchall():
                    if status == 'running' or (os.path.exists(path) and os.path.getmtime(path) > made):
                        db.execute('UPDATE jobs SET output_path = NULL WHERE id = ?', (job_id,))
            return True
        except (OSError, sqlite3.Error) as error:
            if shortage_code(error) == 'err_disk_full':
                raise
            logger.warning('The copy %s cannot be used', os.path.basename(copy), exc_info=True)
            return False

    def keep_copy(self, again=False):
        with self.lock:
            return self.make_copy(again)

    def make_copy(self, again):
        target = os.path.join(self.copies, f'omniconv-{date.today():%Y-%m-%d}.db')
        if (os.path.exists(target) and not again) or not os.path.exists(self.path):
            return False
        draft = f'{target}.tmp'
        try:
            os.makedirs(self.copies, exist_ok=True)
            if shutil.disk_usage(self.copies).free < os.path.getsize(self.path) + SPARE_BYTES:
                logger.warning('There is too little space for a copy of the database')
                return False
            with closing(sqlite3.connect(self.path, timeout=10)) as source, closing(sqlite3.connect(draft)) as copy:
                source.backup(copy)
                copy.execute('PRAGMA journal_mode = DELETE')
            if not has_tables(draft) or not healthy(draft):
                logger.warning('The copy of the database was not kept, because it is empty or damaged')
                return False
            os.replace(draft, target)
        except (OSError, sqlite3.Error):
            logger.warning('The copy of the database could not be made', exc_info=True)
            return False
        finally:
            self.drop(draft)
        for path in self.found_copies()[KEPT_COPIES:]:
            self.drop(path)
        return True

    def renew_copies(self):
        old = self.found_copies()
        if self.keep_copy(again=True):
            for path in old:
                if path != self.found_copies()[0]:
                    self.drop(path)

    @staticmethod
    def drop(path):
        for part in ('', '-journal', *PARTS[1:]):
            try:
                os.remove(path + part)
            except FileNotFoundError:
                continue
            except OSError:
                logger.warning('An old copy of the database could not be removed', exc_info=True)


database = Database()
