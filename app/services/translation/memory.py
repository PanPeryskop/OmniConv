import csv
import io
import time
from contextlib import closing

from ...utils.exceptions import CodedError
from ..library import new_id
from ..saved_files import SavedStore

SCHEMA = """
CREATE TABLE IF NOT EXISTS glossaries (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS glossary_terms (
    glossary_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    term TEXT NOT NULL,
    translation TEXT NOT NULL,
    kept INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (glossary_id, position)
);
CREATE TABLE IF NOT EXISTS translation_memory (
    owner TEXT NOT NULL,
    source_language TEXT NOT NULL,
    target_language TEXT NOT NULL,
    style TEXT NOT NULL,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (owner, source_language, target_language, style, source)
);
"""
MAX_TERMS = 2000
MAX_TERM = 120
MAX_TITLE = 60
MAX_NOTE = 200
MAX_CSV = 2_000_000
TRUE = ('1', 'x', 'yes', 'tak', 'ja', 'sí', 'si', 'true')
FORMULA_STARTS = ('=', '+', '-', '@', '\t')
HEADER = ('term', 'translation', 'keep', 'note')


def cleaned(value, limit):
    return ' '.join(value.split())[:limit] if isinstance(value, str) else ''


def checked_terms(raw):
    if not isinstance(raw, list) or len(raw) > MAX_TERMS:
        raise CodedError('err_glossary_terms', 'The list of terms is wrong', max=MAX_TERMS)
    found = {}
    for item in raw:
        item = item if isinstance(item, dict) else {}
        term, wanted, kept = cleaned(item.get('term'), MAX_TERM), cleaned(item.get('translation'), MAX_TERM), item.get('kept') is True
        if term and (wanted or kept):
            found[term.casefold()] = {'term': term, 'translation': '' if kept else wanted, 'kept': kept, 'note': cleaned(item.get('note'), MAX_NOTE)}
    return list(found.values())


def plain_cell(text):
    return text[1:] if text[:1] == "'" and text[1:2] in FORMULA_STARTS else text


def read_csv(data):
    if len(data) > MAX_CSV:
        raise CodedError('err_glossary_file', 'This file cannot be read')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1250', 'replace')
    first = text.split('\n', 1)[0]
    mark = max(';,\t', key=first.count)
    try:
        rows = [row for row in csv.reader(io.StringIO(text), delimiter=mark) if any(cell.strip() for cell in row)]
    except csv.Error as error:
        raise CodedError('err_glossary_file', 'This file cannot be read') from error
    if rows and [cell.strip().casefold() for cell in rows[0][:2]] == list(HEADER[:2]):
        rows = rows[1:]
    rows = [[plain_cell(cell) for cell in row] for row in rows]
    terms = [{'term': row[0], 'translation': row[1] if len(row) > 1 else '', 'kept': len(row) > 2 and row[2].strip().casefold() in TRUE, 'note': row[3] if len(row) > 3 else ''} for row in rows]
    checked = checked_terms(terms[:MAX_TERMS])
    if not checked:
        raise CodedError('err_glossary_file', 'This file has no terms')
    return checked


def safe_cell(text):
    return f"'{text}" if text[:1] in FORMULA_STARTS else text


def write_csv(terms):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=';', lineterminator='\r\n')
    writer.writerow(HEADER)
    writer.writerows([safe_cell(item['term']), safe_cell(item['translation']), 'x' if item['kept'] else '', safe_cell(item['note'])] for item in terms)
    return out.getvalue().encode('utf-8-sig')


class Glossaries(SavedStore):
    schema = SCHEMA
    folder_name = 'translations'
    parent_table = 'glossaries'

    def list(self, owner):
        return self.read(
            'SELECT g.id, g.title, (SELECT COUNT(*) FROM glossary_terms t WHERE t.glossary_id = g.id) AS count FROM glossaries g WHERE g.owner = ? ORDER BY g.title COLLATE NOCASE', owner)

    def load(self, glossary_id, owner):
        row = self.owned(glossary_id, owner)
        if not row:
            raise CodedError('err_glossary_gone', 'This glossary no longer exists')
        terms = self.read('SELECT term, translation, kept, note FROM glossary_terms WHERE glossary_id = ? ORDER BY position', glossary_id)
        return {'id': row['id'], 'title': row['title'], 'terms': [{**item, 'kept': bool(item['kept'])} for item in terms]}

    def save(self, owner, title, terms, glossary_id=None):
        title, terms = cleaned(title, MAX_TITLE), checked_terms(terms)
        if not title:
            raise CodedError('err_glossary_title', 'Give the glossary a name')
        with self.lock:
            if glossary_id:
                self.load(glossary_id, owner)
            glossary_id = glossary_id or new_id()
            with closing(self.connect()) as db, db:
                db.execute(
                    'INSERT INTO glossaries (id, owner, title, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at',
                    (glossary_id, owner, title, time.time()))
                db.execute('DELETE FROM glossary_terms WHERE glossary_id = ?', (glossary_id,))
                db.executemany('INSERT INTO glossary_terms (glossary_id, position, term, translation, kept, note) VALUES (?, ?, ?, ?, ?, ?)', [
                    (glossary_id, position, item['term'], item['translation'], item['kept'], item['note']) for position, item in enumerate(terms)])
        return glossary_id

    def terms(self, glossary_id, owner):
        return [(item['term'], item['translation'], item['kept']) for item in self.load(glossary_id, owner)['terms']]

    def delete(self, glossary_id, owner):
        with self.lock:
            if not self.owned(glossary_id, owner):
                return False
            self.write('DELETE FROM glossary_terms WHERE glossary_id = ?', glossary_id)
            self.write('DELETE FROM glossaries WHERE id = ?', glossary_id)
        return True


class TranslationMemory(SavedStore):
    schema = SCHEMA
    folder_name = 'translations'
    parent_table = 'translation_memory'

    def find(self, owner, languages, style, texts):
        rows = self.read('SELECT source, target FROM translation_memory WHERE owner = ? AND source_language = ? AND target_language = ? AND style = ?', owner, *languages, style)
        wanted = set(texts)
        return {row['source']: row['target'] for row in rows if row['source'] in wanted}

    def keep(self, owner, languages, style, pairs):
        now = time.time()
        with self.lock, closing(self.connect()) as db, db:
            db.executemany(
                'INSERT OR REPLACE INTO translation_memory (owner, source_language, target_language, style, source, target, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                [(owner, *languages, style, source, target, now) for source, target in pairs])

    def count(self, owner):
        return self.read('SELECT COUNT(*) AS found FROM translation_memory WHERE owner = ?', owner)[0]['found']

    def clear(self, owner):
        return self.write('DELETE FROM translation_memory WHERE owner = ?', owner)

    def move_owner(self, owner, target):
        self.write('UPDATE OR REPLACE translation_memory SET owner = ? WHERE owner = ?', target, owner)


glossaries = Glossaries()
translation_memory = TranslationMemory()
