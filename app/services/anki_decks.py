import json
import re
import secrets
import time

from .saved_files import SavedStore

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
CREATE TABLE IF NOT EXISTS anki_deck_clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id TEXT NOT NULL,
    card TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS anki_deck_clips_deck ON anki_deck_clips (deck_id);
"""
CLIPS = 'clips-'
DECK_ID = re.compile(r'[A-Za-z0-9_-]{8,64}')
MAX_STATE = 20_000_000
MAX_TITLE = 200


def used_files(state):
    used = {source.get('file_id') for source in state.get('sources') or [] if isinstance(source, dict)}
    for card in state.get('cards') or []:
        for place in (card.get('source'), card.get('image')) if isinstance(card, dict) else ():
            if isinstance(place, dict):
                used.add(place.get('file_id'))
    return {file_id for file_id in used if isinstance(file_id, str)}


class DeckStore(SavedStore):
    schema = SCHEMA
    folder_name = 'anki'
    parent_table = 'anki_decks'
    files_table = 'anki_deck_files'
    key = 'deck_id'

    def list(self, owner):
        return self.read(
            'SELECT id, title, cards + (SELECT COUNT(*) FROM anki_deck_clips c WHERE c.deck_id = d.id) AS cards, created_at, updated_at '
            'FROM anki_decks d WHERE owner = ? ORDER BY updated_at DESC', owner)

    def open(self, deck_id, owner):
        with self.lock:
            deck = self.owned(deck_id, owner)
            if not deck:
                return None
            state, waiting = json.loads(deck['state']), self.waiting(deck_id)
            if waiting:
                state['cards'] = [*state['cards'], *(json.loads(row['card']) for row in waiting)]
                self.write('UPDATE anki_decks SET cards = ?, state = ? WHERE id = ?', len(state['cards']), json.dumps(state, ensure_ascii=False), deck_id)
                self.write('DELETE FROM anki_deck_clips WHERE deck_id = ? AND id <= ?', deck_id, waiting[-1]['id'])
            return state

    def waiting(self, deck_id):
        return self.read('SELECT id, card FROM anki_deck_clips WHERE deck_id = ? ORDER BY id', deck_id)

    def cards(self, deck_id, owner):
        with self.lock:
            deck = self.owned(deck_id, owner)
            return [*(json.loads(deck['state']).get('cards') or []), *(json.loads(row['card']) for row in self.waiting(deck_id))] if deck else []

    def clips_deck(self, owner):
        found = self.read('SELECT id FROM anki_decks WHERE owner = ? AND id LIKE ? ORDER BY updated_at DESC LIMIT 1', owner, f'{CLIPS}%')
        return found[0] if found else None

    def clipped(self, owner, url, quote):
        deck = self.clips_deck(owner)
        if not deck:
            return []
        return [card for card in self.cards(deck['id'], owner) if card.get('clip') == quote and (card.get('source') or {}).get('url', '') == url]

    def add_clips(self, owner, title, cards):
        with self.lock:
            deck = self.clips_deck(owner)
            deck_id = deck['id'] if deck else CLIPS + secrets.token_hex(12)
            if not deck:
                self.save(deck_id, owner, title, {'cards': [], 'sources': [], 'view': 'review', 'deck': title}, lambda _file_id: None)
            for card in cards:
                self.write('INSERT INTO anki_deck_clips (deck_id, card) VALUES (?, ?)', deck_id, json.dumps(card, ensure_ascii=False))
            self.write('UPDATE anki_decks SET updated_at = ? WHERE id = ?', time.time(), deck_id)
        return deck_id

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

    def attach(self, deck_id, owner, job_id, result):
        if self.write('UPDATE anki_decks SET cards = cards + ? WHERE id = ? AND owner = ?', len(result['cards']), deck_id, owner):
            self.write('INSERT OR REPLACE INTO anki_deck_results (deck_id, job_id, result) VALUES (?, ?, ?)', deck_id, job_id, json.dumps(result, ensure_ascii=False))

    def result(self, job_id, owner):
        rows = self.read(
            'SELECT r.result FROM anki_deck_results r JOIN anki_decks d ON d.id = r.deck_id WHERE r.job_id = ? AND d.owner = ?', job_id, owner)
        return json.loads(rows[0]['result']) if rows else None

    def delete_rows(self, deck_id):
        self.write('DELETE FROM anki_deck_results WHERE deck_id = ?', deck_id)
        self.write('DELETE FROM anki_deck_clips WHERE deck_id = ?', deck_id)
        super().delete_rows(deck_id)


decks = DeckStore()
