import json

from app.services import study
from app.services.library import library
from tests import other_browser
from tests.test_anki import FakeModel
from tests.test_library import LibraryCase

LECTURE = [
    'Indeks Giniego mierzy niejednorodność klas w węźle drzewa.',
    'Dla węzła z jedną klasą indeks Giniego wynosi zero.',
    'Przycinanie drzewa usuwa gałęzie, które nie poprawiają dokładności na nowych danych.',
]
TEXT = '\n\n'.join(LECTURE).encode()


def dumped(**data):
    return json.dumps(data, ensure_ascii=False)


def raw(kind, topic, question, answer, quote, wrong=(), points=()):
    return {'kind': kind, 'topic': topic, 'question': question, 'answer': answer, 'wrong_options': list(wrong), 'points': list(points), 'passage': 1, 'quote': quote}


CHOICE = raw('choice', 'Indeks Giniego', 'Ile wynosi indeks Giniego dla jednej klasy?', 'zero', LECTURE[1], ('jeden', 'dwa', 'pół'))
OPEN = raw('open', 'Przycinanie', 'Po co przycina się drzewo?', 'Żeby usunąć zbędne gałęzie.', LECTURE[2], points=('Usuwa gałęzie.', 'Chodzi o dokładność na nowych danych.'))


def grade(*met, mistakes=()):
    return dumped(points=[{'number': number, 'met': value} for number, value in enumerate(met, 1)], mistakes=[{'said': said, 'right': right} for said, right in mistakes])


class StudyCase(LibraryCase):
    def setUp(self):
        super().setUp()
        self.library = self.collection(('wyklad.txt', TEXT))['id']

    def study(self, url, replies, method='post', **data):
        with FakeModel(replies) as model:
            started = self.call(method, url, **data)
            finished = self.wait(f'/api/anki/jobs/{started["job_id"]}')
        self.requests = model.requests
        self.finished = finished
        return self.call('get', f'/api/library/studies/{finished["result"]["study_id"]}') if finished['status'] == 'completed' else finished

    def ready_test(self, questions=(CHOICE, OPEN), **options):
        return self.study(f'/api/library/{self.library}/tests', [dumped(questions=list(questions))], count=len(questions), **options)


