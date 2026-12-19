import gzip
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing

from ..utils.doc_cache import previews

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS anki_decks (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    cards INTEGER NOT NULL,
    state TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS anki_decks_owner ON anki_decks (owner, updated_at DESC);
CREATE TABLE IF NOT EXISTS anki_deck_files (
    deck_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (deck_id, file_id)
);
CREATE TABLE IF NOT EXISTS anki_deck_results (
    deck_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    result TEXT NOT NULL
);
"""
DECK_ID = re.compile(r'[A-Za-z0-9_-]{8,64}')
MAX_STATE = 20_000_000
MAX_TITLE = 200


def keep_copy(source, target):
    if os.path.exists(target):
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def used_files(state):
    used = {source.get('file_id') for source in state.get('sources') or [] if isinstance(source, dict)}
    for card in state.get('cards') or []:
        for place in (card.get('source'), card.get('image')) if isinstance(card, dict) else ():
            if isinstance(place, dict):
                used.add(place.get('file_id'))
    return {file_id for file_id in used if isinstance(file_id, str)}


class DeckStore:
    def __init__(self):
        self.path = None
        self.folder = None
        self.lock = threading.RLock()

    def init_app(self, app):
        data = str(app.config['DATA_FOLDER'])
        self.folder = os.path.join(data, 'anki')
        os.makedirs(self.folder, exist_ok=True)
        self.path = os.path.join(data, 'omniconv.db')
        with self.lock, closing(self.connect()) as db, db:
            db.executescript(SCHEMA)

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

    def owned(self, deck_id, owner):
        rows = self.read('SELECT * FROM anki_decks WHERE id = ? AND owner = ?', deck_id, owner)
        return rows[0] if rows else None

    def list(self, owner):
        return self.read('SELECT id, title, cards, created_at, updated_at FROM anki_decks WHERE owner = ? ORDER BY updated_at DESC', owner)

    def save(self, deck_id, owner, title, state, sources):
        text = json.dumps(state, ensure_ascii=False)
        if not DECK_ID.fullmatch(deck_id) or len(text) > MAX_STATE:
            return False
        now = time.time()
        with self.lock:
            changed = self.write(
                'INSERT INTO anki_decks (id, owner, title, cards, state, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) '
                'ON CONFLICT (id) DO UPDATE SET title = excluded.title, cards = excluded.cards, state = excluded.state, '
                'updated_at = excluded.updated_at WHERE owner = excluded.owner',
                deck_id, owner, str(title or '')[:MAX_TITLE], len(state.get('cards') or []), text, now, now,
            )
            if not changed:
                return False
            self.sync_files(deck_id, used_files(state), sources)
            if not state.get('job'):
                self.write('DELETE FROM anki_deck_results WHERE deck_id = ?', deck_id)
        return True

    def sync_files(self, deck_id, used, sources):
        stored = {row['file_id']: row['path'] for row in self.read('SELECT file_id, path FROM anki_deck_files WHERE deck_id = ?', deck_id)}
        folder = os.path.join(self.folder, deck_id)
        for file_id in used:
            job = sources(file_id)
            if not job or (file_id in stored and job.get('anki_saved', {}).get(deck_id) is job['anki']):
                continue
            os.makedirs(folder, exist_ok=True)
            path = stored.get(file_id) or os.path.join(folder, file_id + os.path.splitext(job['input_path'])[1].lower())
            keep_copy(job['input_path'], path)
            temporary = f'{path}.tmp'
            with gzip.open(temporary, 'wt', encoding='utf-8') as output:
                json.dump(job['anki'], output, ensure_ascii=False)
            os.replace(temporary, f'{path}.json.gz')
            self.write('INSERT OR REPLACE INTO anki_deck_files (deck_id, file_id, name, path) VALUES (?, ?, ?, ?)', deck_id, file_id, job['original_filename'], path)
            job.setdefault('anki_saved', {})[deck_id] = job['anki']
        for file_id in set(stored) - used:
            self.write('DELETE FROM anki_deck_files WHERE deck_id = ? AND file_id = ?', deck_id, file_id)
            for path in (stored[file_id], f'{stored[file_id]}.json.gz'):
                self.remove_file(path)

    def remove_file(self, path):
        previews.release(path)
        try:
            os.remove(path)
        except OSError as error:
            logger.debug('Deck file could not be removed: %s', error)

    def source(self, file_id, owner):
        rows = self.read(
            'SELECT f.* FROM anki_deck_files f JOIN anki_decks d ON d.id = f.deck_id WHERE f.file_id = ? AND d.owner = ?', file_id, owner)
        for row in rows:
            try:
                with gzip.open(f'{row["path"]}.json.gz', 'rt', encoding='utf-8') as handle:
                    material = json.load(handle)
            except (OSError, ValueError):
                continue
            if os.path.isfile(row['path']):
                return {'name': row['name'], 'path': row['path'], 'material': material}
        return None

    def attach(self, deck_id, owner, job_id, result):
        if self.write('UPDATE anki_decks SET cards = cards + ? WHERE id = ? AND owner = ?', len(result['cards']), deck_id, owner):
            self.write('INSERT OR REPLACE INTO anki_deck_results (deck_id, job_id, result) VALUES (?, ?, ?)', deck_id, job_id, json.dumps(result, ensure_ascii=False))

    def result(self, job_id, owner):
        rows = self.read(
            'SELECT r.result FROM anki_deck_results r JOIN anki_decks d ON d.id = r.deck_id WHERE r.job_id = ? AND d.owner = ?', job_id, owner)
        return json.loads(rows[0]['result']) if rows else None

    def delete(self, deck_id, owner):
        with self.lock:
            if not self.owned(deck_id, owner):
                return False
            for row in self.read('SELECT path FROM anki_deck_files WHERE deck_id = ?', deck_id):
                previews.release(row['path'])
            for table, column in (('anki_deck_files', 'deck_id'), ('anki_deck_results', 'deck_id'), ('anki_decks', 'id')):
                self.write(f'DELETE FROM {table} WHERE {column} = ?', deck_id)
            shutil.rmtree(os.path.join(self.folder, deck_id), ignore_errors=True)
        return True

    def delete_all(self, owner):
        return sum(self.delete(deck['id'], owner) for deck in self.list(owner))


decks = DeckStore()
