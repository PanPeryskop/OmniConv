import io
import os
import threading
import time
import unittest
import wave
from unittest import mock

import numpy

from app.routes.api_common import conversion_jobs
from app.services import live_lecture
from app.services.lecture_note import LectureNote, as_markdown
from app.services.library import library
from app.services.live_lecture import live_lectures, settled
from app.services.llm import LLMService
from app.services.scheduler import scheduled_cleanup
from app.services.speech import SpeechError, SpeechService, speech_models
from tests import other_browser
from tests.test_anki import AppCase

FAKE_WORKER = '''
import json, sys
print(json.dumps({'event': 'loaded'}), flush=True)
sys.stdin.readline()
for line in sys.stdin:
    task = json.loads(line)
    begin, end = task['begin'], task['end']
    segments = [{'start': begin + 0.2, 'end': begin + 1.5, 'text': f'Zdanie {begin:.0f}.', 'silence': 0}, {'start': begin + 2, 'end': end, 'text': 'niedoko', 'silence': 0}]
    print(json.dumps({'event': 'heard', 'segments': segments, 'language': 'pl'}), flush=True)
'''
HEARD = {'language': 'pl', 'duration': 60.0, 'cues': [{'start': 2.0, 'end': 9.0, 'text': 'Entropia mierzy nieporządek układu.'}, {'start': 40.0, 'end': 50.0, 'text': 'To będzie na kolokwium.'}]}
DAY = 86400
NOTE = {'title': 'Entropia', 'summary': 'Krótko.', 'sections': [{'title': 'A', 'text': 'B', 'places': [], 'check': []}], 'stressed': [], 'terms': [], 'files': []}


def sound(seconds):
    return (numpy.sin(numpy.arange(int(seconds * 16000)) / 9) * 9000).astype(numpy.int16).tobytes()


class SettledTest(unittest.TestCase):
    def test_only_finished_sentences_are_kept(self):
        first, last = {'start': 1, 'end': 3, 'text': 'A.'}, {'start': 3.5, 'end': 5.8, 'text': 'nie'}
        self.assertEqual(settled([first, last], 0, 6), ([first], 'nie', 3.5))
        self.assertEqual(settled([first], 0, 6), ([first], '', 3))
        self.assertEqual(settled([first, last], 0, 26), ([first, last], '', 5.8))
        self.assertEqual(settled([], 0, 5), ([], '', 0))
        self.assertEqual(settled([], 0, 9), ([], '', 8))


class LiveCase(AppCase):
    def setUp(self):
        super().setUp()
        worker = self.folder / 'fake_live.py'
        worker.write_text(FAKE_WORKER, encoding='utf-8')
        for patch in (mock.patch.object(live_lecture, 'WORKER', worker), mock.patch.object(speech_models, 'usable', return_value='large-v3-turbo')):
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, method, url, status=200, **data):
        response = getattr(self.client, method)(url, json=data)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()['data'] if status == 200 else response.get_json()['error']

    def send(self, lecture_id, at, data):
        return self.client.post(f'/api/live/{lecture_id}/sound?at={at}', data=data).get_json()['data']['have']

    def finish(self, lecture_id, **data):
        return self.wait(f'/api/anki/jobs/{self.call("post", f"/api/live/{lecture_id}/finish", **data)["job_id"]}')