class PracticeTest(StudyCase):
    def test_answers_stay_hidden_until_the_test_is_checked(self):
        made = self.ready_test()
        self.assertEqual({question['kind'] for question in made['body']['questions']}, {'choice', 'open'})
        self.assertFalse([question for question in made['body']['questions'] if 'answer' in question or 'quote' in question])
        choice = next(question for question in made['body']['questions'] if question['kind'] == 'choice')
        self.assertEqual(set(choice['options']), {'zero', 'jeden', 'dwa', 'pół'})

    def test_checking_gives_points_topics_and_cards(self):
        made = self.ready_test()
        ids = {question['kind']: question['id'] for question in made['body']['questions']}
        given = {ids['choice']: 'zero', ids['open']: 'Usuwa gałęzie, żeby drzewo było większe'}
        checked = self.study(f'/api/library/studies/{made["id"]}/check', [grade('yes', 'no', mistakes=[('drzewo było większe', 'Drzewo staje się mniejsze.')])], answers=given)
        result = checked['body']['result']
        self.assertEqual((result['got'], result['max']), (1.5, 2))
        self.assertEqual(result['questions'][ids['open']], {'score': 0.5, 'missing': ['Chodzi o dokładność na nowych danych.'], 'mistakes': ['Drzewo staje się mniejsze.']})
        self.assertEqual([topic['topic'] for topic in result['topics']], ['Przycinanie', 'Indeks Giniego'])
        self.assertEqual(self.call('get', f'/api/library/{self.library}')['studies'][0]['score'], {'got': 1.5, 'max': 2})
        cards = self.call('post', f'/api/library/studies/{made["id"]}/cards')
        deck = self.call('get', f'/api/anki/decks/{cards["deck_id"]}')
        self.assertEqual([card['front'] for card in deck['state']['cards']], [OPEN['question']])
        self.assertEqual((cards['count'], deck['state']['cards'][0]['source']['file']), (1, 'wyklad.txt'))

    def test_a_mistake_the_student_did_not_write_is_dropped(self):
        made = self.ready_test([OPEN], style='open')
        given = {made['body']['questions'][0]['id']: 'Usuwa zbędne gałęzie'}
        checked = self.study(f'/api/library/studies/{made["id"]}/check', [grade('yes', 'yes', mistakes=[('indeks wynosi jeden', 'Wynosi zero.')])], answers=given)
        self.assertEqual(checked['body']['result']['got'], 1)

    def test_only_choice_questions_need_no_model_to_check(self):
        made = self.ready_test([CHOICE], style='choice')
        question = made['body']['questions'][0]
        started = self.call('post', f'/api/library/studies/{made["id"]}/check', answers={question['id']: 'jeden'})
        self.wait(f'/api/anki/jobs/{started["job_id"]}')
        self.assertEqual(self.call('get', f'/api/library/studies/{made["id"]}')['body']['result']['got'], 0)

    def test_typed_answers_are_kept_and_the_test_can_be_repeated(self):
        made = self.ready_test([CHOICE], style='choice')
        question = made['body']['questions'][0]['id']
        self.call('put', f'/api/library/studies/{made["id"]}/answers', answers={question: 'dwa', 'other': 'x'})
        self.assertEqual(self.call('get', f'/api/library/studies/{made["id"]}')['body']['answers'], {question: 'dwa'})
        again = self.call('post', f'/api/library/studies/{made["id"]}/again')['study_id']
        fresh = self.call('get', f'/api/library/studies/{again}')['body']
        self.assertEqual((fresh['answers'], [item['id'] for item in fresh['questions']]), ({}, [question]))

    def test_questions_without_proof_or_with_broken_options_are_refused(self):
        invented = {**OPEN, 'quote': 'Tego zdania nie ma w żadnym wykładzie z tego kursu.'}
        short = {**CHOICE, 'wrong_options': ['zero']}
        self.assertEqual(self.ready_test([invented, short])['error']['code'], 'err_study_failed')

    def test_wrong_options_are_refused(self):
        for options in ({'count': 0}, {'count': 99}, {'count': True}, {'count': 5, 'style': 'x'}):
            self.assertEqual(self.call('post', f'/api/library/{self.library}/tests', 400, **options), 'err_anki_options')

    def test_another_browser_sees_nothing(self):
        made = self.ready_test([CHOICE], style='choice')
        stranger = other_browser(self.app)
        for method, url in (('get', ''), ('delete', ''), ('post', '/check'), ('post', '/again'), ('post', '/cards'), ('put', '/answers')):
            self.assertEqual(getattr(stranger, method)(f'/api/library/studies/{made["id"]}{url}', json={}).status_code, 404, url)
        self.assertEqual(stranger.post(f'/api/library/{self.library}/map', json={}).status_code, 404)

    def test_everything_goes_away_with_the_collection(self):
        self.ready_test([CHOICE], style='choice')
        self.call('delete', f'/api/library/{self.library}')
        self.assertEqual(library.read('SELECT id FROM library_studies WHERE library_id = ?', self.library), [])


class ExplainTest(StudyCase):
    def test_the_explanation_is_compared_claim_by_claim(self):
        said = 'Indeks mierzy niejednorodność klas. Dla jednej klasy wynosi jeden.'
        statement = {'passage': 1}
        reply = dumped(
            statements=[
                {**statement, 'said': 'Indeks mierzy niejednorodność klas', 'quote': LECTURE[0], 'fact': 'Mierzy niejednorodność.', 'verdict': 'right'},
                {**statement, 'said': 'Dla jednej klasy wynosi jeden', 'quote': LECTURE[1], 'fact': 'Wynosi zero.', 'verdict': 'wrong'},
                {**statement, 'said': 'Czegoś takiego student nie powiedział wcale', 'quote': LECTURE[1], 'fact': 'Nieprawda.', 'verdict': 'wrong'},
            ],
            missing=[{'text': 'Drzewo się przycina.', 'passage': 1, 'quote': LECTURE[2]}], in_material=True, ask='Po co przycinać?',
        )
        body = self.study(f'/api/library/{self.library}/explanations', [reply], topic='Indeks Giniego', text=said)['body']
        self.assertEqual([item['correct'] for item in body['wrong']], ['Wynosi zero.'])
        self.assertEqual([item['text'] for item in body['covered']], ['Mierzy niejednorodność.'])
        self.assertEqual((body['missing'][0]['quote'], body['missing'][0]['source']['file']), (LECTURE[2], 'wyklad.txt'))

    def test_an_unknown_topic_and_an_empty_text_are_explained(self):
        nothing = dumped(statements=[], missing=[], in_material=False, ask='')
        self.assertEqual(self.study(f'/api/library/{self.library}/explanations', [nothing], topic='Kwanty', text='Kwanty to takie małe porcje.')['error']['code'], 'err_study_topic')
        self.assertEqual(self.call('post', f'/api/library/{self.library}/explanations', 400, topic='Kwanty', text='nie'), 'err_study_short')


