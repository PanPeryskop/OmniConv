import json
import re
import unittest
from unittest import mock

from app.services import doc_chat, file_table, lecture_note, study
from app.utils.exceptions import CodedError

BROKEN = 'nieczytelny'
QUOTE_RE = re.compile(r'Zdanie numer \d+ mówi o temacie \d+\.')


def lecture(count, broken=()):
    segments = [{
        'unit': number, 'page': None, 'time': number * 60,
        'text': f'Zdanie numer {number} mówi o temacie {number}. ' + (f'{BROKEN} ' if number in broken else '') + 'Dalej wykładowca tłumaczy szczegóły. ' * 28,
    } for number in range(count)]
    return {'kind': 'speech', 'name': 'wyklad.mp3', 'id': 'a', 'chapters': [], 'segments': segments}


def pages(count, about=lambda number: ''):
    segments = [{'unit': number, 'page': number, 'text': f'Zdanie numer {number} mówi o temacie {number}. {about(number)}' + 'Zwykła treść strony. ' * 110} for number in range(1, count + 1)]
    return {'kind': 'pdf', 'name': 'plik.pdf', 'id': 'b', 'chapters': [], 'segments': segments}


class Model:
    def __init__(self, answer, always_broken=False):
        self.answer, self.always_broken, self.asked = answer, always_broken, []

    def __call__(self, _writer, output, system, user, max_tokens, on_text):
        self.asked.append(user)
        if self.always_broken or BROKEN in user:
            return 'to nie jest JSON'
        return json.dumps(self.answer(output['json_schema']['name'], user), ensure_ascii=False)


