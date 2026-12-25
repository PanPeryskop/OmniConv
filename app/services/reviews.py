import json
import os
import re
import shutil
import time
from contextlib import closing
from dataclasses import dataclass, field

import pymupdf

from ..utils.doc_cache import previews
from ..utils.exceptions import CodedError
from ..utils.protect import seal, unseal
from .anki_view import open_document, quote_areas, render_page
from .database import database
from .library import new_id
from .saved_files import SavedStore, keep_copy

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    job_id TEXT NOT NULL,
    slot TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    language TEXT NOT NULL,
    data TEXT NOT NULL,
    notes TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_owner ON reviews (owner, updated_at DESC);
CREATE TABLE IF NOT EXISTS review_files (
    review_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (review_id, file_id)
);
CREATE TABLE IF NOT EXISTS review_items (
    review_id TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL,
    body TEXT NOT NULL,
    unsure INTEGER NOT NULL,
    state TEXT NOT NULL,
    answer TEXT,
    PRIMARY KEY (review_id, id)
);
"""
STATES = ('open', 'accepted', 'rejected', 'edited')
VISUAL = ('.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.gif')
FILE_ID = re.compile(r'[\w-]{1,80}')
MAX_CHOICES = 9
MAX_OPTIONS = 500
MAX_ANSWER = 20000
SHORTEST_QUOTE = 3
MOST_PLACES = 3

ADAPTERS = {}
PRIVATE = set()


def register(kind, apply, label=None, private=False):
    ADAPTERS[kind] = (apply, label or kind)
    if private:
        PRIVATE.add(kind)


def closed(kind, text):
    return seal(text) if text and kind in PRIVATE else text


def opened(kind, text):
    if not text or kind not in PRIVATE:
        return text
    try:
        return unseal(text)
    except (OSError, ValueError):
        raise CodedError('err_review_locked', 'This list can be opened only on the computer and account that made it') from None


@dataclass
class Review:
    id: str
    kind: str
    title: str
    language: str
    data: dict
    notes: list
    items: list
    files: dict = field(default_factory=dict)
    owner: str = ''

    def __post_init__(self):
        self.by_id = {item['id']: item for item in self.items}

    def bases(self, item):
        found, waiting = {}, list(item['depends_on'])
        while waiting:
            name = waiting.pop()
            if name in self.by_id and name not in found:
                found[name] = self.by_id[name]
                waiting += self.by_id[name]['depends_on']
        return found.values()

    def blocked(self, item):
        return any(base['state'] == 'rejected' for base in self.bases(item))

    def final(self, item):
        if item['state'] == 'rejected' or self.blocked(item):
            return item['before'] or ''
        return item['answer'] if item['state'] == 'edited' else item['value']

    def values(self):
        return {item['id']: self.final(item) for item in self.items}

    def unchecked(self):
        return [item for item in self.items if item['unsure'] and item['state'] == 'open' and not self.blocked(item)]

    def certain(self):
        def settled(item):
            return item['state'] != 'rejected' and (item['state'] != 'open' or not item['unsure'])
        return [item for item in self.items if item['state'] == 'open' and not item['unsure'] and all(settled(base) for base in self.bases(item))]


def checked_place(place, files):
    if not place:
        return None
    if place.get('file') is not None and place['file'] not in files:
        raise ValueError(f'Unknown file of a place: {place["file"]}')
    box, size, context = place.get('box'), place.get('size'), place.get('context')
    return {
        'file': place.get('file'), 'page': int(place.get('page') or 1),
        'box': [float(value) for value in box] if box else None, 'size': [float(value) for value in size] if size else None,
        'context': [str(text) for text in context][:2] if context else None,
    }


def checked_items(items, files):
    checked, ids = [], {str(item['id']) for item in items}
    if len(ids) != len(items):
        raise ValueError('Items need different ids')
    for item in items:
        if item.get('crop') and item['crop'] not in files:
            raise ValueError(f'Unknown file of a crop: {item["crop"]}')
        choices = [choice if isinstance(choice, dict) else {'text': choice} for choice in item.get('choices') or []][:MAX_CHOICES]
        checked.append({
            'id': str(item['id']), 'kind': str(item.get('kind') or 'text'), 'label': str(item.get('label') or ''), 'group': str(item.get('group') or ''),
            'before': None if item.get('before') is None else str(item['before']), 'value': str(item.get('value') or ''), 'unit': str(item.get('unit') or ''),
            'place': checked_place(item.get('place'), files), 'target': checked_place(item.get('target'), files), 'crop': item.get('crop') or None, 'quote': str(item.get('quote') or ''),
            'unsure': bool(item.get('unsure')), 'reason': str(item.get('reason') or ''),
            'choices': [{'text': str(choice['text']), 'source': str(choice.get('source') or '')} for choice in choices],
            'options': [str(option) for option in item.get('options') or []][:MAX_OPTIONS],
            'depends_on': [str(name) for name in item.get('depends_on') or [] if str(name) in ids and str(name) != str(item['id'])],
        })
    return checked


def share(rect, area):
    width, height = area.width or 1, area.height or 1
    values = ((rect.x0 - area.x0) / width, (rect.y0 - area.y0) / height, (rect.x1 - area.x0) / width, (rect.y1 - area.y0) / height)
    return [round(min(1, max(0, value)), 5) for value in values]


class ReviewStore(SavedStore):
    schema = SCHEMA
    folder_name = 'reviews'
    parent_table = 'reviews'
    files_table = 'review_files'
    key = 'review_id'

    def init_app(self, app):
        super().init_app(app)
        if not database.replaced:
            known = {row['id'] for row in self.read('SELECT id FROM reviews')}
            for name in os.listdir(self.folder):
                if name not in known:
                    shutil.rmtree(os.path.join(self.folder, name), ignore_errors=True)

    def create(self, owner, kind, title, items, files=None, data=None, notes=(), language='en', job_id='', slot=''):
        if kind not in ADAPTERS:
            raise ValueError(f'No adapter for {kind}')
        files = files or {}
        if not all(FILE_ID.fullmatch(name) for name in files):
            raise ValueError('Wrong id of a file')
        items = checked_items(items, files)
        review_id, now = new_id(), time.time()
        folder = os.path.join(self.folder, review_id)
        os.makedirs(folder)
        try:
            kept = []
            for number, (file_id, (path, name)) in enumerate(files.items()):
                target = os.path.join(folder, f'{number}{os.path.splitext(path)[1].lower()}')
                keep_copy(path, target)
                kept.append((review_id, file_id, name, target))
            with self.lock, closing(self.connect()) as db, db:
                db.execute(
                    'INSERT INTO reviews (id, owner, job_id, slot, kind, title, language, data, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (review_id, owner, job_id, slot, kind, title, language, closed(kind, json.dumps(data or {}, ensure_ascii=False)), json.dumps(list(notes)), now, now))
                db.executemany('INSERT INTO review_files (review_id, file_id, name, path) VALUES (?, ?, ?, ?)', kept)
                db.executemany(
                    'INSERT INTO review_items (review_id, id, position, body, unsure, state) VALUES (?, ?, ?, ?, ?, ?)',
                    ((review_id, item['id'], position, closed(kind, json.dumps(item, ensure_ascii=False)), item['unsure'], 'open') for position, item in enumerate(items)))
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        for row in self.read('SELECT id FROM reviews WHERE job_id = ? AND slot = ? AND id != ? AND job_id != ?', job_id, slot, review_id, ''):
            self.delete(row['id'], owner)
        return review_id

    def load(self, review_id, owner):
        row = self.owned(review_id, owner)
        if not row:
            raise CodedError('err_review_gone', 'This list no longer exists')
        items = [
            {**json.loads(opened(row['kind'], found['body'])), 'state': found['state'], 'answer': opened(row['kind'], found['answer'])}
            for found in self.read('SELECT body, state, answer FROM review_items WHERE review_id = ? ORDER BY position', review_id)
        ]
        files = {found['file_id']: {'path': found['path'], 'name': found['name']} for found in self.read('SELECT file_id, path, name FROM review_files WHERE review_id = ?', review_id)}
        return Review(row['id'], row['kind'], row['title'], row['language'], json.loads(opened(row['kind'], row['data'])), json.loads(row['notes']), items, files, row['owner'])

    def keep_data(self, review_id, owner, data, names=None):
        with self.lock:
            row = self.owned(review_id, owner)
            if not row:
                raise CodedError('err_review_gone', 'This list no longer exists')
            with closing(self.connect()) as db, db:
                db.execute('UPDATE reviews SET data = ?, updated_at = ? WHERE id = ?', (closed(row['kind'], json.dumps(data, ensure_ascii=False)), time.time(), review_id))
                if names:
                    files = db.execute('SELECT rowid, file_id FROM review_files WHERE review_id = ?', (review_id,)).fetchall()
                    db.executemany('UPDATE review_files SET file_id = ? WHERE rowid = ?', [(f'~{names[found["file_id"]]}', found['rowid']) for found in files])
                    db.execute('UPDATE review_files SET file_id = substr(file_id, 2) WHERE review_id = ?', (review_id,))

    def change(self, review_id, owner, changes):
        with self.lock:
            review = self.load(review_id, owner)
            for change in changes:
                item = review.by_id.get(change.get('id')) if isinstance(change, dict) and isinstance(change.get('id'), str) else None
                state, answer = (change.get('state'), change.get('answer')) if item else (None, None)
                if state not in STATES or state == 'edited' and not isinstance(answer, str):
                    raise CodedError('err_review_change', 'This change cannot be saved')
                item.update(state=state, answer=answer[:MAX_ANSWER] if state == 'edited' else None)
            changed = {change['id']: review.by_id[change['id']] for change in changes}
            if any(item['state'] in ('accepted', 'edited') and review.blocked(item) for item in changed.values()):
                raise CodedError('err_review_depends', 'This place depends on a rejected one')
            self.save(review, changed.values())
            return review, list(changed)

    def accept_certain(self, review_id, owner):
        with self.lock:
            review = self.load(review_id, owner)
            certain = review.certain()
            for item in certain:
                item['state'] = 'accepted'
            self.save(review, certain)
            return review, [item['id'] for item in certain]

    def save(self, review, items):
        with closing(self.connect()) as db, db:
            db.executemany('UPDATE review_items SET state = ?, answer = ? WHERE review_id = ? AND id = ?', [(item['state'], closed(review.kind, item['answer']), review.id, item['id']) for item in items])
            db.execute('UPDATE reviews SET updated_at = ? WHERE id = ?', (time.time(), review.id))

    def set_data(self, review_id, owner, data):
        with self.lock:
            kind = self.kind_of(review_id, owner)
            if not kind:
                raise CodedError('err_review_gone', 'This list no longer exists')
            self.write('UPDATE reviews SET data = ?, updated_at = ? WHERE id = ?', closed(kind, json.dumps(data, ensure_ascii=False)), time.time(), review_id)

    def size(self, review_id):
        return sum(os.path.getsize(path) for path in self.stored(review_id).values())

    def delete_rows(self, parent_id):
        self.write('DELETE FROM review_items WHERE review_id = ?', parent_id)
        super().delete_rows(parent_id)

    def by_job(self, owner, job_id=None):
        rows = self.read(
            "SELECT r.id, r.job_id, r.title, (SELECT COUNT(*) FROM review_items i WHERE i.review_id = r.id AND i.unsure = 1 AND i.state = 'open') AS unsure "
            'FROM reviews r WHERE r.owner = ? AND (? IS NULL OR r.job_id = ?) ORDER BY r.created_at, r.rowid', owner, job_id, job_id)
        found = {}
        for row in rows:
            found.setdefault(row.pop('job_id'), []).append(row)
        return found

    def clean(self):
        for row in self.read("SELECT r.id, r.owner FROM reviews r LEFT JOIN jobs j ON j.id = r.job_id WHERE j.id IS NULL OR j.status IN ('failed', 'cancelled')"):
            self.delete(row['id'], row['owner'])

    def file(self, review_id, owner, file_id):
        rows = self.read('SELECT f.* FROM review_files f JOIN reviews r ON r.id = f.review_id WHERE r.id = ? AND r.owner = ? AND f.file_id = ?', review_id, owner, file_id)
        inside = os.path.realpath(os.path.join(self.folder, review_id))
        path = os.path.realpath(rows[0]['path']) if rows else ''
        if not rows or os.path.dirname(path) != inside or not os.path.isfile(path):
            raise CodedError('err_file_missing', 'File not found')
        return path, rows[0]['name']

    def page(self, review_id, owner, file_id, page, width, crop=None):
        path, _name = self.file(review_id, owner, file_id)
        if not path.endswith(VISUAL):
            raise CodedError('err_file_missing', 'This file has no pages')
        return render_page(path, page - 1, width, crop=crop)

    def kind_of(self, review_id, owner):
        return (self.owned(review_id, owner) or {}).get('kind')

    def spot(self, review_id, owner, item_id, side='place'):
        rows = self.read('SELECT i.body, r.kind FROM review_items i JOIN reviews r ON r.id = i.review_id WHERE r.id = ? AND r.owner = ? AND i.id = ?', review_id, owner, item_id)
        if not rows:
            raise CodedError('err_review_gone', 'This place no longer exists')
        item = json.loads(opened(rows[0]['kind'], rows[0]['body']))
        place = item.get(side)
        if not place:
            return {'visual': False}
        path, name = self.file(review_id, owner, place['file']) if place['file'] else ('', '')
        about = {'visual': False, 'file': place['file'], 'name': name, 'page': place['page'], 'context': place['context']}
        if not path.endswith(VISUAL):
            return about
        with previews.lock:
            document = previews.get(path, open_document)
            if not 1 <= place['page'] <= document.page_count:
                return about
            page = document[place['page'] - 1]
            if place['box']:
                area = pymupdf.Rect(0, 0, *place['size']) if place['size'] else page.rect
                boxes = [share(pymupdf.Rect(place['box']), area)]
            else:
                boxes = [share(found * page.rotation_matrix, page.rect) for found in found_areas(page, item['quote'] if side == 'place' else '')]
            return {**about, 'visual': True, 'pages': document.page_count, 'width': page.rect.width, 'height': page.rect.height, 'boxes': boxes}


def found_areas(page, quote):
    quote = ' '.join(quote.split())
    if len(quote) < SHORTEST_QUOTE:
        return []
    found = quote_areas(page, quote) or page.search_for(quote)[:MOST_PLACES]
    return [area for area in found if not area.is_empty]


reviews = ReviewStore()