class PastTest(StudyCase):
    def add(self, name, questions, pairs=()):
        file = self.source(name, ' '.join(question for question, _topic in questions).encode())['file_id']
        replies = [dumped(questions=[{'question': question, 'topic': topic} for question, topic in questions]), dumped(pairs=[{'first': one, 'second': other, 'sure': True} for one, other in pairs])]
        return self.study(f'/api/library/{self.library}/past', replies, file_ids=[file])

    def test_topics_that_return_come_first_and_lead_to_the_lecture(self):
        self.add('kolos24.txt', [('Po co przycina się drzewo?', 'Przycinanie drzewa'), ('Co to jest entropia?', 'Entropia')])
        found = self.add('kolos25.txt', [('Opisz pruning.', 'Pruning')], [('Przycinanie drzewa', 'Pruning')])
        topics = found['body']['topics']
        self.assertEqual([(topic['name'], len(topic['tests'])) for topic in topics], [('Przycinanie drzewa', 2), ('Entropia', 1)])
        self.assertEqual(topics[0]['places'][0]['file'], 'wyklad.txt')
        self.assertEqual(len(library.studies(self.library)), 1)
        first = found['body']['tests'][0]['id']
        left = self.call('delete', f'/api/library/{self.library}/past/{first}')
        self.assertEqual([(topic['name'], len(topic['questions'])) for topic in left['body']['topics']], [('Przycinanie drzewa', 1)])
        self.assertIsNone(self.call('delete', f'/api/library/{self.library}/past/{left["body"]["tests"][0]["id"]}'))
        self.assertEqual(library.studies(self.library), [])

    def test_a_practice_test_can_follow_the_old_ones(self):
        self.add('kolos.txt', [('Oblicz indeks Giniego dla węzła 3 i 1.', 'Indeks Giniego')])
        self.ready_test([CHOICE], style='choice', like_past=True)
        self.assertIn('Oblicz indeks Giniego dla węzła 3 i 1.', json.dumps(self.requests, ensure_ascii=False))

    def test_files_without_questions_are_explained(self):
        file = self.source('lista.txt', 'Lista zakupów: chleb i masło.'.encode())['file_id']
        self.assertEqual(self.study(f'/api/library/{self.library}/past', [dumped(questions=[])], file_ids=[file])['error']['code'], 'err_study_no_past')


class MapTest(StudyCase):
    def test_concepts_are_joined_and_lead_to_their_place(self):
        concepts = [{'name': 'Indeks Giniego', 'meaning': 'Miara niejednorodności.'}, {'name': 'Przycinanie drzewa', 'meaning': 'Usuwanie gałęzi.'}]
        links = [{'first': 'Przycinanie drzewa', 'relation': 'korzysta z', 'second': 'Indeks Giniego'}, {'first': 'Indeks Giniego', 'relation': 'jest', 'second': 'Nieznane'}]
        reply = [dumped(concepts=concepts, links=links), dumped(pairs=[])]
        body = self.study(f'/api/library/{self.library}/map', reply)['body']
        self.assertEqual(sorted(concept['name'] for concept in body['concepts']), ['Indeks Giniego', 'Przycinanie drzewa'])
        self.assertEqual([link['text'] for link in body['links']], ['korzysta z'])
        self.assertTrue(all(concept['places'] for concept in body['concepts']))
        self.study(f'/api/library/{self.library}/map', reply)
        self.assertEqual(len(library.studies(self.library)), 1)

    def test_a_broken_answer_about_the_same_names_does_not_lose_the_map(self):
        concepts = [{'name': name, 'meaning': 'Opis.'} for name in ('Indeks Giniego', 'Przycinanie drzewa')]
        body = self.study(f'/api/library/{self.library}/map', [dumped(concepts=concepts, links=[]), 'broken', 'broken', 'broken'])['body']
        self.assertEqual(len(body['concepts']), 2)

    def test_short_names_do_not_mix(self):
        self.assertNotEqual(study.key_of('Algorytm C4.5'), study.key_of('Algorytm k-NN'))
        self.assertEqual(study.key_of('Drzewa decyzyjne'), study.key_of('drzewo decyzyjne'))
