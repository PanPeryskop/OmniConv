import contextlib
import logging
import os
import sqlite3
import threading
import time
from functools import lru_cache

import pymupdf

from ..utils.doc_cache import previews
from ..utils.exceptions import public_message

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    src TEXT NOT NULL DEFAULT '',
    dst TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    error TEXT,
    error_code TEXT,
    output_path TEXT,
    output_name TEXT,
    input_size INTEGER,
    output_size INTEGER,
    created_at REAL NOT NULL,
    finished_at REAL,
    expires_at REAL,
    url TEXT
);
CREATE INDEX IF NOT EXISTS jobs_owner_created ON jobs (owner, created_at DESC);
"""

FINISHED = ('completed', 'failed', 'cancelled', 'interrupted')
TEMPORARY = "kind IN ('convert', 'compress')"
RECORD_SECONDS = 24 * 3600
INTERRUPTED_SECONDS = 14 * 24 * 3600
MAX_LISTED = 500
SCANNED = ('scan', 'searchable', 'ocr')
DELETE_BATCH = 500


@lru_cache(maxsize=500)
def has_many_pages(path):
    try:
        with pymupdf.open(path) as doc:
            return doc.is_pdf and doc.page_count > 1
    except (OSError, RuntimeError):
        return False


class JobRegistry:
    def __init__(self):
        self.path = None
        self.retention_seconds = 24 * 3600
        self._lock = threading.Lock()
        self._progress = {}
        self.interrupted = {}

    def init_app(self, app):
        folder = str(app.config['DATA_FOLDER'])
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, 'omniconv.db')
        self.retention_seconds = float(app.config['RESULT_RETENTION_HOURS']) * 3600
        with self._lock, contextlib.closing(self._connect()) as db, db:
            db.execute('PRAGMA journal_mode = WAL')
            db.executescript(SCHEMA)
            if 'url' not in {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}:
                db.execute('ALTER TABLE jobs ADD COLUMN url TEXT')
        self.interrupted = {}
        try:
            self._end_interrupted()
        except sqlite3.OperationalError:
            logger.exception('The list of jobs could not be updated')

    def _end_interrupted(self):
        with self._lock, contextlib.closing(self._connect()) as db, db:
            interrupted = db.execute("SELECT id, title, output_path FROM jobs WHERE status = 'running' ORDER BY created_at").fetchall()
            db.execute(
                "UPDATE jobs SET status = 'failed', error_code = 'err_job_interrupted', output_path = NULL, finished_at = ?, expires_at = ? "
                "WHERE status = 'running'",
                (time.time(), time.time() + self.record_seconds),
            )
            db.execute(f"UPDATE jobs SET expires_at = NULL WHERE status = 'completed' AND NOT {TEMPORARY}")
        self.interrupted = {row['id']: row['title'] for row in interrupted}
        for row in interrupted:
            self._remove_file(row['output_path'])

    @property
    def record_seconds(self):
        return self.retention_seconds or RECORD_SECONDS

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _write(self, sql, params=()):
        if not self.path:
            return 0
        with self._lock:
            db = self._connect()
            try:
                with db:
                    return db.execute(sql, params).rowcount
            finally:
                db.close()

    def _read(self, sql, params=()):
        if not self.path:
            return []
        db = self._connect()
        try:
            return [dict(row) for row in db.execute(sql, params).fetchall()]
        finally:
            db.close()

    def start(self, job_id, owner, kind, title, src='', dst='', url=None):
        self._write(
            "INSERT OR REPLACE INTO jobs (id, owner, kind, title, src, dst, status, created_at, url) "
            "VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?)",
            (job_id, owner or 'anonymous', kind, title or '', src or '', dst or '', time.time(), url),
        )
        self._progress[job_id] = 0

    def expect(self, job_id, output_path):
        self._write("UPDATE jobs SET output_path = ? WHERE id = ? AND status = 'running'", (output_path, job_id))

    def progress(self, job_id, value):
        if job_id in self._progress:
            self._progress[job_id] = float(value or 0)

    def complete(self, job_id, output_path, input_size=None, output_size=None, title=None):
        self._progress.pop(job_id, None)
        if output_size is None and output_path and os.path.isfile(output_path):
            output_size = os.path.getsize(output_path)
        now = time.time()
        self._write(
            "UPDATE jobs SET status = 'completed', output_path = ?, output_name = ?, input_size = ?, output_size = ?, "
            "title = COALESCE(?, title), finished_at = ?, error = NULL, error_code = NULL, "
            f"expires_at = CASE WHEN {TEMPORARY} THEN ? END WHERE id = ?",
            (output_path, os.path.basename(output_path or ''), input_size, output_size, title, now,
             now + self.retention_seconds if self.retention_seconds else None, job_id),
        )

    def fail(self, job_id, error=None, error_code=None, cancelled=False):
        self._progress.pop(job_id, None)
        now = time.time()
        self._write(
            "UPDATE jobs SET status = ?, error = ?, error_code = ?, output_path = NULL, finished_at = ?, expires_at = ? "
            "WHERE id = ? AND status = 'running'",
            ('cancelled' if cancelled else 'failed', (public_message(error) if error else None), error_code, now,
             now + self.record_seconds, job_id),
        )

    def interrupt(self, job_id, error_code=None):
        self._progress.pop(job_id, None)
        now = time.time()
        self._write(
            "UPDATE jobs SET status = 'interrupted', error = NULL, error_code = ?, output_path = NULL, finished_at = ?, expires_at = ? "
            "WHERE id = ? AND status NOT IN ('interrupted', 'completed')",
            (error_code, now, now + INTERRUPTED_SECONDS, job_id),
        )

    def resume(self, job_id):
        self._write(
            "UPDATE jobs SET status = 'running', error = NULL, error_code = NULL, finished_at = NULL, expires_at = NULL WHERE id = ? AND status = 'interrupted'",
            (job_id,),
        )
        self._progress[job_id] = 0

    def known_ids(self):
        return {row['id'] for row in self._read('SELECT id FROM jobs')}

    def forget_deck_runs(self, owner, deck_id):
        self._write(
            "DELETE FROM jobs WHERE owner = ? AND kind = 'anki' AND src = ? AND dst = 'cards' AND status != 'running'",
            (owner, deck_id),
        )

    def set_retention(self, hours):
        self.retention_seconds = float(hours) * 3600
        self._write(
            f"UPDATE jobs SET expires_at = finished_at + ? WHERE status = 'completed' AND {TEMPORARY}",
            (self.retention_seconds or None,),
        )

    def move_output(self, job_id, output_path):
        self._write(
            "UPDATE jobs SET output_path = ?, output_name = ? WHERE id = ?",
            (output_path, os.path.basename(output_path), job_id),
        )

    def _decorate(self, row):
        row['progress'] = 100 if row['status'] == 'completed' else self._progress.get(row['id'], 0)
        row['file_available'] = bool(
            row['status'] == 'completed' and row['output_path'] and os.path.isfile(row['output_path'])
        )
        if row['file_available'] and row['dst'] in SCANNED and has_many_pages(row['output_path']):
            row['many_pages'] = True
        row.pop('output_path', None)
        row.pop('owner', None)
        return row

    def list(self, owner, limit=MAX_LISTED):
        rows = self._read(
            "SELECT * FROM jobs WHERE owner = ? AND (expires_at IS NULL OR expires_at > ?) "
            "ORDER BY created_at DESC LIMIT ?",
            (owner, time.time(), limit),
        )
        return [self._decorate(row) for row in rows]

    def get(self, job_id, owner):
        rows = self._read(
            "SELECT * FROM jobs WHERE id = ? AND owner = ? AND (expires_at IS NULL OR expires_at > ?)",
            (job_id, owner, time.time()),
        )
        return rows[0] if rows else None

    def _remove_file(self, path):
        if not path or not os.path.isfile(path):
            return
        still_used = self._read(
            "SELECT 1 FROM jobs WHERE output_path = ? AND status = 'completed' AND (expires_at IS NULL OR expires_at > ?) LIMIT 1",
            (path, time.time()),
        )
        if not still_used:
            previews.release(path)
            try:
                os.remove(path)
            except OSError as error:
                logger.warning('Result file could not be removed: %s', error)

    def delete(self, job_id, owner):
        row = self.get(job_id, owner)
        if not row or row['status'] not in FINISHED:
            return False
        self._write("DELETE FROM jobs WHERE id = ?", (job_id,))
        self._remove_file(row['output_path'])
        return True

    def delete_finished(self, owner, running=False):
        rows = self._read(
            "SELECT id, output_path FROM jobs WHERE owner = ? AND (status IN ('completed', 'failed', 'cancelled') OR ?)",
            (owner, running),
        )
        self._forget(rows)
        return len(rows)

    def _forget(self, rows):
        for start in range(0, len(rows), DELETE_BATCH):
            ids = [row['id'] for row in rows[start:start + DELETE_BATCH]]
            self._write(f"DELETE FROM jobs WHERE id IN ({', '.join('?' * len(ids))})", ids)
        for row in rows:
            self._progress.pop(row['id'], None)
            self._remove_file(row['output_path'])

    def cleanup_expired(self):
        rows = self._read("SELECT id, output_path FROM jobs WHERE expires_at IS NOT NULL AND expires_at <= ?", (time.time(),))
        self._forget(rows)
        return len(rows)

    def running_jobs(self, owner):
        return [row['id'] for row in self._read("SELECT id FROM jobs WHERE owner = ? AND status = 'running'", (owner,))]

    def running_ids(self):
        return {row['id'] for row in self._read("SELECT id FROM jobs WHERE status = 'running'")}

    def fail_orphans(self, orphan_ids):
        for job_id in orphan_ids:
            self.fail(job_id, error_code='err_job_lost')
        running = self.running_ids()
        for job_id in list(self._progress):
            if job_id not in running:
                self._progress.pop(job_id, None)

    def move_owner(self, owner, target):
        self._write("UPDATE jobs SET owner = ? WHERE owner = ?", (target, owner))

    def other_owners(self, target):
        return {row['owner'] for row in self._read("SELECT DISTINCT owner FROM jobs WHERE owner != ?", (target,))}

    def count_others(self, target):
        return self._read("SELECT COUNT(*) AS found FROM jobs WHERE owner != ?", (target,))[0]['found']


registry = JobRegistry()
