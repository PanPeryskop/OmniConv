import json
import time
import uuid

from .broken_math import mended
from .saved_files import SavedStore

SCHEMA = """
CREATE TABLE IF NOT EXISTS library (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS library_owner ON library (owner, updated_at DESC);
CREATE TABLE IF NOT EXISTS library_files (
    library_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (library_id, file_id)
);
CREATE TABLE IF NOT EXISTS library_talks (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL,
    title TEXT NOT NULL,
    turns TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS library_talks_parent ON library_talks (library_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS library_notes (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS library_notes_parent ON library_notes (library_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS library_studies (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS library_studies_parent ON library_studies (library_id, kind, updated_at DESC);
"""
ALL = 'all'
HELD_FILES = (
    'SELECT f.file_id FROM library_files f JOIN library l ON l.id = f.library_id WHERE l.owner = ? '
    'UNION SELECT f.file_id FROM anki_deck_files f JOIN anki_decks d ON d.id = f.deck_id WHERE d.owner = ?')
MAX_TITLE = 200
MAX_TALK_TITLE = 90


def new_id():
    return uuid.uuid4().hex


def all_of(owner):
    return f'{ALL}:{owner}'


def files_told(turn):
    return {place['file_id'] for name in ('quotes', 'fragments', 'differences') for place in turn.get(name) or ()}


def short_title(text, limit=MAX_TALK_TITLE):
    text = ' '.join(text.split())
    return text if len(text) <= limit else f'{text[:limit].rsplit(" ", 1)[0]}...'


