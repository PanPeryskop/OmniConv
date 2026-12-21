import contextlib
import hashlib
import logging
import os
import sqlite3
import threading
from collections import OrderedDict
from contextlib import closing

import numpy

from .doc_search import SearchIndex
from .search_models import MODELS, search_models

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS vectors (
    file_id TEXT NOT NULL,
    mark TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (file_id, mark)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS details (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
VERSION = MODELS['embed']['revision']
MEANING_SHARE = 0.7
CANDIDATES = 40
CANDIDATES_ON_PROCESSOR = 15
BATCH = 64
KEPT_INDEXES = 4


def mark_of(text):
    return hashlib.sha1(text.encode()).hexdigest()


def spread(values):
    values = numpy.asarray(values, dtype=numpy.float32)
    low, high = values.min(), values.max()
    return (values - low) / (high - low) if high > low else numpy.zeros_like(values)


def titled(passage):
    return f'{passage["chapter"]}\n{passage["text"]}' if passage['chapter'] else passage['text']


class DocumentIndex:
    def __init__(self):
        self.path = None
        self.lock = threading.RLock()
        self.word_indexes = OrderedDict()

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), 'search.db')
        self.word_indexes.clear()
        if not self.healthy():
            logger.warning('The search index was damaged and starts again empty')
            for suffix in ('', '-wal', '-shm'):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(self.path + suffix)
        with self.lock, closing(self.connect()) as db, db:
            db.execute('PRAGMA journal_mode = WAL')
            db.executescript(SCHEMA)
            if db.execute("SELECT value FROM details WHERE name = 'version'").fetchone() != (VERSION,):
                db.execute('DELETE FROM vectors')
                db.execute("INSERT OR REPLACE INTO details VALUES ('version', ?)", (VERSION,))

    def healthy(self):
        try:
            with closing(self.connect()) as db:
                return db.execute('PRAGMA quick_check(1)').fetchone() == ('ok',)
        except sqlite3.OperationalError:
            return True
        except sqlite3.DatabaseError:
            return False

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def words(self, passages):
        key = mark_of('\0'.join(titled(passage) for passage in passages))
        with self.lock:
            index = self.word_indexes.get(key) or SearchIndex(passages)
            self.word_indexes[key] = index
            self.word_indexes.move_to_end(key)
            while len(self.word_indexes) > KEPT_INDEXES:
                self.word_indexes.popitem(last=False)
        return index

    def vectors(self, passages, check, on_progress):
        marks = [(passage['file_id'] or '', mark_of(passage['text'])) for passage in passages]
        with closing(self.connect()) as db:
            known = {
                (file_id, mark): vector for file_id in {file_id for file_id, _mark in marks}
                for mark, vector in db.execute('SELECT mark, vector FROM vectors WHERE file_id = ?', (file_id,))
            }
        missing = list({key: passage['text'] for key, passage in zip(marks, passages) if key not in known}.items())
        for start in range(0, len(missing), BATCH):
            check()
            on_progress(start, len(missing))
            part = missing[start:start + BATCH]
            found = {key: vector.tobytes() for (key, _text), vector in zip(part, search_models.vectors([text for _key, text in part]))}
            known.update(found)
            self.keep({key: vector for key, vector in found.items() if key[0]})
        return numpy.frombuffer(b''.join(known[key] for key in marks), numpy.float16).reshape(len(marks), -1).astype(numpy.float32)

    def keep(self, found):
        with self.lock, closing(self.connect()) as db, db:
            db.executemany('INSERT OR REPLACE INTO vectors VALUES (?, ?, ?)', [(*key, vector) for key, vector in found.items()])

    def forget(self, file_id):
        with self.lock, closing(self.connect()) as db, db:
            db.execute('DELETE FROM vectors WHERE file_id = ?', (file_id,))

    def forget_missing(self, kept):
        with self.lock, closing(self.connect()) as db, db:
            for (file_id,) in db.execute('SELECT DISTINCT file_id FROM vectors').fetchall():
                if file_id not in kept:
                    db.execute('DELETE FROM vectors WHERE file_id = ?', (file_id,))

    def rank(self, passages, questions, terms, check=lambda: None, on_progress=lambda *_: None):
        index = self.words(passages)
        counted = index.scores([*questions, *terms])
        vectors = self.vectors(passages, check, on_progress)
        meaning = vectors @ search_models.question_vectors(questions).astype(numpy.float32).sum(axis=0)
        merged = MEANING_SHARE * spread(meaning) + (1 - MEANING_SHARE) * spread([counted.get(number, 0) for number in range(len(passages))])
        order = [int(number) for number in numpy.argsort(-merged, kind='stable')]
        check()
        limit = CANDIDATES_ON_PROCESSOR if search_models.device == 'cpu' else CANDIDATES
        scores = search_models.scores(questions[0], [titled(passages[number]) for number in order[:limit]])
        best = sorted(range(len(scores)), key=lambda place: -scores[place])
        return [order[place] for place in best] + order[limit:]


document_index = DocumentIndex()
