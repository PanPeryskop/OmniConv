import contextlib
import json
import logging
import os
import shutil
import sqlite3
import threading
from contextlib import closing

from ..saved_files import keep_copy

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS scopes (scope TEXT PRIMARY KEY, total INTEGER);
CREATE TABLE IF NOT EXISTS units (scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (scope, key));
"""


def flush(path):
    with open(path, 'rb+') as handle:
        os.fsync(handle.fileno())


class Units:
    def __init__(self, folder):
        self.folder = os.path.join(folder, 'units')
        self.path = os.path.join(self.folder, 'units.db')
        self.lock = threading.RLock()
        self.scope = None

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.executescript(SCHEMA)
        except sqlite3.DatabaseError:
            db.close()
            raise
        return db

    def query(self, sql, *params):
        with self.lock:
            os.makedirs(self.folder, exist_ok=True)
            try:
                db = self.connect()
            except sqlite3.OperationalError:
                raise
            except sqlite3.DatabaseError:
                logger.warning('Saved parts of a job were damaged, so it begins again', exc_info=True)
                shutil.rmtree(self.folder, ignore_errors=True)
                os.makedirs(self.folder, exist_ok=True)
                db = self.connect()
            with closing(db), db:
                return db.execute(sql, params).fetchall()

    def enter(self, scope, total):
        with self.lock:
            if self.scope != (scope, total):
                self.query('INSERT OR REPLACE INTO scopes (scope, total) VALUES (?, ?)', scope, total)
                self.scope = (scope, total)

    def find(self, scope, key):
        rows = self.query('SELECT value FROM units WHERE scope = ? AND key = ?', scope, key)
        return json.loads(rows[0][0]) if rows else None

    def keep(self, scope, key, value):
        self.query('INSERT OR REPLACE INTO units (scope, key, value) VALUES (?, ?, ?)', scope, key, json.dumps(value))

    def file(self, number, name):
        folder = os.path.join(self.folder, number)
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name)

    def copies(self, number, paths):
        folder = os.path.join(self.folder, number)
        shutil.rmtree(folder, ignore_errors=True)
        kept = []
        for position, path in enumerate(paths):
            target = self.file(number, f'{position}{os.path.splitext(path)[1]}')
            keep_copy(path, target)
            with contextlib.suppress(OSError):
                flush(target)
            kept.append(target)
        return kept

    def count(self):
        if not os.path.isfile(self.path):
            return 0, None
        last = self.query('SELECT scope, total FROM scopes ORDER BY rowid DESC LIMIT 1')
        if not last:
            return 0, None
        return self.query('SELECT COUNT(*) FROM units WHERE scope = ?', last[0][0])[0][0], last[0][1]

    def any(self):
        return os.path.isfile(self.path) and bool(self.query('SELECT 1 FROM units LIMIT 1'))
