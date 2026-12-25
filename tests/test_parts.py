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


if __name__ == '__main__':
    unittest.main()
