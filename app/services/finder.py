import contextlib
import gzip
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing

from .anki_card import card_front
from .anki_text import TAG_RE, plain_cloze
from .anki_decks import decks
from .doc_search import WORD_RE, stem, words
from .job_registry import registry
from .library import ALL, all_of, library

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS found_items (key TEXT PRIMARY KEY, owner TEXT NOT NULL, stamp TEXT NOT NULL, about TEXT NOT NULL) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS found_items_owner ON found_items (owner);
CREATE VIRTUAL TABLE IF NOT EXISTS found_text USING fts5 (words, key UNINDEXED, place UNINDEXED, body UNINDEXED);
"""
SYNC_SECONDS = 3
MAX_ROWS = 600
MAX_PLACES = 4
MAX_ITEMS = 8
MAX_WORDS = 12
MAX_JOBS = 5
SNIPPET = 150
QUOTE_WORDS = 7
TITLE_BONUS = 6
EXACT_BONUS = 3


def index_words(text):
    return [word for part in words(text) for word in part.split('_') if word]


def beginning(word):
    return stem(word) if len(word) > 4 else word


def expression(wanted, together):
    parts = [f'"{beginning(word)}"{"*" if len(word) > 1 else ""}' for word in wanted]
    return (' AND ' if together else ' OR ').join(parts)


def folded(word):
    return ''.join(index_words(word))


def snippet(text, wanted):
    starts = [beginning(word) for word in wanted]
    hits = [match for match in WORD_RE.finditer(text) if folded(match[0]).startswith(tuple(starts))]
    exact = len({folded(match[0]) for match in hits} & set(wanted))
    if not hits:
        return {'text': ' '.join(text[:SNIPPET].split()), 'marks': [], 'quote': '', 'exact': 0}
    begin = text.rfind(' ', 0, max(0, hits[0].start() - SNIPPET // 3)) + 1
    end = text.find(' ', begin + SNIPPET)
    end = len(text) if end < 0 else end
    shown, places = [], {}
    for number in range(begin, end):
        char = ' ' if text[number].isspace() else text[number]
        if char != ' ' or (shown and shown[-1] != ' '):
            shown.append(char)
        places[number] = len(shown) - 1
    marks = [[places[hit.start()], places[hit.end() - 1] + 1] for hit in hits if hit.start() >= begin and hit.end() <= end]
    spans = [match.span() for match in WORD_RE.finditer(text)]
    middle = spans.index(hits[0].span())
    quote = text[spans[max(0, middle - 1)][0]:spans[min(len(spans) - 1, middle + QUOTE_WORDS)][1]]
    return {'text': ''.join(shown).strip(), 'marks': marks, 'quote': quote, 'exact': exact}


def file_rows(path):
    with gzip.open(f'{path}.json.gz', 'rt', encoding='utf-8') as handle:
        material = json.load(handle)
    for segment in material['segments']:
        yield {'unit': segment.get('unit') or segment.get('page') or 1, 'page': segment.get('page'), 'time': segment.get('time')}, TAG_RE.sub('', segment['text'])


def note_rows(body):
    yield {}, f'{body["summary"]}\n' + '\n'.join(item['text'] for item in [*body['stressed'], *body.get('marks', [])])
    for kind in ('decisions', 'tasks', 'questions'):
        if body.get(kind):
            yield {}, '\n'.join(' '.join(part for part in (item.get('who'), item['text'], item.get('due')) if part) for item in body[kind])
    for section in body['sections']:
        yield {'section': section['title']}, f'{section["title"]}\n{section["text"]}'
    if body['terms']:
        yield {}, '\n'.join(f'{item["term"]}: {item["meaning"]}' for item in body['terms'])


def talk_rows(turns):
    for turn in turns:
        yield {}, f'{turn.get("question") or ""}\n{turn.get("answer") or ""}'


def card_rows(cards):
    for card in cards:
        front = plain_cloze(card.get('text') or '') or card_front(card)
        yield {'card': card.get('id')}, '\n'.join(TAG_RE.sub('', part) for part in (front, card.get('back') or '', card.get('extra') or '') if isinstance(part, str) and part)


class Finder:
    def __init__(self):
        self.path = None
        self.lock = threading.RLock()
        self.synced = {}

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), 'search.db')
        self.synced.clear()
        with self.lock, closing(self.connect()) as db, db:
            db.executescript(SCHEMA)
            try:
                db.execute("INSERT INTO found_text (found_text, rank) VALUES ('secure-delete', 1)")
            except sqlite3.OperationalError:
                logger.warning('The search index could not be prepared', exc_info=True)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def present(owner):
        found = {}

        def add(key, stamp, rows, **about):
            found.setdefault(key, (f'{stamp}|{about["title"]}', about, rows))

        for item in library.list(owner):
            parent = {'parent': item['title'], 'library': item['id']}
            for file in library.read('SELECT file_id, name, path FROM library_files WHERE library_id = ? ORDER BY position', item['id']):
                with contextlib.suppress(OSError):
                    stamp = os.stat(f'{file["path"]}.json.gz').st_mtime_ns
                    add(f'file:{file["file_id"]}', stamp, lambda path=file['path']: file_rows(path), kind='file', id=file['file_id'], title=file['name'], **parent)
            for note in library.notes(item['id']):
                add(f'note:{note["id"]}', note['updated_at'], lambda note_id=note['id']: note_rows(library.note(note_id, owner)['body']), kind='note', id=note['id'], title=note['title'], **parent)
            for talk in library.talks(item['id']):
                add(f'talk:{talk["id"]}', talk['updated_at'], lambda talk_id=talk['id']: talk_rows(library.talk(talk_id, owner)['turns']), kind='talk', id=talk['id'], title=talk['title'], **parent)
        for talk in library.talks(all_of(owner)):
            add(f'talk:{talk["id"]}', talk['updated_at'], lambda talk_id=talk['id']: talk_rows(library.talk(talk_id, owner)['turns']), kind='talk', id=talk['id'], title=talk['title'], parent='', library=ALL)
        for deck in decks.list(owner):
            add(f'deck:{deck["id"]}', deck['updated_at'], lambda deck_id=deck['id']: card_rows(decks.cards(deck_id, owner)), kind='deck', id=deck['id'], title=deck['title'], parent='', deck=deck['id'])
            for file in decks.read('SELECT file_id, name, path FROM anki_deck_files WHERE deck_id = ?', deck['id']):
                with contextlib.suppress(OSError):
                    stamp = os.stat(f'{file["path"]}.json.gz').st_mtime_ns
                    add(f'file:{file["file_id"]}', stamp, lambda path=file['path']: file_rows(path), kind='file', id=file['file_id'], title=file['name'], parent=deck['title'], deck=deck['id'])
        return found

    def sync(self, owner, now=False):
        with self.lock:
            if not now and time.monotonic() - self.synced.get(owner, -SYNC_SECONDS) < SYNC_SECONDS:
                return
            present = self.present(owner)
            with closing(self.connect()) as db, db:
                known = {row['key']: (row['stamp'], row['about'], row['owner']) for row in db.execute('SELECT key, stamp, about, owner FROM found_items')}
                for key in {key for key, item in known.items() if item[2] == owner} - set(present):
                    self.drop(db, key)
                for key, (stamp, about, rows) in present.items():
                    about = json.dumps(about, ensure_ascii=False)
                    if known.get(key) == (stamp, about, owner):
                        continue
                    if known.get(key, ('',))[0] != stamp:
                        if key in known:
                            self.drop(db, key)
                        self.fill(db, key, json.loads(about)['title'], rows)
                    db.execute('INSERT OR REPLACE INTO found_items (key, owner, stamp, about) VALUES (?, ?, ?, ?)', (key, owner, stamp, about))
            self.synced[owner] = time.monotonic()

    @staticmethod
    def drop(db, key):
        db.execute('DELETE FROM found_text WHERE rowid IN (SELECT rowid FROM found_text WHERE key = ?)', (key,))
        db.execute('DELETE FROM found_items WHERE key = ?', (key,))

    @staticmethod
    def fill(db, key, title, rows):
        try:
            pieces = [({'title': True}, title), *rows()]
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning('A saved item could not be read for the search', exc_info=True)
            pieces = [({'title': True}, title)]
        db.executemany('INSERT INTO found_text (words, key, place, body) VALUES (?, ?, ?, ?)', [
            (' '.join(index_words(text)), key, json.dumps(place), text) for place, text in pieces if text.strip()
        ])

    def clean(self):
        with self.lock, closing(self.connect()) as db:
            owners = [row['owner'] for row in db.execute('SELECT DISTINCT owner FROM found_items')]
        for owner in owners:
            self.sync(owner, now=True)

    def find(self, owner, question):
        wanted = list(dict.fromkeys(index_words(question)))[:MAX_WORDS]
        self.sync(owner, now=not wanted)
        if not wanted:
            return {'items': [], 'jobs': []}
        items = self.items(owner, wanted, True) or (self.items(owner, wanted, False) if len(wanted) > 1 else [])
        return {'items': items, 'jobs': self.jobs(owner, wanted)}

    def items(self, owner, wanted, together):
        with closing(self.connect()) as db:
            rows = db.execute(
                'SELECT f.key, f.place, f.body, i.about, bm25(found_text) AS score FROM found_text f JOIN found_items i ON i.key = f.key '
                'WHERE found_text MATCH ? AND i.owner = ? ORDER BY score LIMIT ?', (expression(wanted, together), owner, MAX_ROWS)).fetchall()
        found = {}
        for row in rows:
            place = json.loads(row['place'])
            item = found.setdefault(row['key'], {**json.loads(row['about']), 'count': 0, 'places': [], 'score': 0})
            shown = snippet(row['body'], wanted)
            score = -row['score'] + EXACT_BONUS * shown.pop('exact') / len(wanted)
            if place.pop('title', None):
                item['score'] = max(item['score'], score + TITLE_BONUS)
                continue
            item['count'] += 1
            item['score'] = max(item['score'], score)
            item['places'].append({**place, **shown, 'score': score})
        chosen = []
        for kind in ('file', 'note', 'deck', 'talk'):
            chosen += sorted((item for item in found.values() if item['kind'] == kind), key=lambda item: -item['score'])[:MAX_ITEMS]
        for item in chosen:
            best = sorted(item['places'], key=lambda place: -place['score'])[:MAX_PLACES]
            item['places'] = [{key: value for key, value in place.items() if key != 'score' and value is not None} for place in best]
        return chosen

    @staticmethod
    def jobs(owner, wanted):
        starts = [beginning(word) for word in wanted]
        named = []
        for job in registry.list(owner):
            name = job.get('output_name') or ''
            mine = index_words(name)
            if job['file_available'] and all(any(word.startswith(start) for word in mine) for start in starts):
                named.append({'id': job['id'], 'name': name})
        return named[:MAX_JOBS]


finder = Finder()
