import hashlib
import io
import json
import os
import queue
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import numpy

from app.routes.api_common import conversion_jobs
from app.services import doc_chat, doc_index, model_files, search_models
from app.services.doc_index import DocumentIndex, document_index
from app.services.doc_search import OVERLAP_CHARS, SEARCH_CHARS, search_passages, within
from app.services.scheduler import drop_old_indexes
from app.services.search_models import SearchModelError, SearchModels
from tests.test_anki import AppCase, FakeModel, paged_source, pdf_bytes
from tests.test_chat import SECRET, answer, long_pages, seen_by

MEANINGS = (('kot', 'mruczek', 'cat'), ('samochód', 'auto', 'pojazd'), ('archive', 'secret room'))


def meaning_of(text):
    return [1.0 if any(word in text.casefold() for word in group) else 0.0 for group in MEANINGS] + [0.1]


class FakeSearch:
    def __init__(self, broken=False):
        self.embedded, self.ranked, self.broken, self.device = [], [], broken, 'cuda'

    def ready(self):
        return True

    def vectors(self, texts):
        if self.broken:
            raise SearchModelError('broken')
        self.embedded += texts
        found = numpy.array([meaning_of(text) for text in texts])
        return (found / numpy.linalg.norm(found, axis=1, keepdims=True)).astype(numpy.float16)

    def question_vectors(self, questions):
        return self.vectors(questions) if self.broken else numpy.array([meaning_of(text) for text in questions], dtype=numpy.float16)

    def scores(self, question, texts):
        self.ranked.append((question, texts))
        wanted = numpy.array(meaning_of(question))
        return [float(wanted @ numpy.array(meaning_of(text))) for text in texts]


def text_source(*parts, name='a.txt', file_id='f1'):
    segments = [{'page': None, 'unit': number, 'text': text} for number, text in enumerate(parts, 1)]
    return {'name': name, 'id': file_id, 'kind': 'txt', 'chapters': [], 'segments': segments}


class PassageTest(unittest.TestCase):
    def test_sentences_stay_whole_and_passages_overlap(self):
        sentences = [f'Zdanie numer {number} opisuje kolejny krok pracy w archiwum.' for number in range(80)]
        passages = search_passages([text_source(' '.join(sentences))])
        self.assertGreater(len(passages), 3)
        for passage in passages:
            self.assertLessEqual(len(passage['text']), SEARCH_CHARS + 1)
            self.assertTrue(passage['text'].startswith('Zdanie') and passage['text'].endswith('archiwum.'))
        for before, after in zip(passages, passages[1:]):
            start = after['text'].split('.')[0]
            self.assertIn(start, before['text'][-OVERLAP_CHARS - 20:])
        self.assertTrue(all(any(sentence in passage['text'] for passage in passages) for sentence in sentences))

    def test_long_sentence_still_overlaps(self):
        first = 'Typ drugi oznacza zawał związany z ' + 'bardzo ' * 130 + 'dużym niedokrwieniem'
        passages = search_passages([text_source(first, 'ze zwiększonym zapotrzebowaniem na tlen. ' + 'Dalszy opis choroby. ' * 20)])
        self.assertTrue(passages[1]['text'].startswith('bardzo') and 'dużym niedokrwieniem\nze zwiększonym' in passages[1]['text'])
        self.assertEqual((passages[0]['unit'], [part['unit'] for part in passages[1]['parts']]), (1, [1, 2]))

    def test_best_passage_comes_first(self):
        passages = [{'text': 'x' * 100} for _ in range(6)]
        self.assertEqual(within(passages, [4, 1, 3, 0], 300, best_first=True), [4, 1, 3])
        self.assertEqual(within(passages, [4, 1, 3, 0], 300), [1, 3, 4])

    def test_short_parts_are_joined_but_chapters_are_not(self):
        source = paged_source(['Pierwsza strona.', 'Druga strona.', 'Trzecia strona.'], [{'title': 'A', 'start': 1, 'end': 2}, {'title': 'B', 'start': 3, 'end': 3}])
        passages = search_passages([source])
        self.assertEqual([(passage['text'], passage['chapter'], passage['page']) for passage in passages], [('Pierwsza strona.\nDruga strona.', 'A', 1), ('Trzecia strona.', 'B', 3)])

    def test_no_text_is_lost_in_long_words(self):
        word = 'x' * 3500
        passages = search_passages([text_source(word)])
        self.assertEqual(''.join(passage['text'] for passage in passages), word)

    def test_quote_points_to_its_own_page(self):
        source = paged_source(['Na pierwszej stronie stoi wysoka wieża zegarowa.', 'Na drugiej stronie płynie szeroka i spokojna rzeka.'], [])
        passage = search_passages([source])[0]
        place = doc_chat.exact_place('płynie szeroka i spokojna rzeka', passage)
        self.assertEqual((place['page'], place['file']), (2, source['name']))
        across = doc_chat.exact_place('wysoka wieża zegarowa. Na drugiej stronie płynie', passage)
        self.assertEqual(across['page'], 1)


