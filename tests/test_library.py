import io
import json
import os
import unittest
from unittest import mock

from docx import Document
from pptx import Presentation

from app.routes.api_common import conversion_jobs
from app.services import lecture_note, markdown_doc, office, speech
from app.services.anki_source import MEDIA_FORMATS, open_source
from app.services.lecture_note import follow_slides, lecture_blocks, likeness, places, unknown_numbers
from app.services.library import library
from tests import other_browser
from tests.test_anki import FACTS, AppCase, FakeModel
from tests.test_chat import answer

SAID = [
    'Dzień dobry, zaczynamy od budowy serca, które ma cztery jamy.',
    'Zastawka mitralna leży między lewym przedsionkiem a lewą komorą.',
    'To będzie na egzaminie, zastawka mitralna ma dwa płatki.',
    'Teraz ciśnienie tętnicze, skurczowe wynosi 120 milimetrów słupa rtęci.',
    'Nadciśnienie rozpoznajemy od 140 milimetrów słupa rtęci.',
]
SLIDES = ['Budowa serca: cztery jamy', 'Zastawka mitralna: lewy przedsionek, lewa komora, dwa płatki', 'Ciśnienie tętnicze skurczowe i nadciśnienie']


def cues(texts=SAID, length=40):
    return [{'start': index * length + 0.4, 'end': (index + 1) * length, 'text': text} for index, text in enumerate(texts)]


def source(kind, texts, **extra):
    segments = [{'unit': index + 1, 'page': None if kind == 'speech' else index + 1, 'text': text, **({'time': index * 40} if kind == 'speech' else {})} for index, text in enumerate(texts)]
    return {'kind': kind, 'name': f'{kind}.x', 'id': kind, 'chapters': [], 'segments': segments, **extra}


def part(title='Zastawki', text='**Zastawka mitralna** ma dwa płatki.', passages=(1, 2), stressed=(), terms=()):
    return json.dumps({
        'sections': [{'title': title, 'text': text, 'passages': list(passages)}],
        'stressed': [{'text': item, 'passages': [3]} for item in stressed], 'terms': [{'term': term, 'meaning': meaning} for term, meaning in terms],
    })


FINAL = json.dumps({'title': 'Budowa serca', 'summary': 'Serce ma cztery jamy.'})


class LibraryCase(AppCase):
    def call(self, method, url, status=200, **data):
        response = getattr(self.client, method)(url, json=data)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()['data'] if status == 200 else response.get_json()['error']['code']

    def collection(self, *files):
        ids = [self.source(name, data)['file_id'] for name, data in files or [('notes.txt', FACTS[0].encode())]]
        return self.call('post', '/api/library', title='Serce', file_ids=ids)

    def forget(self):
        for job in conversion_jobs.values():
            path = job.get('input_path', '')
            if path.startswith(str(self.folder / 'uploads')) and os.path.exists(path):
                os.remove(path)
        conversion_jobs.clear()


