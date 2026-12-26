import gzip
import json
import logging
import os
import shutil
import sqlite3
import threading
from contextlib import closing

from ..utils.doc_cache import previews

logger = logging.getLogger(__name__)


def keep_copy(source, target):
    if os.path.exists(target):
        return
    try:
        if not os.access(source, os.W_OK):
            raise PermissionError(source)
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


class SavedStore:
    schema = ''
    folder_name = ''
    parent_table = ''
    files_table = ''
    key = ''

    def __init__(self):
        self.path = None
        self.folder = None
        self.lock = threading.RLock()
        self.on_removed = lambda: None

    def init_app(self, app):
        data = str(app.config['DATA_FOLDER'])
        self.folder = os.path.join(data, self.folder_name)
        os.makedirs(self.folder, exist_ok=True)
        self.path = os.path.join(data, 'omniconv.db')
        with self.lock, closing(self.connect()) as db, db:
            db.executescript(self.schema)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def read(self, sql, *params):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(sql, params).fetchall()]

    def write(self, sql, *params):
        with self.lock, closing(self.connect()) as db, db:
            return db.execute(sql, params).rowcount

    def owned(self, parent_id, owner):
        rows = self.read(f'SELECT * FROM {self.parent_table} WHERE id = ? AND owner = ?', parent_id, owner)
        return rows[0] if rows else None

    def move_owner(self, owner, target):
        self.write(f'UPDATE {self.parent_table} SET owner = ? WHERE owner = ?', target, owner)

    def other_owners(self, target):
        return {row['owner'] for row in self.read(f'SELECT DISTINCT owner FROM {self.parent_table} WHERE owner != ?', target)}

    def count_others(self, target):
        return self.read(f'SELECT COUNT(*) AS found FROM {self.parent_table} WHERE owner != ?', target)[0]['found']

    def stored(self, parent_id):
        return {row['file_id']: row['path'] for row in self.read(f'SELECT file_id, path FROM {self.files_table} WHERE {self.key} = ?', parent_id)}

    def saved_ids(self):
        return {row['file_id'] for row in self.read(f'SELECT DISTINCT file_id FROM {self.files_table}')}

    def sync_files(self, parent_id, used, sources):
        with self.lock:
            stored = self.stored(parent_id)
            for file_id in used:
                job = sources(file_id)
                if job:
                    self.store_file(parent_id, file_id, job, stored.get(file_id))
            removed = set(stored) - set(used)
            for file_id in removed:
                self.write(f'DELETE FROM {self.files_table} WHERE {self.key} = ? AND file_id = ?', parent_id, file_id)
                self.remove_files(stored[file_id])
        if removed:
            self.on_removed()

    def store_file(self, parent_id, file_id, job, old=None):
        mark = (self.files_table, parent_id)
        if old and job.get('saved_in', {}).get(mark) is job['anki']:
            return
        folder = os.path.join(self.folder, parent_id)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, file_id + os.path.splitext(job['input_path'])[1].lower())
        keep_copy(job['input_path'], path)
        temporary = f'{path}.tmp'
        with gzip.open(temporary, 'wt', encoding='utf-8') as output:
            json.dump(job['anki'], output, ensure_ascii=False)
        os.replace(temporary, f'{path}.json.gz')
        self.write(
            f'INSERT INTO {self.files_table} ({self.key}, file_id, name, path) VALUES (?, ?, ?, ?) '
            f'ON CONFLICT ({self.key}, file_id) DO UPDATE SET name = excluded.name, path = excluded.path',
            parent_id, file_id, job['original_filename'], path,
        )
        if old and old != path:
            self.remove_files(old)
        job.setdefault('saved_in', {})[mark] = job['anki']

    def refresh(self, file_id, job):
        with self.lock:
            for row in self.read(f'SELECT {self.key} AS parent, path FROM {self.files_table} WHERE file_id = ?', file_id):
                self.store_file(row['parent'], file_id, job, row['path'])

    def remove_files(self, path):
        previews.release(path)
        for name in (path, f'{path}.json.gz'):
            try:
                os.remove(name)
            except OSError as error:
                logger.debug('Saved file could not be removed: %s', error)

    def source(self, file_id, owner):
        rows = self.read(
            f'SELECT f.* FROM {self.files_table} f JOIN {self.parent_table} p ON p.id = f.{self.key} WHERE f.file_id = ? AND p.owner = ?', file_id, owner)
        for row in rows:
            try:
                with gzip.open(f'{row["path"]}.json.gz', 'rt', encoding='utf-8') as handle:
                    material = json.load(handle)
            except (OSError, ValueError):
                continue
            if os.path.isfile(row['path']):
                return {'name': row['name'], 'path': row['path'], 'material': material}
        return None

    def delete(self, parent_id, owner):
        with self.lock:
            if not self.owned(parent_id, owner):
                return False
            for path in self.stored(parent_id).values():
                previews.release(path)
            self.delete_rows(parent_id)
            shutil.rmtree(os.path.join(self.folder, parent_id), ignore_errors=True)
        self.on_removed()
        return True

    def delete_rows(self, parent_id):
        self.write(f'DELETE FROM {self.files_table} WHERE {self.key} = ?', parent_id)
        self.write(f'DELETE FROM {self.parent_table} WHERE id = ?', parent_id)

    def delete_all(self, owner):
        return sum(self.delete(row['id'], owner) for row in self.read(f'SELECT id FROM {self.parent_table} WHERE owner = ?', owner))