def careful(text, quotes=(), found=True, subject='?'):
    return json.dumps({'quotes': [{'passage': number, 'quote': quote} for number, quote in quotes], 'subject': subject, 'found': found, 'overview': False, 'answer': text})


def shape_of(request):
    return list(request['response_format']['json_schema']['schema']['properties'])


class IndexCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.app = mock.Mock(config={'DATA_FOLDER': folder.name})
        self.index = DocumentIndex()
        self.index.init_app(self.app)
        self.fake = FakeSearch()
        patched = mock.patch.object(doc_index, 'search_models', self.fake)
        patched.start()
        self.addCleanup(patched.stop)
        filler = [f'Akapit {number} mówi o pogodzie i wietrze nad morzem. ' * 18 for number in range(60)]
        self.source = text_source(*filler[:40], 'Mruczek śpi na parapecie i łapie myszy. ' * 22, *filler[40:])
        self.passages = search_passages([self.source])

    def stored(self):
        with closing(sqlite3.connect(self.index.path)) as db:
            return db.execute('SELECT file_id, mark FROM vectors').fetchall()


class IndexTest(IndexCase):
    def test_other_words_are_found_by_meaning(self):
        self.assertEqual(self.index.words(self.passages).rank(['kot']), [])
        best = self.index.rank(self.passages, ['Co robi kot?'], [])
        self.assertIn('Mruczek', self.passages[best[0]]['text'])
        self.assertEqual(sorted(best), list(range(len(self.passages))))
        self.assertEqual(len(self.fake.ranked[0][1]), doc_index.CANDIDATES)
        self.fake.device = 'cpu'
        self.index.rank(self.passages, ['kot'], [])
        self.assertEqual(len(self.fake.ranked[1][1]), doc_index.CANDIDATES_ON_PROCESSOR)

    def test_index_survives_a_restart_and_reads_only_changes(self):
        self.index.rank(self.passages, ['kot'], [])
        self.assertEqual(len(self.stored()), len({passage['text'] for passage in self.passages}))
        again = DocumentIndex()
        again.init_app(self.app)
        self.fake.embedded.clear()
        again.rank(self.passages, ['kot'], [])
        self.assertEqual(self.fake.embedded, [])
        changed = {**self.source, 'segments': [*self.source['segments'], {'page': None, 'unit': 99, 'text': 'Nowe auto stoi w garażu. ' * 60}]}
        again.rank(search_passages([changed]), ['auto'], [])
        self.assertTrue(self.fake.embedded)
        self.assertLess(len(self.fake.embedded), 5)

    def test_index_disappears_with_the_file(self):
        other = search_passages([text_source('Auto stoi. ' * 300, file_id='f2')])
        self.index.rank(self.passages + other, ['kot'], [])
        self.index.forget('f1')
        self.assertEqual({row[0] for row in self.stored()}, {'f2'})
        self.index.forget_missing({'f3'})
        self.assertEqual(self.stored(), [])

    def test_text_without_a_file_is_not_stored(self):
        self.index.rank(search_passages([text_source('Auto stoi. ' * 300, file_id=None)]), ['auto'], [])
        self.assertEqual(self.stored(), [])

    def test_damaged_index_starts_again(self):
        self.index.rank(self.passages, ['kot'], [])
        size = os.path.getsize(self.index.path)
        for start, garbage in ((0, b'damaged' * 50), (4096, b'x' * (size - 4096))):
            with self.subTest(start=start):
                with open(self.index.path, 'r+b') as handle:
                    handle.seek(start)
                    handle.write(garbage)
                with self.assertLogs(doc_index.logger, 'WARNING'):
                    self.index.init_app(self.app)
                self.assertEqual(self.stored(), [])
                self.index.rank(self.passages, ['kot'], [])
                self.assertTrue(self.stored())

    def test_new_model_starts_a_new_index(self):
        self.index.rank(self.passages, ['kot'], [])
        with mock.patch.object(doc_index, 'VERSION', 'newer'):
            self.index.init_app(self.app)
        self.assertEqual(self.stored(), [])

    def test_reading_can_be_stopped_and_continued(self):
        seen = []

        def stop():
            if len(seen) == 1:
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            self.index.rank(self.passages, ['kot'], [], stop, lambda *place: seen.append(place))
        saved = len(self.stored())
        self.assertEqual(saved, doc_index.BATCH)
        self.fake.embedded.clear()
        self.index.rank(self.passages, ['kot'], [])
        self.assertEqual(len(self.fake.embedded), len({passage['text'] for passage in self.passages}) - saved)

    def test_word_index_is_built_once(self):
        with mock.patch.object(doc_index, 'SearchIndex', wraps=doc_index.SearchIndex) as built:
            for _ in range(3):
                self.index.rank(self.passages, ['kot'], [])
        self.assertEqual(built.call_count, 1)