class CollectionTest(LibraryCase):
    def test_files_and_conversations_stay_after_a_restart(self):
        made = self.collection()
        with FakeModel([answer('Tak.', [(1, FACTS[0])])]):
            asked = self.client.post('/api/chat/ask', json={'library_id': made['id'], 'question': 'Pytanie?'}).get_json()['data']
            self.wait(f'/api/anki/jobs/{asked["job_id"]}')
        self.forget()
        opened = self.call('get', f'/api/library/{made["id"]}')
        self.assertEqual([file['filename'] for file in opened['files']], ['notes.txt'])
        self.assertEqual([talk['title'] for talk in opened['talks']], ['Pytanie?'])
        turns = self.call('get', f'/api/library/talks/{opened["talks"][0]["id"]}')['turns']
        self.assertEqual((turns[0]['status'], turns[0]['answer'], turns[0]['quotes'][0]['quote']), ('done', 'Tak.', FACTS[0]))
        with FakeModel([answer('Dalej.')]) as model:
            asked = self.client.post('/api/chat/ask', json={'library_id': made['id'], 'talk_id': asked['talk_id'], 'question': 'A dalej?'}).get_json()['data']
            self.assertEqual(self.wait(f'/api/anki/jobs/{asked["job_id"]}')['status'], 'completed')
        self.assertIn('Question: Pytanie?\nAnswer: Tak.', model.requests[0]['messages'][1]['content'])
        self.assertEqual(len(self.call('get', f'/api/library/talks/{asked["talk_id"]}')['turns']), 2)

    def test_a_failed_question_can_be_replaced(self):
        made = self.collection()
        with FakeModel(['nothing', 'nothing', answer('Tak.')]):
            first = self.client.post('/api/chat/ask', json={'library_id': made['id'], 'question': 'Pytanie?'}).get_json()['data']
            self.assertEqual(self.wait(f'/api/anki/jobs/{first["job_id"]}')['status'], 'failed')
            self.assertEqual(self.call('get', f'/api/library/talks/{first["talk_id"]}')['turns'][0]['error']['code'], 'err_chat_failed')
            again = self.client.post('/api/chat/ask', json={'library_id': made['id'], 'talk_id': first['talk_id'], 'question': 'Pytanie?', 'replace': first['turn_id']}).get_json()['data']
            self.wait(f'/api/anki/jobs/{again["job_id"]}')
        turns = self.call('get', f'/api/library/talks/{first["talk_id"]}')['turns']
        self.assertEqual([turn['status'] for turn in turns], ['done'])

    def test_an_interrupted_answer_is_shown_as_stopped(self):
        made = self.collection()
        talk = library.start_talk(made['id'], 'Pytanie?')
        library.add_turn(talk, {'id': 't', 'question': 'Pytanie?', 'answer': '', 'status': 'pending', 'job': 'gone'})
        self.assertEqual(self.call('get', f'/api/library/talks/{talk}')['turns'][0]['status'], 'stopped')

    def test_collections_change_and_disappear_with_their_files(self):
        made = self.collection(('a.txt', b'First text'), ('b.txt', b'Second text'))
        folder = self.folder / 'data' / 'library' / made['id']
        self.assertEqual(len(list(folder.iterdir())), 4)
        kept = made['files'][1]['file_id']
        changed = self.call('put', f'/api/library/{made["id"]}', title='Nowa nazwa', file_ids=[kept])
        self.assertEqual((changed['title'], [file['file_id'] for file in changed['files']]), ('Nowa nazwa', [kept]))
        self.assertEqual(len(list(folder.iterdir())), 2)
        self.assertEqual([(item['title'], item['files']) for item in self.call('get', '/api/library')['items'] if item['id'] == made['id']], [('Nowa nazwa', 1)])
        self.call('delete', f'/api/library/{made["id"]}')
        self.assertFalse(folder.exists())
        self.assertEqual(self.call('get', f'/api/library/{made["id"]}', 404), 'err_library_missing')

    def test_a_collection_belongs_to_one_browser(self):
        made = self.collection()
        talk = library.start_talk(made['id'], 'Pytanie?')
        self.client = other_browser(self.app)
        self.client.get('/api/jobs')
        for method, url in (('get', f'/api/library/{made["id"]}'), ('delete', f'/api/library/{made["id"]}'), ('get', f'/api/library/talks/{talk}'), ('delete', f'/api/library/talks/{talk}')):
            self.assertEqual(self.call(method, url, 404), 'err_library_missing')
        self.assertEqual(self.call('post', '/api/chat/ask', 404, library_id=made['id'], question='Pytanie?'), 'err_library_missing')
        self.assertEqual(self.call('post', '/api/library', 404, file_ids=[made['files'][0]['file_id']]), 'err_file_missing')
        self.assertEqual(self.call('get', '/api/library')['items'], [])

    def test_clearing_everything_removes_the_library(self):
        made = self.collection()
        self.client.delete('/api/data')
        self.assertEqual(self.call('get', '/api/library')['items'], [])
        self.assertFalse((self.folder / 'data' / 'library' / made['id']).exists())