class PartsCase(unittest.TestCase):
    room = 24000

    def use(self, model):
        for patch in (
            mock.patch.object(doc_chat.DocumentChat, 'request', lambda writer, *args: model(writer, *args)),
            mock.patch.object(doc_chat.DocumentChat, 'parallel', lambda _writer: 1),
            *(mock.patch.object(module, 'context_room', lambda: self.room) for module in (doc_chat, lecture_note, study, file_table)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        return model


def note_answer(name, user):
    if name == 'final':
        return {'title': 'Tytuł', 'summary': 'Skrót.'}
    return {'sections': [{'title': found, 'text': found, 'passages': [1]} for found in QUOTE_RE.findall(user)], 'stressed': [], 'terms': []}


class NotePartsTest(PartsCase):
    def titles(self, note):
        return [int(re.search(r'\d+', section['title'])[0]) for section in note['sections']]

    def test_one_bad_part_leaves_a_gap_and_the_rest_stays(self):
        self.use(Model(note_answer))
        note = lecture_note.LectureNote().write([lecture(40, broken={20})])
        titles = self.titles(note)
        self.assertGreaterEqual(len(titles), 36)
        self.assertNotIn(20, titles)
        self.assertEqual(len(note['lost']), 1)
        first, last = note['lost'][0]['places']
        self.assertLessEqual(first['time'], 1200)
        self.assertGreaterEqual(last['time'], 1200)
        for language, label in (('pl', 'Brakuje w notatce'), ('en', 'Missing from this note')):
            self.assertIn(label, lecture_note.as_markdown(note, language))

    def test_a_note_without_gaps_says_nothing(self):
        self.use(Model(note_answer))
        note = lecture_note.LectureNote().write([lecture(12)])
        self.assertEqual((len(self.titles(note)), note['lost']), (12, []))
        self.assertNotIn('Brakuje', lecture_note.as_markdown(note, 'pl'))

    def test_a_model_that_never_answers_well_is_not_asked_for_every_part(self):
        model = self.use(Model(note_answer, always_broken=True))
        with self.assertRaises(CodedError) as caught:
            lecture_note.LectureNote().write([lecture(120)])
        self.assertEqual(caught.exception.code, 'err_chat_failed')
        self.assertLessEqual(len(model.asked), 12)

    def test_a_missing_summary_does_not_lose_the_note(self):
        self.use(Model(lambda name, user: {} if name == 'final' else note_answer(name, user)))
        note = lecture_note.LectureNote().write([lecture(12)])
        self.assertEqual((len(note['sections']), note['title'], note['summary']), (12, 'wyklad', ''))

    def test_a_cancelled_note_stops(self):
        self.use(Model(note_answer))
        writer = lecture_note.LectureNote()
        writer.on_progress = lambda **_values: writer.cancel()
        with self.assertRaises(CodedError) as caught:
            writer.write([lecture(40)])
        self.assertEqual(caught.exception.code, 'err_cancelled')


def cell(value='', quote=''):
    return {'value': value, 'kind': 'text', 'unit': '', 'quote': quote or value, 'passage': 1}


def row_answer(_name, user):
    found = re.search(r'Termin zwrotu wynosi \d+ dni', user)
    return {'rows': [{'c1': cell('plik', 'Zwykła treść strony.'), 'c2': cell(found[0] if found else '')}]}


def list_answer(_name, user):
    return {'rows': [{'c1': cell(found)} for found in QUOTE_RE.findall(user)]}


class TablePartsTest(PartsCase):
    def fill(self, sources, columns, many, whole=False):
        return file_table.FileTable().build(sources, columns, many, lambda _done: None, whole)

    def test_a_long_file_says_how_much_was_read_and_can_be_read_whole(self):
        model = self.use(Model(row_answer))
        source = pages(100, lambda number: 'Termin zwrotu wynosi 14 dni. ' if number == 60 else '')
        found = self.fill([source], ['nazwa', 'termin'], False)[0]
        self.assertEqual((found['rows'][0][1]['value'], found['total'], found['unit']), ('', 100, 'pages'))
        self.assertLess(found['read'], 40)
        self.assertEqual((len(model.asked), found['lost']), (4, 0))
        found = self.fill([source], ['nazwa', 'termin'], False, whole=True)[0]
        self.assertEqual((found['rows'][0][1]['value'], found['read']), ('Termin zwrotu wynosi 14 dni', None))

    def test_nothing_is_said_when_every_cell_is_filled(self):
        model = self.use(Model(row_answer))
        found = self.fill([pages(100, lambda number: 'Termin zwrotu wynosi 14 dni. ' if number == 1 else '')], ['nazwa', 'termin'], False)[0]
        self.assertEqual((len(model.asked), found['read'], found['lost']), (1, None, 0))

    def test_a_very_long_list_says_how_much_was_read(self):
        self.use(Model(list_answer))
        source = pages(300)
        found = self.fill([source], ['zdanie'], True)[0]
        self.assertEqual((len(found['rows']), found['total']), (found['read'], 300))
        self.assertLess(found['read'], 300)
        found = self.fill([source], ['zdanie'], True, whole=True)[0]
        self.assertEqual((len(found['rows']), found['read']), (300, None))

    def test_one_bad_part_does_not_lose_the_rows_of_the_file(self):
        self.use(Model(list_answer))
        first, second = self.fill([pages(30, lambda number: f'{BROKEN} ' if number == 12 else ''), pages(3)], ['zdanie'], True)
        numbers = [int(re.search(r'\d+', row[0]['value'])[0]) for row in first['rows']]
        self.assertEqual(numbers, sorted(numbers))
        self.assertGreaterEqual(len(numbers), 28)
        self.assertEqual((first['lost'], first['problem'], len(second['rows'])), (1, None, 3))

    def test_an_answer_cut_in_the_middle_is_asked_in_smaller_parts(self):
        def short(name, user):
            return list_answer(name, user) if len(QUOTE_RE.findall(user)) <= 2 else ['cut']
        self.use(Model(short))
        found = self.fill([pages(12)], ['zdanie'], True)[0]
        self.assertEqual((len(found['rows']), found['lost']), (12, 0))

    def test_a_file_without_any_answer_is_a_problem_but_others_are_filled(self):
        self.use(Model(list_answer))
        first, second = self.fill([pages(20, lambda _number: f'{BROKEN} '), pages(3)], ['zdanie'], True)
        self.assertEqual((first['rows'], first['problem'], len(second['rows'])), ([], 'err_chat_failed', 3))


if __name__ == '__main__':
    unittest.main()
