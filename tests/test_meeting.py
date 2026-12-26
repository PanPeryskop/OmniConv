import json
import unittest
from unittest import mock

from app.services.finder import note_rows
from app.services.lecture_note import as_markdown
from app.services.live_lecture import live_lectures
from app.services.meeting_note import MeetingNote, checked_turns, grounded, with_labels
from app.services.speech import SpeechService
from tests.test_anki import FakeModel
from tests.test_live import LiveCase, sound

TALK = 'Rozmówcy: Ania wyśle ofertę do piątku. Ja: Zgoda, bierzemy wariant drugi za 1200 zł. A kto zamówi salę? Ja: Przygotuję umowę.'
CUES = [{'start': 2.0, 'end': 9.0, 'text': 'Ania wyśle ofertę do piątku.'}, {'start': 10.0, 'end': 16.0, 'text': 'Zgoda, bierzemy wariant drugi.'}]


def part(**lists):
    return json.dumps({'sections': [{'title': 'Oferta', 'text': '- Wariant drugi kosztuje 1200 zł', 'passages': [1]}], 'decisions': [], 'tasks': [], 'questions': [], **lists})


def said(text, quote, **more):
    return {'text': text, 'quote': quote, 'passage': 1, **more}


def final(**more):
    return json.dumps({'title': 'Oferta', 'summary': 'Wybrano wariant drugi.', 'outdated': [], 'repeated': [], 'answered': [], **more})


def material(text=TALK):
    return [{'kind': 'speech', 'name': 'Rozmowa.m4a', 'id': 'a', 'cues': [], 'chapters': [], 'segments': [{'unit': 1, 'page': None, 'time': 3, 'text': text, 'bold': []}]}]


class TurnsTest(unittest.TestCase):
    def test_turns_are_joined_cut_and_checked(self):
        self.assertEqual(checked_turns([[1, 2], [2.1, 3], [5, 5.1], [8, 99], 'x', [1], [True, 4]], 10), [[1.0, 3.0], [8.0, 10.0]])
        self.assertEqual(checked_turns('x', 10), [])

    def test_words_get_the_name_of_who_said_them(self):
        found = with_labels({'cues': CUES, 'language': 'pl'}, None, [[9.8, 16.0]], 20, 'pl')
        self.assertEqual([cue['text'] for cue in found['cues']], ['Rozmówcy: Ania wyśle ofertę do piątku.', 'Ja: Zgoda, bierzemy wariant drugi.'])
        self.assertNotIn('speaker', found['cues'][0])
        words = [{'start': 0, 'end': 4, 'text': 'Kto to zrobi? Zrobię to ja.', 'words': [[0, .5, ' Kto'], [.5, 1, ' to'], [1, 1.8, ' zrobi?'], [2, 2.6, ' Zrobię'], [2.6, 3, ' to'], [3, 3.5, ' ja.']]}]
        self.assertEqual([cue['text'] for cue in with_labels({'cues': CUES}, words, [[1.9, 4]], 4, 'en')['cues']], ['Others: Kto to zrobi?', 'Me: Zrobię to ja.'])
        self.assertEqual(with_labels({'cues': CUES}, None, [], 20, 'pl')['cues'], CUES)

    def test_a_person_must_be_named_in_the_talk(self):
        known = {'ania', 'wysle', 'oferte', 'do', 'piatku', 'piat', 'nowakowi', 'nowako'}
        self.assertEqual([grounded(text, known, {'ja'}, ('rozmówcy',)) for text in ('Ania', 'Anią', 'Tomek', 'Ja', 'Rozmówcy', '', 'do piątku', 'Nowak')], ['Ania', 'Anią', '', 'Ja', '', '', 'do piątku', 'Nowak'])


class MeetingNoteTest(unittest.TestCase):
    def write(self, *replies, text=TALK):
        with FakeModel(list(replies)):
            return MeetingNote(language='pl').write(material(text))

    def test_only_proven_things_are_kept(self):
        note = self.write(part(
            decisions=[said('Bierzemy wariant drugi za 1200 zł.', 'bierzemy wariant drugi za 1200 zł'), said('Spotkanie przeniesiono.', 'przenosimy spotkanie na środę'), said('Ania przygotuje ofertę', '')],
            tasks=[said('Wysłać ofertę', 'Ania wyśle ofertę do piątku.', who='Ania', due='do piątku'), said('Przygotować umowę', 'Przygotuję umowę.', who='Ja', due='do 15 maja')],
            questions=[said('Kto zamówi salę?', 'A kto zamówi salę?')]), final())
        self.assertEqual([item['text'] for item in note['decisions']], ['Bierzemy wariant drugi za 1200 zł.', 'Ania przygotuje ofertę'])
        self.assertEqual([item.get('unsure') for item in note['decisions']], [None, True])
        self.assertEqual([(item['who'], item['due']) for item in note['tasks']], [('Ania', 'do piątku'), ('Ja', '')])
        self.assertEqual((note['kind'], note['title'], note['questions'][0]['places'][0]['time']), ('meeting', 'Oferta', 3))
        text = as_markdown(note, 'pl')
        self.assertIn('## Zadania\n\n- **Ania**: Wysłać ofertę *(termin: do piątku; 0:03)*', text)
        self.assertLess(text.index('## Decyzje'), text.index('## Oferta'))
        self.assertIn('Ania Wysłać ofertę do piątku', '\n'.join(row for _place, row in note_rows(note)))

    def test_later_changes_and_repeats(self):
        lists = {'decisions': [said('Wariant drugi', 'bierzemy wariant drugi za 1200 zł')], 'tasks': [said('Wysłać ofertę', 'Ania wyśle ofertę do piątku.', who='Ania', due='')], 'questions': [said('Kto zamówi salę?', 'A kto zamówi salę?')]}
        note = self.write(part(**lists), final(outdated=[1], repeated=[2], answered=[3]))
        self.assertEqual((note['decisions'][0]['outdated'], note['tasks'], note['questions']), (True, [], []))
        self.assertIn('później zmienione', as_markdown(note, 'pl'))

    def test_the_lists_stay_when_the_summary_fails(self):
        note = self.write(part(decisions=[said('Wariant drugi', 'bierzemy wariant drugi za 1200 zł')]), *['zepsuta odpowiedź'] * 6)
        self.assertEqual((note['title'], len(note['decisions'])), ('Rozmowa', 1))


class CallTest(LiveCase):
    def test_a_call_ends_with_a_note_of_decisions(self):
        lecture_id = self.call('post', '/api/live', language='pl')['id']
        self.send(lecture_id, 0, sound(16))
        replies = [part(tasks=[said('Wysłać ofertę', 'Ania wyśle ofertę do piątku.', who='Ania', due='do piątku')]), final()]
        with FakeModel(replies) as model, mock.patch.object(SpeechService, 'transcribe', lambda *_args: {'language': 'pl', 'cues': CUES}):
            result = self.finish(lecture_id, title='Rozmowa', about='meeting', mine=[[9.8, 16]], ui_language='pl')['result']
        self.assertIsNone(result['problem'])
        note = self.call('get', f'/api/library/notes/{result["note_id"]}')
        self.assertEqual((note['body']['kind'], note['body']['tasks'][0]['who']), ('meeting', 'Ania'))
        self.assertIn('Ja: Zgoda', json.dumps(model.requests, ensure_ascii=False))
        self.assertFalse(live_lectures.list('local'))


if __name__ == '__main__':
    unittest.main()