class RecordingTest(LibraryCase):
    def recording(self, name='lecture.mp4'):
        with mock.patch('app.services.ffmpeg.probe', return_value={'audio': True, 'duration': 200.2}):
            return self.source(name, b'movie')

    def transcribe(self, file_id, **options):
        def compact(path, target, _stopped):
            with open(target, 'wb') as handle:
                handle.write(b'small sound')
            return target
        found = {'language': 'pl', 'duration': 200, 'cues': cues()}
        with mock.patch.object(speech.speech_models, 'usable', return_value='large-v3'), mock.patch.object(speech, 'compact_sound', compact), \
                mock.patch.object(speech.SpeechService, 'transcribe', return_value=found) as heard:
            result = self.run_job(f'/api/anki/sources/{file_id}/speech', options)
        return result['result']['source'], heard.call_args

    def test_a_recording_becomes_material_with_times(self):
        added = self.recording()
        self.assertEqual((added['status'], added['seconds']), ('needs_speech', 200))
        self.assertEqual(self.call('post', '/api/anki/generate', 400, file_ids=[added['file_id']]), 'err_anki_needs_speech')
        helper = self.source('slides.txt', 'Zastawka mitralna i przedsionek'.encode())
        made = self.call('post', '/api/library', title='x', file_ids=[added['file_id']])
        ready, called = self.transcribe(added['file_id'], language='pl', file_ids=[added['file_id'], helper['file_id']])
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(called.args[1], 'pl')
        self.assertIn('przedsionek', called.args[2])
        names = sorted(path.suffixes[0] for path in (self.folder / 'data' / 'library' / made['id']).iterdir())
        self.assertEqual(names, ['.m4a', '.m4a'])
        self.forget()
        sound = self.client.get(f'/api/anki/sources/{added["file_id"]}/sound', headers={'Range': 'bytes=0-4'})
        self.assertEqual((sound.status_code, sound.data), (206, b'small'))
        sound.close()
        place = self.call('get', f'/api/anki/sources/{added["file_id"]}/place?unit=2')
        self.assertIsInstance(place['time'], int)
        with FakeModel([answer('120.', [(1, SAID[3])])]):
            asked = self.client.post('/api/chat/ask', json={'library_id': made['id'], 'question': 'Ile?'}).get_json()['data']
            quote = self.wait(f'/api/anki/jobs/{asked["job_id"]}')['result']['quotes'][0]
        self.assertGreater(quote['time'], 0)

    def test_the_model_must_be_downloaded_first(self):
        file_id = self.recording('talk.mp3')['file_id']
        with mock.patch.object(speech.speech_models, 'usable', return_value=None):
            self.assertEqual(self.call('post', f'/api/anki/sources/{file_id}/speech', 400), 'err_speech_model_missing')
        text = self.source('a.txt', b'Some text')['file_id']
        self.assertEqual(self.call('post', f'/api/anki/sources/{text}/speech', 400), 'err_anki_format')

    def test_a_file_without_sound_is_explained(self):
        with mock.patch('app.services.ffmpeg.probe', return_value={'audio': False, 'duration': 10}):
            self.assertError(self.upload('silent.mp4', b'movie'), 'err_speech_no_audio')
        self.assertTrue({'mp3', 'mp4', 'm4a'} <= set(MEDIA_FORMATS))

    def test_subtitles_and_text(self):
        found = cues(['Pierwsze zdanie.', 'Drugie zdanie.'], 3)
        self.assertIn('2\n00:00:03,400 --> 00:00:06,000\nDrugie zdanie.', speech.as_srt(found))
        self.assertTrue(speech.as_vtt(found).startswith('WEBVTT\n\n00:00:00.400 --> '))
        self.assertEqual(speech.as_text(found), 'Pierwsze zdanie. Drugie zdanie.\n')
        self.assertEqual([block['start'] for block in speech.paragraphs(cues())], [index * 40 + 0.4 for index in range(5)])


