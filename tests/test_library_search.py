import sqlite3
import time
from contextlib import closing
from unittest import mock

import numpy

from app.services import library_search as search_service
from app.services.doc_search import words
from app.services.library import library
from app.services.library_search import expression, library_search, wanted_words
from app.services.search_models import SearchModelError, search_models
from tests.library_files import CHECKING, TOPICS, TUNING, fill_library
from tests.test_library import LibraryCase

OWNER, STRANGER = 'local', 'f' * 32


def meaning_of(texts):
    found = numpy.zeros((len(texts), 64), dtype=numpy.float16)
    for row, text in zip(found, texts):
        for word in words(text):
            row[sum(map(ord, word[:4])) % 64] += 0.1
    return found


def told(passages, name, phrase):
    return any(passage['file'] == name and phrase in ' '.join(passage['text'].split()) for passage in passages)


class LibrarySearchTest(LibraryCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fill_library(OWNER, cls.folder / 'made')

    def place(self, questions):
        good = 0
        for question, wanted in questions:
            passages = library_search.find(OWNER, [question])['passages'][:5]
            good += bool(wanted) and all(told(passages, *place) for place in wanted)
        return good

    def test_words_alone_find_most_places_among_the_first_five(self):
        self.assertGreaterEqual(self.place(TUNING), 17)
        self.assertGreaterEqual(self.place(CHECKING), 20)

    def test_the_result_has_everything_other_features_need(self):
        found = library_search.find(OWNER, ['Co mówiłem z promotorem o próbie kontrolnej?'], limit=3)
        first = found['passages'][0]
        self.assertEqual((found['searched'], found['unsearched'], found['precise']), (sum(map(len, TOPICS.values())), [], False))
        self.assertLessEqual(len(found['passages']), 3)
        self.assertEqual((first['file'], first['parent']), ('Konsultacje z promotorem 2025-10-14.mp3', 'Praca magisterska'))
        self.assertEqual([part['time'] for part in first['parts']], [0, 95, 190])
        self.assertRegex(first['added'], r'^\d{4}-\d\d-\d\d$')

    def test_only_chosen_files_are_searched(self):
        name = 'Umowa najmu 2024.pdf'
        file_id = library.read('SELECT file_id FROM library_files WHERE name = ?', name)[0]['file_id']
        found = library_search.find(OWNER, ['Ile wynosi czynsz?'], files=[file_id])
        self.assertEqual((found['searched'], {passage['file'] for passage in found['passages']}), (1, {name}))

    def test_common_words_and_signs_do_not_break_the_search(self):
        self.assertEqual(wanted_words(['Co to jest?']), [])
        self.assertEqual(expression(['czynsz', '2024', 'sen']), '"czyn"* OR "2024" OR "sen"')
        for question in ('Co to jest?', '"', '* OR (', 'NEAR(a b)', '%', ''):
            library_search.find(OWNER, [question])

    def test_words_and_meaning_work_together(self):
        with mock.patch.object(search_models, 'ready', return_value=True), mock.patch.object(search_models, 'vectors', side_effect=meaning_of) as read, \
                mock.patch.object(search_models, 'scores', side_effect=lambda question, texts: [text.count('4797') for text in texts]):
            found = library_search.find(OWNER, ['Na jaką kwotę była faktura za katalogi?'])
            self.assertTrue(found['precise'])
            self.assertIn('4797', found['passages'][0]['text'])
            read.reset_mock()
            library_search.find(OWNER, ['Inne pytanie o fakturę'])
            self.assertEqual(read.call_count, 1)
        with mock.patch.object(search_models, 'ready', return_value=True), mock.patch.object(search_models, 'vectors', side_effect=SearchModelError('gone')):
            found = library_search.find(OWNER, ['Gdzie mam trzymać rower?'])
            self.assertFalse(found['precise'])
            self.assertTrue(told(found['passages'], 'Regulamin budynku.pdf', 'w wózkowni'))

    def test_a_short_patience_still_gives_an_answer(self):
        with mock.patch.object(search_models, 'ready', return_value=True), mock.patch.object(search_models, 'vectors', side_effect=meaning_of) as read, \
                mock.patch.object(search_models, 'scores', side_effect=lambda question, texts: [0] * len(texts)):
            found = library_search.find(OWNER, ['Ile zapłaciłem za prąd w lutym 2026?'], patience=-1)
            self.assertEqual(read.call_count, 1)
            self.assertTrue(found['passages'])


class PrivacyTest(LibraryCase):
    def add(self, owner, name, text):
        folder = self.folder / f'made-{time.monotonic_ns()}'
        fill_library(owner, folder, {'Zbiór': {name: [text]}})
        found = library.list(owner)[0]['id']
        self.addCleanup(library.delete, found, owner)
        return found

    def found(self, owner, question):
        return [passage['file'] for passage in library_search.find(owner, [question])['passages']]

    def test_a_stranger_sees_nothing(self):
        self.add(OWNER, 'sejf.txt', 'Szyfr do sejfu to turkusowy wieloryb.')
        file_id = library.read('SELECT file_id FROM library_files WHERE name = ?', 'sejf.txt')[0]['file_id']
        self.assertEqual(self.found(OWNER, 'szyfr sejfu'), ['sejf.txt'])
        found = library_search.find(STRANGER, ['szyfr sejfu'], files=[file_id])
        self.assertEqual((found['passages'], found['searched'], found['unsearched']), ([], 0, []))

    def test_a_deleted_file_leaves_no_text_behind(self):
        made = self.add(OWNER, 'dziennik.txt', 'Tajemnica o turkusowym wielorybie z dziennika.')
        self.assertEqual(self.found(OWNER, 'turkusowy wieloryb'), ['dziennik.txt'])
        self.assertEqual(self.client.delete(f'/api/library/{made}').status_code, 200)
        self.assertEqual(self.found(OWNER, 'turkusowy wieloryb'), [])
        with closing(sqlite3.connect(library_search.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM passages WHERE body LIKE '%dziennika%'").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM passage_words WHERE passage_words MATCH 'wielorybie'").fetchone(), (0,))

    def test_a_file_taken_out_of_a_collection_is_not_found(self):
        made = self.add(OWNER, 'list.txt', 'List o fioletowym zeppelinie.')
        self.assertEqual(self.found(OWNER, 'fioletowy zeppelin'), ['list.txt'])
        self.call('put', f'/api/library/{made}', file_ids=[])
        self.assertEqual(self.found(OWNER, 'fioletowy zeppelin'), [])

    def test_a_changed_file_is_read_again(self):
        self.add(OWNER, 'skan.txt', 'Dawna treść o parowozie.')
        file_id = library.read('SELECT file_id FROM library_files WHERE name = ?', 'skan.txt')[0]['file_id']
        self.assertEqual(self.found(OWNER, 'parowóz'), ['skan.txt'])
        source = library.source(file_id, OWNER)
        source['material']['segments'][0]['text'] = 'Nowa treść o sterowcu.'
        library.refresh(file_id, {'input_path': source['path'], 'original_filename': 'skan.txt', 'anki': source['material']})
        self.assertEqual((self.found(OWNER, 'parowóz'), self.found(OWNER, 'sterowca')), ([], ['skan.txt']))

    def test_files_that_cannot_be_read_are_named(self):
        self.add(OWNER, 'nagranie.mp3', 'Rozmowa.')
        row = library.read('SELECT file_id FROM library_files WHERE name = ?', 'nagranie.mp3')[0]
        source = library.source(row['file_id'], OWNER)
        material = {**source['material'], 'segments': []}
        library.refresh(row['file_id'], {'input_path': source['path'], 'original_filename': 'nagranie.mp3', 'anki': material})
        found = library_search.find(OWNER, ['rozmowa'])
        self.assertEqual((found['searched'], [(item['file'], item['reason']) for item in found['unsearched']]), (0, [('nagranie.mp3', 'needs_speech')]))

    def test_an_older_version_of_the_index_is_built_again(self):
        self.add(OWNER, 'umowa.txt', 'Umowa o bursztynowy kompas.')
        self.assertEqual(self.found(OWNER, 'bursztynowy kompas'), ['umowa.txt'])
        with mock.patch.object(search_service, 'VERSION', 'new'):
            library_search.init_app(self.app)
            self.assertEqual(self.found(OWNER, 'bursztynowy kompas'), ['umowa.txt'])
        library_search.init_app(self.app)
        self.assertEqual(self.found(OWNER, 'bursztynowy kompas'), ['umowa.txt'])