class LiveTest(LiveCase):
    def test_sound_sent_again_is_not_doubled_and_text_appears(self):
        lecture_id = self.call('post', '/api/live', language='pl')['id']
        data = sound(6)
        self.assertEqual(self.send(lecture_id, 0, data[:64000]), 64000)
        self.assertEqual(self.send(lecture_id, 0, data[:96000]), 96000)
        self.assertEqual(self.send(lecture_id, 128000, data[128000:]), 96000)
        self.assertEqual(self.send(lecture_id, 96000, data[96000:]), len(data))
        with open(live_lectures.sound(lecture_id), 'rb') as handle:
            self.assertEqual(handle.read(), data)
        end = time.time() + 15
        while time.time() < end and not (state := self.call('get', f'/api/live/{lecture_id}'))['cues']:
            time.sleep(0.1)
        self.assertEqual((state['cues'][0]['text'], state['draft'], state['state']), ('Zdanie 0.', 'niedoko', 'listening'))
        self.assertEqual(self.call('get', f'/api/live/{lecture_id}?since=50')['cues'], [])
        self.assertEqual(self.call('put', f'/api/live/{lecture_id}/marks', marks=[5, 5, 900, 'x', True])['marks'], [5.0])
        self.assertEqual(other_browser(self.app).get(f'/api/live/{lecture_id}').status_code, 404)
        self.assertEqual([item['id'] for item in self.call('get', '/api/live')['items']], [lecture_id])
        self.call('delete', f'/api/live/{lecture_id}')
        self.assertFalse(os.path.exists(live_lectures.sound(lecture_id)))

    def test_a_finished_lecture_is_in_the_library_with_a_note_and_marks(self):
        lecture_id = self.call('post', '/api/live')['id']
        self.send(lecture_id, 0, sound(60))
        self.call('put', f'/api/live/{lecture_id}/marks', marks=[45])
        with mock.patch.object(SpeechService, 'transcribe', return_value=HEARD), mock.patch.object(LLMService, 'model_status', return_value='ok'), mock.patch.object(LectureNote, 'summarize', return_value=dict(NOTE)):
            job = self.finish(lecture_id, title='Termodynamika / 3')
        self.assertEqual(job['status'], 'completed', job)
        opened = self.call('get', f'/api/library/{job["result"]["library_id"]}')
        self.assertEqual((opened['title'], opened['files'][0]['filename'], opened['files'][0]['status']), ('Termodynamika 3', 'Termodynamika 3.m4a', 'ready'))
        note = self.call('get', f'/api/library/notes/{job["result"]["note_id"]}')['body']
        self.assertEqual((note['marks'][0]['text'], note['marks'][0]['places'][0]['time']), ('To będzie na kolokwium.', 45))
        self.assertIn('## Zaznaczone przez Ciebie\n\n- *0:45* To będzie na kolokwium.', as_markdown(note, 'pl'))
        self.assertEqual(self.client.get(f'/api/anki/sources/{opened["files"][0]["file_id"]}/sound').status_code, 200)
        self.assertEqual(self.call('get', '/api/live')['items'], [])

    def test_finishing_twice_makes_one_lecture(self):
        lecture_id = self.call('post', '/api/live')['id']
        self.send(lecture_id, 0, sound(3))
        go = threading.Event()

        def slow(*_args):
            go.wait(20)
            return HEARD
        with mock.patch.object(SpeechService, 'transcribe', side_effect=slow):
            jobs = [self.call('post', f'/api/live/{lecture_id}/finish', note=False)['job_id'] for _ in range(2)]
            go.set()
            made = self.wait(f'/api/anki/jobs/{jobs[0]}')
        self.assertEqual(jobs[0], jobs[1])
        self.assertEqual(made['status'], 'completed', made)

    def test_the_sound_can_be_taken_without_any_text(self):
        lecture_id, data = self.call('post', '/api/live')['id'], sound(3)
        self.send(lecture_id, 0, data)
        response = self.client.get(f'/api/live/{lecture_id}/sound')
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response.headers['Content-Disposition'])
        with wave.open(io.BytesIO(response.data)) as made:
            self.assertEqual((made.getframerate(), made.getnchannels(), made.readframes(made.getnframes())), (16000, 1, data))
        self.assertEqual(other_browser(self.app).get(f'/api/live/{lecture_id}/sound').status_code, 404)
        self.call('delete', f'/api/live/{lecture_id}')

    def test_a_broken_model_is_not_loaded_again_and_again(self):
        (self.folder / 'fake_live.py').write_text('import sys\nsys.exit(1)\n', encoding='utf-8')
        lecture_id, data, begun = self.call('post', '/api/live', language='pl')['id'], sound(1), []
        plain = live_lecture.Listener

        def counted(*args):
            begun.append(args)
            return plain(*args)
        with mock.patch.object(live_lecture, 'Listener', counted):
            for number in range(8):
                live_lectures.listeners[lecture_id].thread.join(timeout=20)
                self.send(lecture_id, number * len(data), data)
        self.assertEqual(len(begun), live_lecture.MAX_FAILURES - 1)
        self.assertEqual(live_lectures.seconds(lecture_id), 8)
        self.call('delete', f'/api/live/{lecture_id}')

    def test_a_recording_in_use_is_removed_later(self):
        lecture_id = self.call('post', '/api/live', language='pl')['id']
        live_lectures.stop(lecture_id)
        with mock.patch.object(live_lecture, 'REMOVE_TRIES', 1), mock.patch.object(live_lecture.os, 'remove', side_effect=PermissionError):
            self.call('delete', f'/api/live/{lecture_id}')
        self.assertTrue(os.path.exists(live_lectures.sound(lecture_id)))
        live_lectures.init_app(self.app)
        self.assertFalse(os.path.exists(live_lectures.sound(lecture_id)))

    def test_nothing_is_lost_when_the_end_fails(self):
        lecture_id = self.call('post', '/api/live')['id']
        self.send(lecture_id, 0, sound(1))
        self.assertEqual(self.call('post', f'/api/live/{lecture_id}/finish', 400)['code'], 'err_live_short')
        self.send(lecture_id, 32000, sound(2))
        with mock.patch.object(SpeechService, 'transcribe', side_effect=SpeechError('x', code='err_speech_none')), mock.patch.object(live_lectures, 'stop', return_value=[]):
            self.assertEqual(self.finish(lecture_id, note=False)['error']['code'], 'err_speech_none')
        self.assertEqual(len(self.call('get', '/api/live')['items']), 1)
        with mock.patch.object(SpeechService, 'transcribe', side_effect=SpeechError('x')), mock.patch.object(live_lectures, 'stop', return_value=HEARD['cues']):
            job = self.finish(lecture_id, note=False)
        self.assertEqual((job['status'], job['result']['note_id']), ('completed', None))
        self.assertEqual(len(library.file_ids(job['result']['library_id'])), 1)