class NoteTest(LibraryCase):
    def test_what_was_said_follows_the_slides(self):
        path = follow_slides(likeness(SAID, SLIDES))
        self.assertEqual(path, [0, 1, 1, 2, 2])
        blocks = lecture_blocks([source('speech', SAID), source('pdf', SLIDES)], 24000)
        self.assertEqual([(item['role'], item['unit']) for item in blocks[0]], [('slide', 1), ('said', 1), ('slide', 2), ('said', 2), ('said', 3), ('slide', 3), ('said', 4), ('said', 5)])

    def test_a_reading_on_another_subject_stays_apart(self):
        reading = ['The castle was built of brick.', 'The garden has old trees.']
        blocks = lecture_blocks([source('speech', SAID), source('pdf', reading)], 24000)
        self.assertEqual([{item['role'] for item in block} for block in blocks], [{'said'}, {'document'}])

    def test_long_lectures_are_split_and_keep_every_passage(self):
        said = [f'{text} Minuta {index}. ' * 12 for index in range(12) for text in SAID]
        slides = [f'{text} ' * 30 for text in SLIDES]
        sources = [source('speech', said), source('pdf', slides)]
        blocks = lecture_blocks(sources, 8000)
        self.assertGreater(len(blocks), 4)
        self.assertTrue(all(sum(len(item['text']) for item in block) <= 8000 for block in blocks))
        self.assertEqual({item['unit'] for block in blocks for item in block if item['role'] == 'said'}, set(range(1, 61)))
        self.assertEqual({item['unit'] for block in blocks for item in block if item['role'] == 'slide'}, {1, 2, 3})

    def test_numbers_and_places_are_checked(self):
        passages = [{'text': 'Norma to 120 i 1,5 mg', 'file': 'a', 'file_id': 'a', 'page': 2, 'unit': 2, 'chapter': ''}, {'text': 'x', 'file': 'b', 'file_id': 'b', 'page': None, 'unit': 1, 'chapter': '', 'time': 65}]
        self.assertEqual(unknown_numbers('Od 120 do 180, dawka 1.5 mg, 3 razy', passages), ['180'])
        self.assertEqual([place.get('time', place['page']) for place in places([2, 1, 9, 1], passages)], [65, 2])

    def test_a_note_is_written_kept_and_exported(self):
        made = self.collection(('slides.txt', SLIDES[1].encode()))
        with FakeModel([part(text='Płatki są dwa, ciśnienie 999.', passages=[1], terms=[('Płatek', 'Część zastawki')]), FINAL]):
            done = self.run_job(f'/api/library/{made["id"]}/notes', {})
        self.assertEqual(done['status'], 'completed', done)
        self.forget()
        note = self.call('get', f'/api/library/notes/{done["result"]["note_id"]}')
        self.assertEqual((note['title'], note['body']['sections'][0]['check'], note['body']['terms'][0]['term']), ('Budowa serca', ['999'], 'Płatek'))
        for file_format, start in (('md', b'# Budowa'), ('docx', b'PK'), ('pdf', b'%PDF')):
            url = self.call('post', f'/api/library/notes/{note["id"]}/export', format=file_format, ui_language='pl')['download_url']
            response = self.client.get(url)
            self.assertTrue(response.data.startswith(start), file_format)
            response.close()
        self.assertEqual(self.call('post', f'/api/library/notes/{note["id"]}/export', 400, format='exe'), 'err_anki_options')
        cards = self.call('post', f'/api/library/notes/{note["id"]}/source', ui_language='pl')
        self.assertEqual((cards['filename'], cards['status']), ('Budowa serca.md', 'ready'))
        self.call('delete', f'/api/library/notes/{note["id"]}')
        self.assertEqual(self.call('get', f'/api/library/{made["id"]}')['notes'], [])

    def test_the_text_of_a_note_has_its_places(self):
        note = {'title': 'T', 'summary': 'S', 'stressed': [{'text': 'Ważne', 'places': []}], 'terms': [], 'sections': [
            {'title': 'A', 'text': 'B', 'places': [{'file': 'a', 'time': 65}, {'file': 'b', 'page': 3}], 'check': []}]}
        text = lecture_note.as_markdown(note, 'pl')
        self.assertIn('## A\n\n*1:05, slajd/strona 3*\n\nB', text)
        self.assertIn('- Ważne', text)


class OfficeTest(LibraryCase):
    def test_slides_bring_their_speaker_notes(self):
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = 'Zastawki serca'
        slide.notes_slide.notes_text_frame.text = 'Pytam o to na egzaminie'
        output = io.BytesIO()
        deck.save(output)
        with mock.patch.object(office, 'engine_for', return_value=None):
            added = self.source('serce.pptx', output.getvalue())
        self.assertEqual(added['status'], 'ready')
        text = ' '.join(segment['text'] for segment in conversion_jobs[added['file_id']]['anki']['segments'])
        self.assertIn('Zastawki serca', text)
        self.assertIn('Pytam o to na egzaminie', text)

    def test_books_have_chapters(self):
        path = str(self.folder / 'book.epub')
        markdown_doc.write_epub('# Serce\n\nPompuje krew.\n\n# Płuca\n\nWymiana gazów.', path, 'Ciało')
        _, material = open_source(path, 'epub')
        self.assertEqual([chapter['title'] for chapter in material['chapters']], ['Serce', 'Płuca'])

    def test_damaged_files_are_explained(self):
        for name in ('broken.docx', 'broken.pptx', 'broken.epub'):
            response = self.upload(name, b'not really a file')
            self.assertEqual(response.status_code, 400)
            self.assertIn(response.get_json()['error']['code'], ('err_office_damaged', 'err_anki_damaged'))

    def test_a_document_without_word_keeps_its_text(self):
        path = str(self.folder / 'text.docx')
        document = Document()
        document.add_heading('Serce', 1)
        document.add_paragraph('Ma cztery jamy.')
        document.save(path)
        with mock.patch.object(office, 'engine_for', return_value=None):
            with open(path, 'rb') as handle:
                uploaded = self.client.post('/api/upload', data={'file': (handle, 'text.docx')}).get_json()['data']
            job = self.call('post', '/api/convert', file_id=uploaded['file_id'], output_format='pdf')
            done = self.wait(f'/api/status/{job["job_id"]}')
        self.assertEqual((done['status'], done['notes']), ('completed', [{'code': 'note_simple_layout', 'count': 1}]))


if __name__ == '__main__':
    unittest.main()
