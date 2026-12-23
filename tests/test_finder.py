import sqlite3
import unittest
from contextlib import closing
from unittest import mock

from app.routes.api_common import conversion_jobs
from app.services import finder as finder_service
from app.services.finder import finder, snippet
from app.services.job_registry import registry
from app.services.library import library
from tests import other_browser
from tests.test_anki import pdf_bytes
from tests.test_library import LibraryCase

PAGES = ['Pierwsza strona o niczym.', 'Entropia to miara nieporzadku w ukladzie.', 'Trzecia strona, znowu o entropii i cieple.']
NOTE = {
    'title': 'Termodynamika', 'summary': 'Wykład o cieple.', 'stressed': [], 'marks': [], 'terms': [{'term': 'Entropia', 'meaning': 'miara nieporządku'}],
    'sections': [{'title': 'Druga zasada', 'text': 'Entropia nie maleje.', 'places': [], 'check': []}],
}


class FinderTest(LibraryCase):
    def setUp(self):
        super().setUp()
        self.made = self.call('post', '/api/library', title='Fizyka', file_ids=[self.source('wyklad.pdf', pdf_bytes(PAGES))['file_id']])
        self.addCleanup(self.client.delete, f'/api/library/{self.made["id"]}')

    def find(self, question, client=None):
        finder.synced.clear()
        response = (client or self.client).get('/api/find', query_string={'q': question})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['data']

    def kinds(self, question):
        return {item['kind']: item for item in self.find(question)['items']}

    def test_one_question_finds_pages_notes_and_cards(self):
        library.add_note(self.made['id'], NOTE['title'], NOTE)
        cards = [{'id': f'c{number}', 'type': 'basic', 'front': f'Pytanie {number}: czym jest entropia?', 'back': 'Miarą.'} for number in range(3)]
        cards.append({'id': 'c9', 'type': 'cloze', 'text': 'Zero {{c1::absolutne}} to 0 K.'})
        self.assertEqual(self.client.put('/api/anki/decks/deck-entropia', json={'title': 'Kolos', 'state': {'cards': cards, 'sources': []}}).status_code, 200)
        self.addCleanup(self.client.delete, '/api/anki/decks/deck-entropia')
        found = self.kinds('entropią')
        self.assertEqual({place['page'] for place in found['file']['places']}, {2, 3})
        self.assertEqual((found['file']['parent'], found['file']['library']), ('Fizyka', self.made['id']))
        self.assertEqual(found['deck']['count'], 3)
        self.assertEqual(found['note']['title'], 'Termodynamika')
        self.assertEqual(self.kinds('absolutne')['deck']['places'][0]['card'], 'c9')

    def test_recordings_say_the_minute(self):
        file_id = self.source('nagranie.txt', b'text')['file_id']
        conversion_jobs[file_id]['anki'] = {**conversion_jobs[file_id]['anki'], 'segments': [{'unit': 7, 'page': None, 'time': 1930, 'text': 'Teraz omówimy entalpię.'}]}
        self.call('put', f'/api/library/{self.made["id"]}', file_ids=[*library.file_ids(self.made['id']), file_id])
        place = self.kinds('entalpia')['file']['places'][0]
        self.assertEqual((place['time'], place['unit']), (1930, 7))
        self.assertIn('entalpię', place['quote'])

    def test_more_words_must_meet_or_help(self):
        self.assertEqual([place['page'] for place in self.kinds('entropii cieple')['file']['places']], [3])
        self.assertEqual({place['page'] for place in self.kinds('entropia kwantowa')['file']['places']}, {2, 3})
        self.assertEqual(self.find('czegotuniema'), {'items': [], 'jobs': []})
        for odd in ('"', '*', 'a" OR "b', '   ', '_', 'NEAR('):
            self.find(odd)

    def test_only_own_things_are_found_and_deleted_ones_disappear(self):
        self.assertEqual(self.find('entropia', other_browser(self.app))['items'], [])
        self.assertIn('file', self.kinds('entropia'))
        self.client.delete(f'/api/library/{self.made["id"]}')
        with closing(sqlite3.connect(finder.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM found_text WHERE key LIKE 'file:%'").fetchone()[0], 0)

    def test_clearing_everything_empties_the_search(self):
        self.assertIn('file', self.kinds('entropia'))
        self.client.delete('/api/data')
        with closing(sqlite3.connect(finder.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM found_text WHERE key LIKE 'file:%'").fetchone()[0], 0)

    def test_names_and_results(self):
        self.assertEqual(self.kinds('wyklad')['file']['title'], 'wyklad.pdf')
        path = self.folder / 'outputs' / 'Umowa_najmu.pdf'
        path.write_bytes(b'x')
        registry.start('job-umowa', 'local', 'convert', 'umowa.docx')
        registry.complete('job-umowa', str(path))
        self.assertEqual(self.find('umowa najem')['jobs'], [])
        self.assertEqual(self.find('umowa naj')['jobs'], [{'id': 'job-umowa', 'name': 'Umowa_najmu.pdf'}])

    def test_nothing_is_indexed_twice(self):
        self.find('entropia')
        finder.synced.clear()
        with mock.patch.object(finder_service.Finder, 'fill') as fill:
            self.find('entropia')
            fill.assert_not_called()

    def test_snippets_mark_the_found_words(self):
        text = 'Zacznijmy.\n\nW termodynamice   entropia (S) to funkcja stanu, a Entropii nie da się zmniejszyć. ' + 'Dalej jest tekst. ' * 30
        shown = snippet(text, ['entropia'])
        self.assertEqual([shown['text'][start:end] for start, end in shown['marks']], ['entropia', 'Entropii'])
        self.assertLess(len(shown['text']), 200)
        self.assertIn(shown['quote'], text)

    def test_a_moved_collection_is_found_once(self):
        context = self.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        owner = library.read('SELECT owner FROM library WHERE id = ?', self.made['id'])[0]['owner']
        library.write('UPDATE library SET owner = ? WHERE id = ?', 'somebody', self.made['id'])
        finder.sync('somebody', now=True)
        library.write('UPDATE library SET owner = ? WHERE id = ?', owner, self.made['id'])
        finder.synced.clear()
        with closing(sqlite3.connect(finder.path)) as db:
            before = db.execute('SELECT COUNT(*) FROM found_text').fetchone()[0]
        found = finder.find(owner, 'entropia')['items']
        self.assertEqual([item['count'] for item in found], [2])
        finder.sync('somebody', now=True)
        self.assertEqual([item['count'] for item in finder.find(owner, 'entropia')['items']], [2])
        with closing(sqlite3.connect(finder.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM found_text').fetchone()[0], before)


if __name__ == '__main__':
    unittest.main()