class LectureNoteTest(AppCase):
    def setUp(self):
        super().setUp()
        self.heard, self.read = [], []

        def transcribe(_service, path, language='auto', hint=''):
            self.heard.append((language, hint))
            return HEARD

        def write(_writer, sources):
            self.read.extend((source['name'], bool(source['segments'])) for source in sources)
            return dict(NOTE)
        for patch in (
            mock.patch.object(speech_models, 'usable', return_value='large-v3-turbo'), mock.patch.object(SpeechService, 'transcribe', transcribe),
            mock.patch.object(LLMService, 'model_status', return_value='ok'), mock.patch.object(LectureNote, 'summarize', write),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, name, data):
        response = self.client.post('/api/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['data']['file_id']

    def recording(self, name='Wykład 5.wav'):
        made = io.BytesIO()
        with wave.open(made, 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(sound(3))
        return self.send(name, made.getvalue())

    def start(self, *file_ids, **data):
        return self.client.post('/api/lecture-notes', json={'file_ids': file_ids, **data})

    def library_of(self, job):
        return self.client.get(f'/api/library/{job["result"]["library_id"]}').get_json()['data']

    def run_note(self, *file_ids, **data):
        return self.run_job('/api/lecture-notes', {'file_ids': file_ids, **data})

    def test_a_recording_with_slides_becomes_a_note_in_the_library(self):
        slides = self.send('Slajdy.md', 'Entropia Boltzmanna i entropia Shannona.'.encode())
        job = self.run_note(slides, self.recording(), language='pl')
        self.assertEqual(job['status'], 'completed', job)
        opened = self.library_of(job)
        self.assertEqual((opened['title'], [file['status'] for file in opened['files']]), ('Wykład 5', ['ready', 'ready']))
        self.assertEqual([note['id'] for note in opened['notes']], [job['result']['note_id']])
        self.assertEqual(self.read, [('Slajdy.md', True), ('Wykład 5.wav', True)])
        self.assertEqual(self.heard[0][0], 'pl')
        self.assertIn('Entropia', self.heard[0][1])
        self.assertEqual(self.client.get(f'/api/anki/sources/{opened["files"][1]["file_id"]}/sound').status_code, 200)

    def test_without_a_language_model_the_text_still_waits_in_the_library(self):
        with mock.patch.object(LLMService, 'model_status', return_value='llm_offline'):
            job = self.run_note(self.recording())
        self.assertEqual((job['status'], job['result']['note_id'], job['result']['problem']), ('completed', None, 'err_anki_llm_offline'))
        self.assertEqual(self.library_of(job)['files'][0]['status'], 'ready')

    def test_moments_marked_in_an_old_recording_are_in_every_note(self):
        slides, recording = self.send('Slajdy.md', b'Entropia.'), self.recording()
        marks = {recording: [45, 45, 'x', True, 9999, -1], slides: [1], 'none': [2]}
        with mock.patch.object(LLMService, 'model_status', return_value='llm_offline'):
            job = self.run_note(slides, recording, marks=marks)
        library_id = job['result']['library_id']
        self.assertEqual((job['status'], job['result']['note_id']), ('completed', None), job)
        heard = self.library_of(job)['files'][1]['file_id']
        conversion_jobs.clear()
        for _ in range(2):
            again = self.run_job(f'/api/library/{library_id}/notes', {})
            note = self.client.get(f'/api/library/notes/{again["result"]["note_id"]}').get_json()['data']['body']
            self.assertEqual([(item['text'], item['places'][0]['time'], item['places'][0]['file_id']) for item in note['marks']], [('To będzie na kolokwium.', 45, heard)])
        recording = self.recording()
        for odd in ([45], 'x', {recording: 'x'}, {recording: None}, {recording: [float('inf'), float('nan')]}):
            self.assertEqual(self.run_note(recording, marks=odd)['status'], 'completed')

    def test_a_recording_can_be_heard_before_the_note(self):
        recording, slides = self.recording(), self.send('Slajdy.md', b'Entropia.')
        url = f'/api/lecture-notes/sound/{recording}'
        whole, part = self.client.get(url), self.client.get(url, headers={'Range': 'bytes=0-9'})
        self.assertEqual((whole.status_code, whole.mimetype, part.status_code, part.data), (200, 'audio/mp4', 206, whole.data[:10]))
        made = conversion_jobs[recording]['sound_path']
        self.client.get(url)
        self.assertEqual(conversion_jobs[recording]['sound_path'], made)
        self.assertEqual(other_browser(self.app).get(url).status_code, 404)
        for wrong in (slides, 'none'):
            self.assertEqual(self.client.get(f'/api/lecture-notes/sound/{wrong}').status_code, 404)
        self.assertEqual(self.client.get(f'/api/lecture-notes/sound/{self.send("zły.wma", b"x" * 500)}').get_json()['error']['code'], 'err_speech_failed')

    def test_a_cancelled_note_leaves_nothing_behind(self):
        begun, go = threading.Event(), threading.Event()

        def slow(writer, _sources):
            begun.set()
            go.wait(20)
            writer.check_cancelled()
        before = self.client.get('/api/library').get_json()['data']['items']
        with mock.patch.object(LectureNote, 'write', slow):
            job_id = self.start(self.recording()).get_json()['data']['job_id']
            self.assertTrue(begun.wait(20))
            self.client.post(f'/api/cancel/{job_id}')
            go.set()
            self.assertEqual(self.wait(f'/api/anki/jobs/{job_id}')['status'], 'cancelled')
        end = time.time() + 10
        while time.time() < end and self.client.get('/api/library').get_json()['data']['items'] != before:
            time.sleep(0.05)
        self.assertEqual(self.client.get('/api/library').get_json()['data']['items'], before)

    def test_wrong_files_are_refused_at_once(self):
        self.assertError(self.start(), 'err_anki_no_material')
        self.assertError(self.start('none'), 'err_file_missing', 404)
        self.assertError(self.start(self.send('pusty.md', b' ')), 'err_anki_empty')
        recording = self.recording()
        self.assertEqual(other_browser(self.app).post('/api/lecture-notes', json={'file_ids': [recording]}).status_code, 404)
        with mock.patch.object(speech_models, 'usable', return_value=None):
            self.assertError(self.start(recording), 'err_speech_model_missing')

    def test_recordings_waiting_for_their_turn_are_not_deleted(self):
        first, second = self.recording('Część 1.wav'), self.recording('Część 2.wav')
        seen = []

        def listen(_service, path, *_rest):
            if not seen:
                for file_id in (first, second):
                    conversion_jobs[file_id]['created_at'] -= DAY
                    os.utime(conversion_jobs[file_id]['input_path'], (time.time() - DAY,) * 2)
                with self.app.app_context():
                    scheduled_cleanup(self.app)
            seen.append(os.path.isfile(path))
            return {'language': 'pl', 'cues': [{'start': 0.0, 'end': 2.0, 'text': 'Entropia rośnie.'}]}
        with mock.patch.object(SpeechService, 'transcribe', listen):
            job = self.run_note(first, second)
        self.assertEqual((job['status'], seen), ('completed', [True, True]), job)

    def test_one_silent_recording_does_not_end_the_whole_note(self):
        silent, good = self.recording('Cisza.wav'), self.recording('Wykład.wav')
        quiet = conversion_jobs[silent]['input_path']

        def listen(_service, path, *_rest):
            if path == quiet:
                raise SpeechError('No speech was found', code='err_speech_none')
            return {'language': 'pl', 'cues': [{'start': 0.0, 'end': 2.0, 'text': 'Entropia rośnie.'}]}
        with mock.patch.object(SpeechService, 'transcribe', listen):
            job = self.run_note(silent, good)
            self.assertEqual((job['status'], job['result']['skipped']), ('completed', ['Cisza.wav']), job)
            self.assertEqual([file['filename'] for file in self.library_of(job)['files']], ['Wykład.wav'])
            self.assertEqual(self.run_note(silent)['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
