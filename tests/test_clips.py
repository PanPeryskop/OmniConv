import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

from app.services import anki_export
from app.services.anki_decks import decks
from app.services.finder import finder
from tests import other_browser
from tests.test_anki import FACTS, FakeModel, basic
from tests.test_library import LibraryCase

PAGE = 'https://example.com/lekcja?id=1&x=2'
REPLY = [basic('What is alpha?', 'The first element', FACTS[0])]


class ClipTest(LibraryCase):
    def setUp(self):
        super().setUp()
        self.client = other_browser(self.app)

    def clip(self, replies=(REPLY,), text=FACTS[0], url=PAGE, title='Lekcja', **data):
        with FakeModel(list(replies)) as model:
            started = self.call('post', '/api/anki/clips', text=text, page_url=url, title=title, deck='Z przeglądarki', **data)
            finished = self.wait(f'/api/anki/jobs/{started["job_id"]}') if 'job_id' in started else started
        self.asked = len(model.requests)
        return finished

    def deck(self):
        found = self.call('get', '/api/anki/decks')['decks']
        return found, self.call('get', f'/api/anki/decks/{found[0]["id"]}')['state']

    def test_selected_text_becomes_a_card_with_the_link(self):
        made = self.clip()
        self.assertEqual(made['status'], 'completed')
        found, state = self.deck()
        self.assertEqual([(deck['title'], deck['cards']) for deck in found], [('Z przeglądarki', 1)])
        card = state['cards'][0]
        self.assertEqual((card['front'], card['source']['file'], card['source']['url']), ('What is alpha?', 'Lekcja', PAGE))
        self.assertEqual(state['deck'], 'Z przeglądarki')

    def test_next_cards_join_the_same_deck(self):
        self.clip()
        self.clip([[basic('What is beta?', 'The second', FACTS[1])]], FACTS[1])
        found, state = self.deck()
        self.assertEqual((len(found), found[0]['cards'], len(state['cards'])), (1, 2, 2))
        self.assertEqual(len(self.deck()[1]['cards']), 2)

    def test_the_same_text_is_not_made_twice(self):
        self.clip()
        again = self.clip([])
        self.assertEqual((again['known'], again['cards'][0]['front'], self.asked), (True, 'What is alpha?', 0))
        self.deck()
        self.assertTrue(self.clip([])['known'])
        self.assertEqual(self.deck()[0][0]['cards'], 1)

    def test_a_card_added_while_the_deck_is_open_survives_saving(self):
        self.clip()
        found, state = self.deck()
        self.clip([[basic('What is beta?', 'The second', FACTS[1])]], FACTS[1])
        self.call('put', f'/api/anki/decks/{found[0]["id"]}', title='Moja talia', state={**state, 'cards': [{**state['cards'][0], 'front': 'Edited?'}]})
        found, state = self.deck()
        self.assertEqual(([card['front'] for card in state['cards']], found[0]['title']), (['Edited?', 'What is beta?'], 'Moja talia'))

    def test_a_fresh_card_is_found_before_and_after_the_deck_is_opened(self):
        self.clip()
        for _ in range(2):
            finder.synced.clear()
            items = self.client.get('/api/find', query_string={'q': 'first element'}).get_json()['data']['items']
            self.assertEqual([item['kind'] for item in items], ['deck'])
            self.deck()

    def test_deleted_deck_takes_its_waiting_cards(self):
        self.clip()
        self.call('delete', f'/api/anki/decks/{self.call("get", "/api/anki/decks")["decks"][0]["id"]}')
        self.assertEqual(decks.read('SELECT COUNT(*) AS found FROM anki_deck_clips c WHERE deck_id NOT IN (SELECT id FROM anki_decks)')[0]['found'], 0)
        self.assertNotIn('known', self.clip())

    def test_decks_belong_to_one_browser(self):
        self.clip()
        self.client = other_browser(self.app)
        self.assertEqual(self.call('get', '/api/anki/decks')['decks'], [])
        self.assertNotIn('known', self.clip())

    def test_too_short_text_and_no_card_are_explained(self):
        response = self.client.post('/api/anki/clips', json={'text': 'dwa słowa', 'page_url': PAGE})
        self.assertEqual((response.status_code, response.get_json()['error']['code']), (400, 'err_anki_clip_short'))
        failed = self.clip([[]] * 4)
        self.assertEqual((failed['status'], failed['error']['code']), ('failed', 'err_anki_no_cards'))
        self.assertEqual(self.call('get', '/api/anki/decks')['decks'], [])

    def test_only_web_addresses_are_kept(self):
        for address in ('javascript:alert(1)', 'file:///C:/x', 'https://x.com/"onclick="x', 'https://a b', None, 5):
            self.assertEqual(anki_export.web_address(address), '', address)
        self.clip(url='javascript:alert(1)', title='')
        self.assertEqual(self.deck()[1]['cards'][0]['source'], {'file': 'Z przeglądarki', 'page': None, 'chapter': ''})


class LinkExportTest(LibraryCase):
    CARD = {'type': 'basic', 'front': 'Q', 'back': 'A', 'source': {'file': 'A <b> & B', 'url': PAGE}}

    def test_package_links_to_the_page(self):
        target = Path(self.app.config['DATA_FOLDER']) / 'deck.apkg'
        anki_export.write_apkg(target, 'T', anki_export.checked_cards([self.CARD]))
        with zipfile.ZipFile(target) as archive:
            archive.extract('collection.anki2', target.parent)
        with closing(sqlite3.connect(target.parent / 'collection.anki2')) as db:
            fields = db.execute('SELECT flds FROM notes').fetchone()[0]
        self.assertIn('<a href="https://example.com/lekcja?id=1&amp;x=2">A &lt;b&gt; &amp; B</a>', fields)

    def test_table_keeps_the_address_as_text(self):
        target = Path(self.app.config['DATA_FOLDER']) / 'deck.csv'
        anki_export.write_csv(target, 'T', anki_export.checked_cards([self.CARD]))
        self.assertIn(PAGE, target.read_text(encoding='utf-8'))
