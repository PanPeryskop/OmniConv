import json
import os
import unittest
from unittest import mock

from docx import Document

from app.services.gathering import checks
from app.services.gathering.drafts import drafts
from app.services.gathering.reading import read_file
from app.services.gathering.values import different, values_of
from app.services.library import library
from tests.gathering_sets import SETS
from tests.test_anki import OFFLINE_URL, FakeModel
from tests.test_library import LibraryCase

SHOP = ('Umowa.txt', 'Klient może odstąpić od umowy w ciągu 14 dni od jej podpisania.')
RULES = ('Regulamin.txt', 'Od umowy klient może odstąpić w ciągu 30 dni od podpisania.')


def read(name, text):
    material = {'kind': 'txt', 'chapters': [], 'segments': [{'page': None, 'text': text, 'unit': 1, 'bold': []}]}
    return read_file(name, name, 'x.txt', material)[0]


def judged(verdict, first='30 dni', second='14 dni'):
    return json.dumps({'first_about': 'x', 'second_about': 'x', 'first_value': first, 'second_value': second, 'verdict': verdict})


def confirmed(both):
    return json.dumps({'how_both_could_be_true': '', 'both_can_be_true': both})


def scope(first='', second=''):
    return json.dumps({'first_words': first, 'second_words': second})


def files(*pairs):
    return [(name, text.encode()) for name, text in pairs]


class ValueTest(unittest.TestCase):
    def differs(self, first, second):
        return bool(different(values_of(first), values_of(second)))

    def test_the_same_value_written_in_another_way_is_no_difference(self):
        for first, second in (('14 dni', 'dwa tygodnie'), ('2 h', '120 minut'), ('4 mln zł', '4 000 000 zł'), ('1,5 kg', '1500 g'), ('3 maja', '03.05.2026'), ('9:30', 'o 9:30'), ('24 months', '2 years'), ('18 zł', '18,00 zł')):
            self.assertFalse(self.differs(first, second), (first, second))

    def test_another_value_is_a_difference(self):
        for first, second in (('14 dni', '30 dni'), ('trzynastego stycznia', '14 stycznia'), ('9:30', '10:30'), ('40%', 'sixty percent'), ('w 1998 roku', 'w 1995 roku'), ('206 kości', '260 kości')):
            self.assertTrue(self.differs(first, second), (first, second))

    def test_values_of_different_things_are_not_compared(self):
        self.assertFalse(self.differs('waży 5 kg', 'trwa 7 dni'))


class PairTest(unittest.TestCase):
    def measured(self, name):
        conflicts, fine = SETS[name]
        sentences = [found for first, said, second, other in [*conflicts, *fine] for found in read(first, said) + read(second, other)]
        pairs, _scoped = checks.candidates(checks.facts_of(sentences))
        wanted = {frozenset((said, other)) for _first, said, _second, other in conflicts}
        reached = {frozenset(fact['text'] for fact in pair['facts']) for pair in pairs}
        sure = {frozenset(fact['text'] for fact in pair['facts']) for pair in pairs if checks.sure_without_model(pair)}
        return len(wanted & reached), len(sure - wanted), len(pairs)

    def test_true_pairs_reach_the_model_and_code_alone_is_careful(self):
        for name, least, most in (('tuning', 20, 0), ('checking', 17, 2)):
            reached, false, total = self.measured(name)
            self.assertGreaterEqual(reached, least, name)
            self.assertLessEqual(false, most, name)
            self.assertLess(total, 60, name)