class ChatSearchTest(AppCase):
    def ask(self, source, question, fake, replies, **extra):
        with mock.patch.object(doc_index, 'search_models', fake), mock.patch.object(doc_chat, 'search_models', fake), FakeModel(replies) as model:
            return self.run_job('/api/chat/ask', {'file_ids': [source['file_id']], 'question': question, **extra})['result'], model

    def test_answer_uses_the_meaning_and_a_short_plan(self):
        source, fake = self.source('long.pdf', pdf_bytes(long_pages())), FakeSearch()
        plan = json.dumps({'question': 'Something else?', 'scope': 'one_topic'})
        result, model = self.ask(source, 'How to enter the secret room?', fake, [plan, careful('The bronze key.', [(1, SECRET)])])
        self.assertIn(SECRET, ' '.join(seen_by(model).split()))
        self.assertEqual(list(model.requests[0]['response_format']['json_schema']['schema']['properties']), ['question', 'scope'])
        self.assertEqual(fake.ranked[0][0], 'How to enter the secret room?')
        self.assertNotIn('(Meaning', seen_by(model))
        self.assertEqual((result['found'], result['quotes'][0]['page']), (True, 20))
        self.assertTrue(fake.embedded)

    def ask_twice(self, *replies):
        source, fake = self.source('long.pdf', pdf_bytes(long_pages())), FakeSearch()
        plan = json.dumps({'question': 'archive', 'scope': 'one_topic'})
        return self.ask(source, 'What opens the archive?', fake, [plan, *replies])

    def test_answer_names_whose_fact_it_is(self):
        result, model = self.ask_twice(careful('A key.', [(1, SECRET)]))
        self.assertEqual((result['answer'], result['found'], len(model.requests)), ('A key.', True, 2))
        self.assertEqual(shape_of(model.requests[1]), ['quotes', 'subject', 'found', 'overview', 'answer'])

    def test_missing_answer_is_looked_for_twice(self):
        result, model = self.ask_twice(careful('Not here.', found=False), answer('Still not here.', found=False))
        self.assertEqual((result['found'], result['answer'], result['quotes'], len(model.requests)), (False, 'Not here.', [], 3))
        self.assertEqual(shape_of(model.requests[2]), ['found', 'overview', 'quotes', 'answer'])

    def test_second_look_is_used_only_after_a_check(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                check = json.dumps({'asked': 'the key', 'given': 'the key' if confirmed else '?', 'answers': confirmed})
                result, model = self.ask_twice(careful('Not here.', found=False), answer('A key.', [(1, SECRET)]), check)
                self.assertEqual((result['found'], result['answer']), (True, 'A key.') if confirmed else (False, 'Not here.'))
                self.assertEqual(shape_of(model.requests[3]), ['asked', 'given', 'answers'])
                self.assertIn(SECRET, ' '.join(seen_by(model).split()))

    def test_fact_about_somebody_else_is_not_an_answer(self):
        other = json.dumps({'asked': 'the key of Maria', 'given': '?', 'answers': False})
        result, model = self.ask_twice(careful('A key.', [(1, SECRET)], subject='Maria Nowak'), other)
        self.assertEqual((result['found'], result['answer'], result['quotes'], len(model.requests)), (False, '', [], 3))
        same = json.dumps({'asked': 'the key', 'given': 'the key', 'answers': True})
        result, _model = self.ask_twice(careful('A key.', [(1, SECRET)], subject='Maria Nowak'), same)
        self.assertEqual((result['found'], result['answer']), (True, 'A key.'))

    def test_subject_from_the_passage_needs_no_check(self):
        result, model = self.ask_twice(careful('A key.', [(1, SECRET)], subject=SECRET.split()[-1]))
        self.assertEqual((result['found'], len(model.requests)), (True, 2))

    def test_second_look_needs_a_real_quote(self):
        result, model = self.ask_twice(careful('Not here.', found=False), answer('A key.', [(1, 'Words that stand nowhere in this long document at all.')]))
        self.assertEqual((result['found'], result['answer'], len(model.requests)), (False, 'Not here.', 3))

    def test_unfinished_second_look_keeps_the_first_answer(self):
        result, model = self.ask_twice(careful('Not here.', found=False), 'broken', 'broken')
        self.assertEqual((result['found'], result['answer'], len(model.requests)), (False, 'Not here.', 4))
        result, _model = self.ask_twice(careful('Not here.', found=False), answer('A key.', [(1, SECRET)]), 'broken', 'broken')
        self.assertEqual((result['found'], result['answer']), (False, 'Not here.'))

    def test_unfinished_check_does_not_confirm(self):
        result, _model = self.ask_twice(careful('A key.', [(1, SECRET)], subject='Maria Nowak'), 'broken', 'broken')
        self.assertEqual((result['found'], result['answer']), (False, ''))

    def test_cancelled_second_look_stays_cancelled(self):
        chat = doc_chat.DocumentChat()
        first = json.loads(careful('Not here.', found=False))
        with mock.patch.object(chat, 'ask_about', side_effect=[first, doc_chat.CodedError('err_cancelled')]), self.assertRaises(doc_chat.CodedError):
            chat.careful_answer([], 'What?', [])

    def test_earlier_question_without_an_answer_is_not_left_empty(self):
        self.assertIn(f'Answer: {doc_chat.NO_ANSWER}', doc_chat.conversation([{'question': 'Who?', 'answer': ''}]))

    def test_follow_up_is_searched_by_its_full_meaning(self):
        source, fake = self.source('long.pdf', pdf_bytes(long_pages())), FakeSearch()
        plan = json.dumps({'question': 'Who keeps the key of the archive?', 'scope': 'one_topic'})
        self.ask(source, 'Who keeps it?', fake, [plan, careful('The bronze key.')], history=[{'question': 'What opens the archive?', 'answer': 'A key.'}])
        self.assertEqual(fake.ranked[0][0], 'Who keeps the key of the archive?')

    def test_broken_models_fall_back_to_words(self):
        source = self.source('long.pdf', pdf_bytes(long_pages()))
        plan = json.dumps({'question': 'Something else?', 'scope': 'one_topic'})
        result, model = self.ask(source, 'What opens the archive door?', FakeSearch(broken=True), [plan, json.dumps({'question': 'Something else?', 'scope': 'one_topic', 'terms': ['archive', 'bronze']}), answer(quotes=[(1, SECRET)])])
        self.assertIn(SECRET, ' '.join(seen_by(model).split()))
        self.assertIn('terms', shape_of(model.requests[1]))
        self.assertTrue(result['found'])

    def test_index_follows_the_life_of_a_file(self):
        source, fake = self.source('long.pdf', pdf_bytes(long_pages())), FakeSearch()
        plan = json.dumps({'question': 'Something else?', 'scope': 'one_topic'})

        def files():
            with closing(document_index.connect()) as db:
                return {row[0] for row in db.execute('SELECT file_id FROM vectors')}
        self.ask(source, 'archive', fake, [plan, careful('The bronze key.')])
        library_id = self.client.post('/api/library', json={'title': 'Books', 'file_ids': [source['file_id']]}).get_json()['data']['id']
        conversion_jobs.pop(source['file_id'])
        drop_old_indexes()
        self.assertIn(source['file_id'], files())
        self.client.delete(f'/api/library/{library_id}')
        self.assertNotIn(source['file_id'], files())

    def test_status_says_what_must_be_downloaded(self):
        status = self.client.get('/api/search/status').get_json()['data']
        self.assertEqual(status, {'ready': False, 'broken': False, 'progress': None, 'can_download': True, 'size': sum(details['size'] for details in search_models.MODELS.values())})


class ModelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder, self.models = Path(folder.name), SearchModels()
        self.models.init_app(mock.Mock(config={'DATA_FOLDER': folder.name}))

    def test_download_prepares_models_and_cleans_up(self):
        def fetch(address, target, details, on_progress, *_):
            target.write_text('{}')
            on_progress(details['size'] if details else 0)
            return True

        def convert(source, target):
            self.assertEqual({path.name for path in source.iterdir()}, set(search_models.SOURCE_FILES))
            (target / 'model.bin').write_bytes(b'weights')
        seen = []
        with mock.patch.object(model_files, 'fetch', fetch), mock.patch.object(self.models, 'convert', convert):
            self.assertFalse(self.models.ready())
            self.assertTrue(self.models.download(seen.append, lambda: False))
        self.assertTrue(self.models.ready())
        self.assertEqual((seen[-1], self.models.status()), (100, {'ready': True, 'broken': False, 'progress': None, 'size': 0}))
        self.assertEqual({path.name for path in (self.folder / 'models').iterdir()}, {self.models.path(name).name for name in search_models.MODELS})

    def test_failed_conversion_leaves_the_download(self):
        def fetch(address, target, *_):
            target.write_text('{}')
            return True
        with mock.patch.object(model_files, 'fetch', fetch), mock.patch.object(self.models, 'convert', side_effect=SearchModelError('no')):
            with self.assertRaises(SearchModelError):
                self.models.download(lambda _: None, lambda: False)
        self.assertFalse(self.models.ready())
        self.assertIsNone(self.models.progress)
        self.assertTrue((self.models.path('embed').with_name(f'{self.models.path("embed").name}.source') / 'model.safetensors').is_file())

    def test_cancelled_download_is_not_shown_as_running(self):
        cancelled, shown = threading.Event(), []

        def fetch(*_):
            shown.append(self.models.status()['progress'])
            cancelled.set()
            shown.append(self.models.status()['progress'])
            return False
        with mock.patch.object(model_files, 'fetch', fetch):
            self.assertFalse(self.models.download(lambda _: None, cancelled.is_set))
        self.assertEqual(shown, [0, None])

    def test_second_window_can_stop_the_download(self):
        started = threading.Event()

        def fetch(*args):
            started.set()
            stopped = args[4]
            while not stopped():
                threading.Event().wait(0.01)
            return False
        with mock.patch.object(model_files, 'fetch', fetch):
            results = []
            first = threading.Thread(target=lambda: results.append(self.models.download(lambda _: None, lambda: False)))
            first.start()
            started.wait(5)
            self.assertFalse(self.models.download(lambda _: None, lambda: True))
            first.join(5)
        self.assertEqual(results, [False])

    def test_small_graphics_card_gets_a_smaller_plan(self):
        for free, devices in ((8000, ['float16', 'int8_float16', 'int8']), (2500, ['int8_float16', 'int8']), (500, ['int8'])):
            with self.subTest(free=free), mock.patch.object(search_models, 'graphics_memory', return_value=[24000, free]):
                self.assertEqual([plan[1] for plan in SearchModels.plans()], devices)

    def test_program_that_does_not_start_is_reported(self):
        with mock.patch.object(search_models, 'graphics_memory', return_value=[0, 0]):
            with self.assertRaises(SearchModelError):
                self.models.vectors(['text'])
        self.assertIsNone(self.models.process)


    def start_with(self, *events):
        for name in search_models.MODELS:
            self.models.path(name).mkdir(parents=True, exist_ok=True)
            (self.models.path(name) / 'model.bin').write_bytes(b'weights')

        def opened(*_):
            self.models.lines = queue.Queue()
            for event in events:
                self.models.lines.put(json.dumps(event))
        with mock.patch.object(search_models, 'graphics_memory', return_value=[0, 0]), mock.patch.object(self.models, 'open', opened):
            with self.assertRaises(SearchModelError):
                self.models.vectors(['text'])

    def test_damaged_model_can_be_downloaded_again(self):
        self.start_with({'event': 'failed', 'model': 'rank', 'message': 'RuntimeError: invalid payload size'})
        self.assertEqual(self.models.status(), {'ready': False, 'broken': True, 'progress': None, 'size': search_models.MODELS['rank']['size']})

        def fetch(address, target, *_):
            target.write_text('{}')
            return True
        with mock.patch.object(model_files, 'fetch', fetch), mock.patch.object(self.models, 'convert', lambda _source, target: (target / 'model.bin').write_bytes(b'new')):
            self.assertTrue(self.models.download(lambda _: None, lambda: False))
        self.assertEqual(self.models.status(), {'ready': True, 'broken': False, 'progress': None, 'size': 0})
        self.assertEqual(((self.models.path('rank') / 'model.bin').read_bytes(), (self.models.path('embed') / 'model.bin').read_bytes()), (b'new', b'weights'))

    def test_lack_of_memory_is_not_a_damaged_model(self):
        self.start_with({'event': 'failed', 'model': 'rank', 'message': 'MemoryError: bad allocation'})
        self.assertTrue(self.models.ready())

    def test_program_names_the_damaged_model(self):
        for path in [self.models.path(name) for name in search_models.MODELS]:
            path.mkdir(parents=True)
            (path / 'model.bin').write_bytes(b'damaged')
        with mock.patch.object(search_models, 'graphics_memory', return_value=[0, 0]), self.assertRaises(SearchModelError):
            self.models.vectors(['text'])
        self.assertEqual(self.models.broken, {'embed'})

    def test_idle_cleanup_does_not_stop_a_program_in_use(self):
        process = mock.Mock(poll=lambda: None)
        self.models.process, self.models.used_at = process, -search_models.IDLE_SECONDS
        busy, done = threading.Event(), threading.Event()

        def work():
            with self.models.lock:
                busy.set()
                done.wait(5)
        worker = threading.Thread(target=work)
        worker.start()
        busy.wait(5)
        self.models.release_idle()
        done.set()
        worker.join()
        process.kill.assert_not_called()
        self.models.release_idle()
        process.kill.assert_called_once()


class FetchTest(unittest.TestCase):
    def fetch(self, body, have=b'', sha=None, status=206):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        target = Path(folder.name, 'model.bin')
        if have:
            target.with_name('model.bin.part').write_bytes(have)
        response = mock.MagicMock(status_code=status)
        response.__enter__.return_value = response
        response.iter_content.side_effect = lambda size: iter(lambda: stream.read(size), b'')
        stream = io.BytesIO(body)
        full = have + body if status == 206 else body
        details = {'size': len(full), 'sha256': sha or hashlib.sha256(full).hexdigest()}
        with mock.patch.object(model_files.requests, 'get', return_value=response) as get:
            done = model_files.fetch('https://example.test/model', target, details, lambda _: None, lambda: False, SearchModelError)
        return done, target, get

    def test_download_continues_where_it_stopped(self):
        _done, target, get = self.fetch(b'world', b'hello ')
        self.assertEqual((target.read_bytes(), get.call_args.kwargs['headers']), (b'hello world', {'Range': 'bytes=6-'}))

    def test_server_without_ranges_starts_again(self):
        _done, target, _get = self.fetch(b'hello world', b'hel', status=200)
        self.assertEqual(target.read_bytes(), b'hello world')

    def test_damaged_file_is_not_kept(self):
        with self.assertRaises(SearchModelError):
            self.fetch(b'hello', sha='0' * 64)


@unittest.skipUnless(os.environ.get('OMNICONV_SEARCH_MODELS'), 'needs the downloaded search models')
class RealModelTest(unittest.TestCase):
    def test_question_in_other_words_finds_its_answer(self):
        models = SearchModels()
        models.folder = Path(os.environ['OMNICONV_SEARCH_MODELS'])
        self.addCleanup(models.release)
        texts = ['Pracownikowi przysługuje przerwa wliczana do czasu pracy.', 'Stosunek pracy może ustać z końcem okresu wypowiedzenia.', 'Zamek zbudowano z czerwonej cegły.']
        question = 'Kiedy kończy się umowa po zwolnieniu z firmy?'
        meaning = models.vectors(texts).astype(float) @ models.question_vectors([question])[0].astype(float)
        self.assertEqual((int(meaning.argmax()), int(numpy.argmax(models.scores(question, texts)))), (1, 1))


if __name__ == '__main__':
    unittest.main()
