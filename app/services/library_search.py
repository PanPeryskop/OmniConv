import heapq
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date
from itertools import islice

import numpy

from .anki_source import status_of
from .doc_index import BATCH, CANDIDATES, CANDIDATES_ON_PROCESSOR, document_index, mark_of, spread
from .doc_search import search_passages, stem
from .finder import finder, index_words
from .library import library
from .search_models import SearchModelError, search_models

logger = logging.getLogger(__name__)

VERSION = '1'
SCHEMA = """
CREATE TABLE IF NOT EXISTS passage_details (version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS passage_files (file_id TEXT PRIMARY KEY, stamp TEXT NOT NULL, status TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS passages (id INTEGER PRIMARY KEY, file_id TEXT NOT NULL, mark TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS passages_file ON passages (file_id, mark);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_words USING fts5 (title, words, content='', contentless_delete=1);
"""
MINE = "JOIN found_items i ON i.key = 'file:' || p.file_id AND i.owner = ? JOIN passage_files f ON f.file_id = p.file_id AND f.stamp = i.stamp"
UNREADABLE = ('needs_ocr', 'needs_speech', 'empty', 'broken')
MAX_TERMS = 40
WORD_HITS = 200
MEANING_HITS = 60
TITLE_WEIGHT = 1.5
WORDS_SHARE = 0.4
PATIENCE = 20
FILES_AT_ONCE = 20
VECTORS_AT_ONCE = 2000
LIMIT = 12
COMMON = frozenset(index_words(
    'a aby ale albo bo by byc byl byla bylo byly co czego czy dla do gdy gdzie go i ich ile ilu im ja jak jaka jaki jakie jakiego jakiej jakich jakim jej jego jest jestem juz kiedy kto ktora ktore ktory '
    'ktorej ktorego ma mam mi mnie moj moja moje mojego mojej moich moim mozna moge na nad nie niz o od on ona oni po pod przez przy sa sie swoj ta tak tam te tego tej ten to tu tym u w we z za ze zeby '
    'about an and any are as at be been but by can could did does for from had has have he her his how in into is it its me my not of on or our she should so than that the their them there they this those '
    'was we were what when where which who whom why will with would you your der die das den dem ein eine einen einer ist sind war wie was wer wo wann warum und oder mit von zu im fur auf nicht ich mein meine '
    'el la los las un una es son era como que quien donde cuando cual por para con de del en y no se mi mis su'
))


def wanted_words(texts):
    return [word for word in dict.fromkeys(word for text in texts for word in index_words(text)) if word not in COMMON][:MAX_TERMS]


def expression(wanted):
    return ' OR '.join(dict.fromkeys(f'"{stem(word)}"{"*" if len(word) > 3 and not word.isdigit() else ""}' for word in wanted))


def added_on(file_id):
    from .anki_decks import decks
    rows = library.read('SELECT path FROM library_files WHERE file_id = ?', file_id) or decks.read('SELECT path FROM anki_deck_files WHERE file_id = ?', file_id)
    try:
        details = os.stat(rows[0]['path'])
    except (IndexError, OSError):
        return None
    return date.fromtimestamp(getattr(details, 'st_birthtime', details.st_mtime)).isoformat()


def ranking_text(passage):
    return '\n'.join(part for part in (passage['file'], passage['chapter'], passage['text']) if part)