class CheckTest(LibraryCase):
    def check(self, replies, pairs, everything=False):
        self.library = self.collection(*files(*pairs))['id']
        with FakeModel(replies) if replies is not None else mock.patch.dict('os.environ', {'LMSTUDIO_API_URL': OFFLINE_URL}) as model:
            started = self.call('post', f'/api/library/{"all" if everything else self.library}/gather', kind='check')
            self.job = self.wait(f'/api/anki/jobs/{started["job_id"]}')
        self.requests = model.requests if replies is not None else []
        self.study = started['study_id']
        return self.call('get', f'/api/library/gathered/{self.study}')['body']

    def test_both_places_are_shown_when_the_model_is_sure_twice(self):
        body = self.check([judged('conflict'), confirmed(False)], [SHOP, RULES])
        self.assertEqual({(side['value'], side['place']['file']) for side in body['pairs'][0]['sides']}, {('14 dni', 'Umowa.txt'), ('30 dni', 'Regulamin.txt')})

    def test_a_doubtful_pair_is_not_shown(self):
        for replies in ([judged('same')], [judged('conflict', '99 dni', '14 dni')], [judged('conflict', 'dni', 'dni')]):
            body = self.check(replies, [SHOP, RULES])
            self.assertEqual((body['state'], body['pairs']), ('done', []), replies)

    def test_a_made_up_reason_does_not_hide_a_difference(self):
        for replies in ([judged('other_scope')], [judged('conflict'), confirmed(True)]):
            body = self.check(replies, [SHOP, RULES])
            self.assertEqual({(side['value'], side['place']['file']) for side in body['pairs'][0]['sides']}, {('14 dni', 'Umowa.txt'), ('30 dni', 'Regulamin.txt')})

    def test_a_reason_must_be_written_beside_the_sentence(self):
        dose = [('Ulotka.txt', 'Dzieci od 6 do 12 lat. Jednorazowa dawka syropu wynosi 5 ml.'), ('Zalecenia.txt', 'Dorośli biorą lek rano. Jednorazowa dawka syropu wynosi 15 ml.')]
        for words, shown in ((scope('Dzieci', 'Dorośli'), 0), (scope('Dorośli', 'Dzieci'), 1), (scope(), 1), (scope('inna ulotka', 'inne zalecenia'), 1)):
            body = self.check([judged('other_scope'), words], dose)
            self.assertEqual(len(body['pairs']), shown, words)

    def test_files_of_the_same_kind_may_differ(self):
        body = self.check([judged('other_scope')], [('Umowa Kowalski.txt', 'Miesięczny czynsz za lokal wynosi 2100 zł.'), ('Umowa Nowak.txt', 'Miesięczny czynsz za lokal wynosi 2450 zł.')])
        self.assertEqual((body['pairs'], body['other_scope']), ([], 1))

    def test_another_year_does_not_reach_the_model(self):
        body = self.check([], [('Umowa 2024.txt', 'Miesięczny czynsz za lokal wynosi 2100 zł.'), ('Umowa 2026.txt', 'Miesięczny czynsz za lokal wynosi 2450 zł.')])
        self.assertEqual((body['pairs'], body['other_scope'], self.requests), ([], 1, []))

    def test_without_a_model_different_numbers_are_shown(self):
        body = self.check(None, [SHOP, RULES])
        self.assertEqual((len(body['pairs']), body['unwritten']), (1, True))
        made = self.call('post', f'/api/library/gathered/{self.study}/print', format='docx', ui_language='pl')
        path = self.folder / 'check.docx'
        path.write_bytes(self.client.get(made['download_url']).data)
        text = '\n'.join(paragraph.text for paragraph in Document(path).paragraphs)
        self.assertTrue('Warto sprawdzić' in text and 'niepełna' in text and 'Regulamin.txt' in text)

    def test_a_model_that_stops_answering_leaves_work_to_finish(self):
        more = [('Plan.txt', 'Egzamin z biologii odbędzie się 3 lutego w auli B.'), ('Mail.txt', 'Egzamin z biologii odbędzie się 10 lutego w auli B.')]
        with mock.patch('app.services.gathering.writer.Gatherer.parallel', return_value=1), mock.patch('app.services.gathering.checks.judge', side_effect=[('conflict', json.loads(judged('conflict'))), RuntimeError]):
            body = self.check([], [SHOP, RULES, *more])
        self.assertEqual((body['state'], body['error']['code']), ('stopped', 'err_gather_failed'))

    def test_all_files_are_compared_and_removed_files_are_forgotten(self):
        library.delete_all('local')
        body = self.check([judged('conflict'), confirmed(False)] * 2, [SHOP, RULES], everything=True)
        self.assertEqual(len(body['pairs']), 1)
        opened = self.call('get', '/api/library/all')
        self.assertEqual([study['kind'] for study in opened['studies']], ['check'])
        self.assertEqual(self.call('post', '/api/library/all/gather', 400, kind='sheet'), 'err_anki_options')
        drafts.of(self.study).keep('answers', 'x', 1)
        kept = [file['file_id'] for file in self.call('get', f'/api/library/{self.library}')['files'] if file['filename'] == 'Umowa.txt']
        self.call('put', f'/api/library/{self.library}', file_ids=kept)
        body = self.call('get', f'/api/library/gathered/{self.study}')['body']
        self.assertEqual((body['pairs'], [file['file'] for file in body['files']]), ([], ['Umowa.txt']))
        self.assertFalse(os.path.exists(os.path.join(drafts.folder, self.study)))
        library.delete_all('local')
        self.assertEqual(library.read('SELECT id FROM library_studies'), [])