class LibraryStore(SavedStore):
    schema = SCHEMA
    folder_name = 'library'
    parent_table = 'library'
    files_table = 'library_files'
    key = 'library_id'

    def list(self, owner):
        return self.read(
            'SELECT l.id, l.title, l.created_at, l.updated_at, '
            '(SELECT COUNT(*) FROM library_files f WHERE f.library_id = l.id) AS files, '
            '(SELECT COUNT(*) FROM library_talks t WHERE t.library_id = l.id) AS talks, '
            '(SELECT COUNT(*) FROM library_notes n WHERE n.library_id = l.id) AS notes '
            'FROM library l WHERE l.owner = ? ORDER BY l.updated_at DESC', owner)

    def create(self, owner, title):
        library_id, now = new_id(), time.time()
        self.write('INSERT INTO library (id, owner, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)', library_id, owner, title[:MAX_TITLE], now, now)
        return library_id

    def rename(self, library_id, title):
        self.write('UPDATE library SET title = ?, updated_at = ? WHERE id = ?', title[:MAX_TITLE], time.time(), library_id)

    def touch(self, library_id):
        self.write('UPDATE library SET updated_at = ? WHERE id = ?', time.time(), library_id)

    def file_ids(self, library_id):
        return [row['file_id'] for row in self.read('SELECT file_id FROM library_files WHERE library_id = ? ORDER BY position, rowid', library_id)]

    def set_files(self, library_id, file_ids, sources):
        with self.lock:
            self.sync_files(library_id, file_ids, sources)
            for position, file_id in enumerate(file_ids):
                self.write('UPDATE library_files SET position = ? WHERE library_id = ? AND file_id = ?', position, library_id, file_id)
            self.touch(library_id)

    def children(self, table, library_id):
        return self.read(f'SELECT id, title, created_at, updated_at FROM {table} WHERE library_id = ? ORDER BY updated_at DESC', library_id)

    def talks(self, library_id):
        return self.children('library_talks', library_id)

    def notes(self, library_id):
        return self.children('library_notes', library_id)

    def child(self, table, child_id, owner):
        rows = self.read(f'SELECT c.* FROM {table} c JOIN library l ON l.id = c.library_id WHERE c.id = ? AND l.owner = ?', child_id, owner)
        return rows[0] if rows else None

    def talk(self, talk_id, owner):
        found = self.child('library_talks', talk_id, owner)
        if not found:
            rows = self.read('SELECT * FROM library_talks WHERE id = ? AND library_id = ?', talk_id, all_of(owner))
            found = {**rows[0], 'library_id': ALL} if rows else None
        return found and {**found, 'turns': [{**turn, 'answer': mended(turn.get('answer', ''))} for turn in json.loads(found['turns'])]}

    def forget_answers(self):
        held = {}
        with self.lock:
            for row in self.read('SELECT id, library_id, turns FROM library_talks WHERE library_id LIKE ?', f'{ALL}:%'):
                owner = row['library_id'].partition(':')[2]
                if owner not in held:
                    held[owner] = {found['file_id'] for found in self.read(HELD_FILES, owner, owner)}
                turns = json.loads(row['turns'])
                kept = [turn if files_told(turn) <= held[owner] else {'id': turn['id'], 'question': turn['question'], 'answer': '', 'status': 'gone'} for turn in turns]
                if kept != turns:
                    self.write('UPDATE library_talks SET turns = ?, updated_at = ? WHERE id = ?', json.dumps(kept, ensure_ascii=False), time.time(), row['id'])
            self.forget_studies(held)

    def forget_studies(self, held):
        from .gathering.drafts import drafts
        from .gathering.work import forgotten
        for row in self.read('SELECT id, library_id, kind, body FROM library_studies WHERE library_id LIKE ?', f'{ALL}:%'):
            owner = row['library_id'].partition(':')[2]
            if owner not in held:
                held[owner] = {found['file_id'] for found in self.read(HELD_FILES, owner, owner)}
            body = json.loads(row['body'])
            kept = forgotten(row['kind'], body, held[owner])
            if kept != body:
                self.write('UPDATE library_studies SET body = ? WHERE id = ?', json.dumps(kept, ensure_ascii=False), row['id'])
                drafts.drop(row['id'])

    def move_owner(self, owner, target):
        super().move_owner(owner, target)
        for table in ('library_talks', 'library_studies'):
            self.write(f'UPDATE {table} SET library_id = ? WHERE library_id = ?', all_of(target), all_of(owner))

    def delete_all(self, owner):
        for table in ('library_talks', 'library_studies'):
            self.write(f'DELETE FROM {table} WHERE library_id = ?', all_of(owner))
        return super().delete_all(owner)

    def note(self, note_id, owner):
        found = self.child('library_notes', note_id, owner)
        return found and {**found, 'body': mended(json.loads(found['body']))}

    def studies(self, library_id):
        rows = self.read('SELECT id, kind, title, body, created_at, updated_at FROM library_studies WHERE library_id = ? ORDER BY updated_at DESC', library_id)
        for row in rows:
            result = json.loads(row.pop('body')).get('result')
            row['score'] = result and {'got': result['got'], 'max': result['max']}
        return rows

    def study(self, study_id, owner):
        found = self.child('library_studies', study_id, owner)
        if not found:
            rows = self.read('SELECT * FROM library_studies WHERE id = ? AND library_id = ?', study_id, all_of(owner))
            found = {**rows[0], 'library_id': ALL} if rows else None
        return found and {**found, 'body': json.loads(found['body'])}

    def latest_study(self, library_id, kind):
        rows = self.read('SELECT id, body FROM library_studies WHERE library_id = ? AND kind = ? ORDER BY updated_at DESC LIMIT 1', library_id, kind)
        return {**rows[0], 'body': json.loads(rows[0]['body'])} if rows else None

    def save_study(self, library_id, kind, title, body, study_id=None):
        now, text = time.time(), json.dumps(body, ensure_ascii=False)
        with self.lock:
            if not library_id.startswith(f'{ALL}:') and not self.read('SELECT id FROM library WHERE id = ?', library_id):
                return None
            if study_id and self.write('UPDATE library_studies SET title = ?, body = ?, updated_at = ? WHERE id = ?', title[:MAX_TITLE], text, now, study_id):
                return study_id
            study_id = new_id()
            self.write('INSERT INTO library_studies (id, library_id, kind, title, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)', study_id, library_id, kind, title[:MAX_TITLE], text, now, now)
            self.touch(library_id)
        return study_id

    def change_study(self, study_id, change):
        with self.lock:
            rows = self.read('SELECT body FROM library_studies WHERE id = ?', study_id)
            if not rows:
                return None
            body = change(json.loads(rows[0]['body']))
            self.write('UPDATE library_studies SET body = ?, updated_at = ? WHERE id = ?', json.dumps(body, ensure_ascii=False), time.time(), study_id)
        return body

    def delete_study(self, study_id):
        self.write('DELETE FROM library_studies WHERE id = ?', study_id)

    def start_talk(self, library_id, question):
        talk_id, now = new_id(), time.time()
        self.write(
            'INSERT INTO library_talks (id, library_id, title, turns, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
            talk_id, library_id, short_title(question), '[]', now, now)
        return talk_id

    def change_turns(self, talk_id, change):
        with self.lock:
            rows = self.read('SELECT library_id, turns FROM library_talks WHERE id = ?', talk_id)
            if not rows:
                return False
            turns = change(json.loads(rows[0]['turns']))
            self.write('UPDATE library_talks SET turns = ?, updated_at = ? WHERE id = ?', json.dumps(turns, ensure_ascii=False), time.time(), talk_id)
            self.touch(rows[0]['library_id'])
        return True

    def add_turn(self, talk_id, turn, replace=None):
        return self.change_turns(talk_id, lambda turns: [*(other for other in turns if other['id'] != replace), turn])

    def end_turn(self, talk_id, turn_id, changes):
        def change(turns):
            return [{**{key: value for key, value in turn.items() if key != 'job'}, **changes} if turn['id'] == turn_id else turn for turn in turns]
        return self.change_turns(talk_id, change)

    def add_note(self, library_id, title, body):
        if not self.read('SELECT id FROM library WHERE id = ?', library_id):
            return None
        note_id, now = new_id(), time.time()
        self.write(
            'INSERT INTO library_notes (id, library_id, title, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
            note_id, library_id, title[:MAX_TITLE], json.dumps(body, ensure_ascii=False), now, now)
        self.touch(library_id)
        return note_id

    def delete_talk(self, talk_id):
        self.write('DELETE FROM library_talks WHERE id = ?', talk_id)

    def delete_note(self, note_id):
        self.write('DELETE FROM library_notes WHERE id = ?', note_id)

    def delete_rows(self, library_id):
        for table in ('library_talks', 'library_notes', 'library_studies'):
            self.write(f'DELETE FROM {table} WHERE library_id = ?', library_id)
        super().delete_rows(library_id)


library = LibraryStore()