class LibrarySearch:
    def __init__(self):
        self.path = None
        self.lock = threading.RLock()

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), 'search.db')
        with self.lock, closing(self.connect()) as db, db:
            db.executescript(SCHEMA)
            if db.execute('SELECT version FROM passage_details').fetchone() != (VERSION,):
                for table in ('passages', 'passage_files', 'passage_details'):
                    db.execute(f'DELETE FROM {table}')
                db.execute("INSERT INTO passage_words (passage_words) VALUES ('delete-all')")
                db.execute("INSERT INTO passage_words (passage_words, rank) VALUES ('secure-delete', 1)")
                db.execute('INSERT INTO passage_details VALUES (?)', (VERSION,))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute('PRAGMA secure_delete = ON')
        return db

    def sync(self, owner, check=lambda: None, on_progress=lambda *_: None):
        finder.sync(owner, now=True)
        with self.lock, closing(self.connect()) as db:
            self.drop_missing(db)
            stale = db.execute(
                "SELECT substr(i.key, 6), i.stamp, i.about FROM found_items i LEFT JOIN passage_files f ON f.file_id = substr(i.key, 6) "
                "WHERE i.owner = ? AND i.key LIKE 'file:%' AND f.stamp IS NOT i.stamp", (owner,)).fetchall()
            for start in range(0, len(stale), FILES_AT_ONCE):
                check()
                on_progress(start, len(stale))
                with db:
                    for file_id, stamp, about in stale[start:start + FILES_AT_ONCE]:
                        self.store(db, owner, file_id, stamp, json.loads(about))

    @staticmethod
    def drop(db, file_ids):
        for file_id in file_ids:
            db.execute('DELETE FROM passage_words WHERE rowid IN (SELECT id FROM passages WHERE file_id = ?)', (file_id,))
            db.execute('DELETE FROM passages WHERE file_id = ?', (file_id,))
            db.execute('DELETE FROM passage_files WHERE file_id = ?', (file_id,))

    def drop_missing(self, db):
        with db:
            self.drop(db, [row[0] for row in db.execute("SELECT file_id FROM passage_files WHERE NOT EXISTS (SELECT 1 FROM found_items WHERE key = 'file:' || file_id)").fetchall()])

    def clean(self):
        with self.lock, closing(self.connect()) as db:
            self.drop_missing(db)

    def store(self, db, owner, file_id, stamp, about):
        from .anki_decks import decks
        self.drop(db, [file_id])
        source = library.source(file_id, owner) or decks.source(file_id, owner)
        status, passages = 'broken', []
        if source:
            try:
                status = status_of(source['material'])
                passages = search_passages([{**source['material'], 'name': about['title'], 'id': file_id}])
            except (KeyError, TypeError, ValueError):
                logger.warning('A saved file could not be prepared for questions', exc_info=True)
        if not passages and status not in UNREADABLE:
            status = 'empty'
        for passage in passages:
            number = db.execute('INSERT INTO passages (file_id, mark, body) VALUES (?, ?, ?)', (file_id, mark_of(passage['text']), json.dumps(passage, ensure_ascii=False))).lastrowid
            title = ' '.join(index_words(f'{about["title"]} {about["parent"]} {passage["chapter"]}'))
            db.execute('INSERT INTO passage_words (rowid, title, words) VALUES (?, ?, ?)', (number, title, ' '.join(index_words(passage['text']))))
        db.execute('INSERT INTO passage_files VALUES (?, ?, ?)', (file_id, stamp, status))

    def files(self, owner, files=None, check=lambda: None):
        self.sync(owner, check)
        with closing(self.connect()) as db:
            rows = db.execute(f'SELECT DISTINCT p.file_id, f.status, f.stamp, i.about FROM passage_files p {MINE}', (owner,)).fetchall()
        found = [(file_id, status, stamp, json.loads(about)['title']) for file_id, status, stamp, about in rows if files is None or file_id in files]
        return sorted(found, key=lambda row: (row[3].casefold(), row[0]))

    def unknown_words(self, owner, words, files):
        with closing(self.connect()) as db:
            return [word for word in words if not self.by_words(db, owner, [word], files)]

    def find(self, owner, questions, terms=(), limit=LIMIT, files=None, patience=PATIENCE, check=lambda: None, on_progress=lambda *_: None):
        self.sync(owner, check, on_progress)
        with closing(self.connect()) as db:
            state = db.execute(f'SELECT DISTINCT p.file_id, f.status, i.about FROM passage_files p {MINE}', (owner,)).fetchall()
            if files is not None:
                state = [row for row in state if row[0] in files]
            allowed = {row[0] for row in state if row[1] not in UNREADABLE}
            counted = self.by_words(db, owner, wanted_words([*questions, *terms]), allowed)
            order, precise = None, False
            if search_models.ready() and allowed:
                try:
                    order, precise = self.by_meaning(db, owner, questions, counted, allowed, patience, check, on_progress), True
                except SearchModelError as error:
                    logger.warning('The library is searched by words only: %s', error)
            if order is None:
                order = sorted(counted, key=lambda number: -counted[number])
            passages = self.read(db, owner, order, limit)
        added = {file_id: added_on(file_id) for file_id in {passage['file_id'] for passage in passages}}
        passages = [{**passage, 'added': added[passage['file_id']]} for passage in passages]
        return {
            'passages': passages, 'searched': len(allowed), 'precise': precise,
            'unsearched': [{'file_id': file_id, 'file': json.loads(about)['title'], 'reason': status} for file_id, status, about in state if status != 'ready'],
        }

    @staticmethod
    def by_words(db, owner, wanted, allowed):
        if not wanted or not allowed:
            return {}
        rows = db.execute(
            f'SELECT p.id, p.file_id, -bm25(passage_words, {TITLE_WEIGHT}, 1.0) AS score FROM passage_words JOIN passages p ON p.id = passage_words.rowid {MINE} '
            'WHERE passage_words MATCH ? ORDER BY score DESC', (owner, expression(wanted)))
        return {number: score for number, _file_id, score in islice((row for row in rows if row[1] in allowed), WORD_HITS)}

    def by_meaning(self, db, owner, questions, counted, allowed, patience, check, on_progress):
        asked = search_models.question_vectors(questions).astype(numpy.float32).sum(axis=0)
        self.fill_vectors(db, owner, counted, allowed, patience, check, on_progress)
        meaning = dict(heapq.nlargest(MEANING_HITS, self.likeness(db, owner, asked, allowed, check), key=lambda item: item[1]))
        meaning.update(self.likeness(db, owner, asked, allowed, check, [number for number in counted if number not in meaning]))
        numbers = list({**meaning, **counted})
        if not numbers:
            return []
        lowest = min(meaning.values(), default=0)
        merged = (1 - WORDS_SHARE) * spread([meaning.get(number, lowest) for number in numbers]) + WORDS_SHARE * spread([counted.get(number, 0) for number in numbers])
        order = [numbers[place] for place in numpy.argsort(-merged, kind='stable')]
        check()
        chosen = self.read(db, owner, order, CANDIDATES_ON_PROCESSOR if search_models.device == 'cpu' else CANDIDATES)
        scores = search_models.scores(questions[-1], [ranking_text(passage) for passage in chosen])
        best = [chosen[place]['id'] for place in sorted(range(len(scores)), key=lambda place: -scores[place])]
        return best + [number for number in order if number not in set(best)]

    @staticmethod
    def fill_vectors(db, owner, counted, allowed, patience, check, on_progress):
        missing = [number for number, file_id in db.execute(
            f'SELECT p.id, p.file_id FROM passages p {MINE} LEFT JOIN vectors v ON v.file_id = p.file_id AND v.mark = p.mark WHERE v.mark IS NULL', (owner,)) if file_id in allowed]
        missing.sort(key=lambda number: -counted.get(number, 0))
        until = time.monotonic() + patience
        for start in range(0, len(missing), BATCH):
            if time.monotonic() > until:
                return
            check()
            on_progress(start, len(missing))
            part = missing[start:start + BATCH]
            rows = db.execute(f'SELECT body FROM passages WHERE id IN ({",".join("?" * len(part))})', part).fetchall()
            document_index.vectors([json.loads(body) for (body,) in rows], check, lambda *_: None)

    @staticmethod
    def likeness(db, owner, asked, allowed, check, only=None):
        if only is not None and not only:
            return
        chosen = '' if only is None else f' WHERE p.id IN ({",".join("?" * len(only))})'
        rows = db.execute(f'SELECT p.id, p.file_id, v.vector FROM passages p {MINE} JOIN vectors v ON v.file_id = p.file_id AND v.mark = p.mark{chosen}', (owner, *(only or ())))
        while part := rows.fetchmany(VECTORS_AT_ONCE):
            check()
            part = [row for row in part if row[1] in allowed]
            if part:
                vectors = numpy.frombuffer(b''.join(row[2] for row in part), numpy.float16).reshape(len(part), -1).astype(numpy.float32)
                yield from zip((row[0] for row in part), (vectors @ asked).tolist())

    @staticmethod
    def read(db, owner, order, limit):
        found, marks = [], set()
        for number in order:
            if len(found) >= limit:
                break
            row = db.execute(f'SELECT p.mark, p.body, i.about FROM passages p {MINE} WHERE p.id = ?', (owner, number)).fetchone()
            if row and row[0] not in marks:
                marks.add(row[0])
                about = json.loads(row[2])
                found.append({**json.loads(row[1]), 'id': number, 'library': about.get('library'), 'deck': about.get('deck'), 'parent': about['parent']})
        return found


library_search = LibrarySearch()
