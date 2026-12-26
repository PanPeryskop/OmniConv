import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock

import cv2
import pymupdf
import numpy

from app.routes.api_common import conversion_jobs
from app.services import ffmpeg, read_aloud, scan_photo, silence, slides_video, speakers, subtitles, unbend
from app.services.settings import settings
from app.services.sound_models import SOUND_PACKS
from app.services.speech import SpeechService, as_srt, invented, readable, speech_models
from app.workers.speech import is_quiet, loudness, other_language
from app.services.speech_convert import SpeechConverter
from app.services.step_jobs import night_start, step_jobs
from app.services.worker import WorkerFailed, run_worker
from app.services.steps import Context, Item, checked_steps, expected_types, run_steps
from app.services.steps.core import STEPS, register
from app.utils.client import LOCAL_OWNER
from app.utils.exceptions import CodedError
from tests import other_browser
from tests.test_anki import FACTS, AppCase, FakeModel, pdf_bytes, png_bytes

WORDS = [
    {'start': 0.0, 'end': 4.0, 'text': '', 'words': [[0.0, 1.0, ' Czym'], [1.0, 2.0, ' jest'], [2.0, 3.0, ' entropia?'], [3.4, 4.0, ' Miarą']]},
    {'start': 4.0, 'end': 7.0, 'text': '', 'words': [[4.0, 5.0, ' nieporządku'], [5.0, 6.0, ' w'], [6.0, 7.0, ' układzie.']]},
]
HEARD = {'language': 'pl', 'duration': 7.0, 'cues': [{'start': 0.0, 'end': 3.0, 'text': 'Czym jest entropia?'}, {'start': 3.4, 'end': 7.0, 'text': 'Miarą nieporządku w układzie.'}]}


def film(path, seconds=8, sound=True):
    tone = ['-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}'] if sound else []
    ffmpeg.run(['-f', 'lavfi', '-i', f'color=white:s=320x180:r=25:d={seconds}', *tone, '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-shortest', str(path)])
    return path


def paper_photo(path):
    page = numpy.full((1400, 1000, 3), 255, numpy.uint8)
    for row in range(200, 1200, 60):
        cv2.putText(page, 'Umowa najmu lokalu 1850', (90, row), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 3)
    corners = numpy.float32([[150, 120], [1010, 200], [1080, 1480], [90, 1400]])
    matrix = cv2.getPerspectiveTransform(numpy.float32([[0, 0], [1000, 0], [1000, 1400], [0, 1400]]), corners)
    desk = numpy.full((1600, 1200, 3), (60, 80, 110), numpy.uint8)
    mask = cv2.warpPerspective(numpy.full((1400, 1000), 255, numpy.uint8), matrix, (1200, 1600))
    photo = numpy.where(mask[:, :, None] > 127, cv2.warpPerspective(page, matrix, (1200, 1600)), desk).astype(numpy.float32)
    photo *= numpy.linspace(1, 0.55, 1200)[None, :, None]
    cv2.imwrite(str(path), photo.astype(numpy.uint8))
    return corners


class StepsCase(AppCase):
    def upload(self, name, data):
        response = self.client.post('/api/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()['data']['file_id']

    def call(self, method, url, status=200, **data):
        response = getattr(self.client, method)(url, json=data)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()['data'] if status == 200 else response.get_json()['error']

    def finished(self, job_id, wanted='completed'):
        end = time.time() + 60
        while time.time() < end:
            state = self.client.get(f'/api/status/{job_id}').get_json()['data']
            if state['status'] != 'processing':
                self.assertEqual(state['status'], wanted, state)
                return state
            time.sleep(0.05)
        self.fail('The job did not finish')

    def assert_no_work_left(self):
        end = time.time() + 10
        while os.listdir(step_jobs.folder) and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(os.listdir(step_jobs.folder), [])

    def context(self, language='pl'):
        folder = self.folder / 'work'
        folder.mkdir(exist_ok=True)
        return Context(str(folder), language)


class OrderTest(unittest.TestCase):
    def test_types_are_followed_through_all_steps(self):
        steps = checked_steps([{'id': 'silence'}, {'id': 'transcript', 'options': {'format': 'md'}}, {'id': 'note'}, {'id': 'cards'}])
        self.assertEqual(expected_types(steps, ['mp4']), ({'md'}, {'docx', 'apkg'}))
        with self.assertRaises(CodedError) as failed:
            expected_types(checked_steps([{'id': 'merge'}, {'id': 'silence'}]), ['pdf'])
        self.assertEqual((failed.exception.code, failed.exception.details['number'], failed.exception.details['files']), ('err_steps_order', 2, 'PDF'))

    def test_wrong_options_fall_back_to_defaults(self):
        step = checked_steps([{'id': 'scan', 'options': {'look': 'pink', 'ocr': 'yes', 'join': False, 'extra': 1}}])[0]
        self.assertEqual(step['options'], {'look': 'color', 'unbend': False, 'ocr': True, 'join': False})
        for wrong in (None, [], [{'id': 'boom'}], ['scan']):
            with self.assertRaises(CodedError):
                checked_steps(wrong)

    def test_two_steps_cannot_share_a_name(self):
        before = dict(STEPS)
        with self.assertRaises(ValueError):
            register(STEPS['silence'])
        self.assertEqual(STEPS, before)

    def test_night_starts_at_once_during_the_night(self):
        self.assertEqual(night_start(datetime(2026, 12, 22, 15, 0), 23), datetime(2026, 12, 22, 23, 0).timestamp())
        for now in (datetime(2026, 12, 22, 23, 30), datetime(2026, 12, 23, 2, 0)):
            self.assertEqual(night_start(now, 23), now.timestamp())
        self.assertEqual(night_start(datetime(2026, 12, 23, 6, 30), 23), datetime(2026, 12, 23, 23, 0).timestamp())


class RunTest(StepsCase):
    def test_a_photo_becomes_a_straight_scan(self):
        paper_photo(self.folder / 'photo.jpg')
        file_id = self.upload('kartka.jpg', (self.folder / 'photo.jpg').read_bytes())
        steps = [{'id': 'scan', 'options': {'ocr': False, 'look': 'gray'}}, {'id': 'compress'}]
        self.assertEqual(self.call('post', '/api/steps/check', steps=steps, file_ids=[file_id])['results'], ['pdf'])
        job = self.call('post', '/api/steps/run', steps=steps, file_ids=[file_id], ui_language='pl')
        state = self.finished(job['job_id'])
        self.assertEqual(state['result_names'], ['kartka_mniejszy.pdf'])
        listed = next(item for item in self.client.get('/api/jobs').get_json()['data']['jobs'] if item['id'] == job['job_id'])
        self.assertEqual((listed['kind'], listed['dst'], listed['file_available']), ('steps', 'many:2', True))
        with pymupdf.open(stream=self.client.get(f'/api/download/{job["job_id"]}').data) as doc:
            self.assertEqual(doc.page_count, 1)
            self.assertAlmostEqual(doc[0].rect.height / doc[0].rect.width, 1.41, delta=0.06)
        self.assert_no_work_left()

    def test_a_recipe_converts_tables_notebooks_and_old_texts(self):
        notebook = b'{"nbformat": 4, "metadata": {}, "cells": [{"cell_type": "markdown", "source": "# Zeszyt"}]}'
        ids = [self.upload(name, data) for name, data in (('dane.csv', b'a;b\n1;2\n'), ('zeszyt.ipynb', notebook), ('list.rtf', b'{\\rtf1 Tekst}'))]
        steps = [{'id': 'convert', 'options': {'format': 'md'}}]
        self.assertEqual(self.call('post', '/api/steps/check', steps=steps, file_ids=ids)['results'], ['md'])
        state = self.finished(self.call('post', '/api/steps/run', steps=steps, file_ids=ids)['job_id'])
        self.assertEqual(sorted(state['result_names']), ['dane.md', 'list.md', 'zeszyt.md'])

    def test_two_results_come_in_one_archive(self):
        ids = [self.upload(f'{name}.png', png_bytes(name)) for name in ('raz', 'dwa')]
        job = self.call('post', '/api/steps/run', steps=[{'id': 'convert', 'options': {'format': 'jpg'}}], file_ids=ids)
        self.assertEqual(self.finished(job['job_id'])['result_names'], ['raz.jpg', 'dwa.jpg'])
        with zipfile.ZipFile(io.BytesIO(self.client.get(f'/api/download/{job["job_id"]}').data)) as archive:
            self.assertEqual(archive.namelist(), ['raz.jpg', 'dwa.jpg'])

    def test_problems_are_told_before_the_start(self):
        file_id = self.upload('a.pdf', pdf_bytes(['Text']))
        error = self.call('post', '/api/steps/run', 400, steps=[{'id': 'silence'}], file_ids=[file_id])
        self.assertEqual((error['code'], error['details']['step']), ('err_steps_order', 'silence'))
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=[{'id': 'merge'}], file_ids=[])['code'], 'err_no_file')
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=[{'id': 'convert_fully'}], file_ids=[file_id])['code'], 'err_steps_unknown')
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=[{'id': 'listen'}], file_ids=[file_id])['code'], 'err_voice_model_missing')
        self.assertEqual(other_browser(self.app).post('/api/steps/run', json={'steps': [{'id': 'merge'}], 'file_ids': [file_id]}).status_code, 404)

    def test_a_night_job_waits_survives_a_restart_and_can_be_cancelled(self):
        file_id = self.upload('noc.png', png_bytes('noc'))
        hour = (datetime.now().hour + 2) % 24
        settings.update(night_hour=hour)
        self.addCleanup(settings.update, night_hour=23)
        jobs = [self.call('post', '/api/convert', file_id=file_id, output_format='jpg', options={'quality': 50}, tonight=True) for _ in range(2)]
        waiting = self.client.get(f'/api/status/{jobs[0]["job_id"]}').get_json()['data']
        self.assertGreater(waiting['starts_at'], time.time() + 1800)
        self.call('post', f'/api/cancel/{jobs[1]["job_id"]}')
        self.finished(jobs[1]['job_id'], 'cancelled')
        old = conversion_jobs.pop(jobs[0]['job_id'])
        step_jobs.query('UPDATE night_jobs SET starts_at = ?', time.time() + 0.3)
        step_jobs.init_app(self.app)
        state = self.finished(jobs[0]['job_id'])
        self.assertEqual(state['result_names'], ['noc.jpg'])
        with mock.patch.object(step_jobs, 'forget'):
            old['cancel_requested'] = True
            time.sleep(1.2)
        self.assertEqual(step_jobs.query('SELECT * FROM night_jobs'), [])


class TakenOverTest(StepsCase):
    def test_a_night_job_of_another_device_moves_with_its_data(self):
        settings.update(night_hour=(datetime.now().hour + 2) % 24)
        self.addCleanup(settings.update, night_hour=23)
        phone, here = other_browser(self.app), self.client
        self.client = phone
        file_id = self.upload('noc.png', png_bytes('noc'))
        job_id = self.call('post', '/api/convert', file_id=file_id, output_format='jpg', tonight=True)['job_id']
        recipe = self.call('post', '/api/recipes', title='Z telefonu', steps=[{'id': 'scan'}])['id']
        self.client = here
        self.call('post', '/api/settings/adopt')
        self.assertIn(recipe, [item['id'] for item in self.client.get('/api/steps').get_json()['data']['recipes']])
        self.assertEqual({row['owner'] for row in step_jobs.query('SELECT owner FROM night_jobs')}, {LOCAL_OWNER})
        self.call('post', f'/api/cancel/{job_id}')
        self.finished(job_id, 'cancelled')

    def test_clearing_everything_drops_waiting_work(self):
        settings.update(night_hour=(datetime.now().hour + 2) % 24)
        self.addCleanup(settings.update, night_hour=23)
        file_id = self.upload('noc.png', png_bytes('noc'))
        self.call('post', '/api/convert', file_id=file_id, output_format='jpg', tonight=True)
        self.assertEqual(self.client.delete('/api/data').status_code, 200)
        end = time.time() + 10
        while time.time() < end and (step_jobs.query('SELECT id FROM night_jobs') or os.listdir(step_jobs.folder)):
            time.sleep(0.1)
        self.assertEqual((step_jobs.query('SELECT id FROM night_jobs'), os.listdir(step_jobs.folder)), ([], []))


class RecipeTest(StepsCase):
    def test_recipes_are_kept_for_their_owner(self):
        steps = [{'id': 'scan'}, {'id': 'listen'}]
        made = self.call('post', '/api/recipes', title='Kartka do słuchania', steps=steps)
        self.call('post', '/api/recipes', title='Nowa nazwa', steps=steps[:1], id=made['id'])
        listed = self.client.get('/api/steps').get_json()['data']
        self.assertEqual([(item['title'], len(item['steps'])) for item in listed['recipes']], [('Nowa nazwa', 1)])
        self.assertNotIn('convert_fully', [step['id'] for step in listed['steps']])
        self.assertEqual(other_browser(self.app).get('/api/steps').get_json()['data']['recipes'], [])
        self.assertEqual(self.call('post', '/api/recipes', 400, title=' ', steps=steps)['code'], 'err_recipe_title')
        self.assertEqual(self.call('delete', f'/api/recipes/{made["id"]}')['recipes'], [])

    def test_a_wish_becomes_steps_and_a_wrong_plan_is_corrected(self):
        def reply(*steps, missing=''):
            return json.dumps({'not_covered': missing, 'steps': [{'id': name, 'options': [{'name': key, 'value': value} for key, value in options.items()]} for name, options in steps]})
        file_id = self.upload('a.png', png_bytes('a'))
        with FakeModel([reply(('listen', {})), reply(('scan', {'join': 'false', 'look': 'bw'}), ('listen', {'voice': 'man'}))]) as model:
            job = self.call('post', '/api/steps/plan', wish='Zeskanuj i przeczytaj na głos', file_ids=[file_id])
            result = self.wait(f'/api/anki/jobs/{job["job_id"]}')['result']
            self.assertIn('step 1 (listen) got files of type PNG', model.requests[1]['messages'][1]['content'])
        self.assertEqual([(step['id'], step['options'].get('join'), step['options'].get('look'), step['options'].get('voice')) for step in result['steps']], [('scan', False, 'bw', None), ('listen', None, None, 'man')])
        self.assertEqual(self.call('post', '/api/steps/plan', 400, wish='')['code'], 'err_plan_empty')


class SoundTest(StepsCase):
    def test_pauses_are_cut_and_the_picture_stays_with_the_sound(self):
        path = film(self.folder / 'film.mp4')
        with mock.patch.object(Context, 'worker', return_value={'parts': [[1.0, 2.0], [2.4, 3.0], [6.0, 7.0]]}):
            made = run_steps(checked_steps([{'id': 'silence'}]), [Item(str(path), 'film.mp4')], self.context())[0]
        self.assertEqual(made.name, 'film_bez_ciszy.mp4')
        kept = ffmpeg.durations(made.path)
        self.assertAlmostEqual(kept[0], 4.2, delta=0.15)
        self.assertAlmostEqual(kept[0], kept[1], delta=0.06)

    def test_parts_close_together_are_joined(self):
        self.assertEqual(silence.kept_parts([(1, 2), (2.4, 3), (6, 7)], 10, 0.6), [[0.7, 3.3], [5.7, 7.3]])
        self.assertEqual(silence.in_frames([[0, 0.5], [0.5, 1]], 10, 1), [[0, 10]])

    def test_a_film_can_be_cut_in_thousands_of_places(self):
        path, rule = film(self.folder / 'long.mp4', 400), self.folder / 'rule.txt'
        frames = [[start, start + 1] for start in range(0, 10000, 1)][::2] + [[number, number + 1] for number in range(10000, 40000, 2)]
        rule.write_text(f"select='{silence.frame_rule(frames)}',setpts=N/25/TB", encoding='ascii')
        made = self.folder / 'cut.mp4'
        self.assertTrue(ffmpeg.run(['-i', str(path), silence.filter_file_option(), str(rule), '-an', '-fps_mode', 'passthrough', '-preset', 'ultrafast', str(made)]))
        self.assertAlmostEqual(ffmpeg.probe(str(made))['duration'], 200, delta=0.2)

    def test_words_get_their_speaker(self):
        cues = speakers.cues_with_speakers(WORDS, [[0, 3.1, 1], [3.3, 7, 0]])
        names = speakers.names_for(cues, 'Anna', 'pl')
        self.assertEqual(speakers.as_text(cues, names), 'Anna: Czym jest entropia?\n\nOsoba 2: Miarą nieporządku w układzie.\n')
        self.assertIn('Osoba 2: Miarą', speakers.as_srt(cues, names))

    def test_transcript_with_speakers(self):
        path = film(self.folder / 'rozmowa.mp4')

        def heard(service, *_args):
            service.segments = WORDS
            return HEARD
        with mock.patch.object(SpeechService, 'transcribe', heard), mock.patch.object(SOUND_PACKS['speakers'], 'file', return_value='x'), mock.patch.object(Context, 'worker', return_value={'turns': [[0, 3.1, 0], [3.3, 7, 1]]}):
            context = self.context('en')
            made = run_steps(checked_steps([{'id': 'transcript', 'options': {'people': True, 'format': 'txt'}}]), [Item(str(path), 'rozmowa.mp4')], context)[0]
        self.assertEqual(Path(made.path).read_text(encoding='utf-8'), 'Person 1: Czym jest entropia?\n\nPerson 2: Miarą nieporządku w układzie.\n')
        self.assertIn({'code': 'note_speakers', 'count': 2}, context.notes)

    def test_another_language_than_the_chosen_one_is_told(self):
        path = film(self.folder / 'rozmowa.mp4')
        with mock.patch.object(SpeechService, 'transcribe', return_value={**HEARD, 'other': 'en'}):
            context = self.context('pl')
            run_steps(checked_steps([{'id': 'transcript', 'options': {'language': 'pl'}}]), [Item(str(path), 'rozmowa.mp4')], context)
            converter = SpeechConverter()
            converter.convert(str(path), str(self.folder / 'rozmowa.txt'), 'txt', {'speech_language': 'pl'})
        expected = {'code': 'note_other_language', 'count': 1, 'chosen': 'pl', 'heard': 'en'}
        self.assertEqual((context.notes, converter.notes), ([{**expected, 'file': 'rozmowa.mp4'}], [expected]))

    def test_only_a_sure_other_language_counts(self):
        for heard, sure, expected in (('en', 0.98, 'en'), ('en', 0.6, None), ('pl', 0.99, None)):
            model = mock.Mock()
            model.detect_language.return_value = (heard, sure, [])
            with self.subTest(heard=heard, sure=sure):
                self.assertEqual(other_language(model, None, 'pl'), expected)

    def test_subtitles_are_translated_and_put_into_the_film(self):
        path = film(self.folder / 'wyklad.mp4')
        replies = [json.dumps({'lines': [{'number': 1, 'text': 'What is entropy?'}]}), json.dumps({'lines': [{'number': 2, 'text': 'A measure of disorder.'}]})]
        with FakeModel(replies), mock.patch.object(SpeechService, 'transcribe', return_value=HEARD):
            made = run_steps(checked_steps([{'id': 'subtitles', 'options': {'target': 'en', 'form': 'track'}}]), [Item(str(path), 'wyklad.mp4')], self.context())[0]
        self.assertEqual(made.name, 'wyklad_napisy.mp4')
        self.assertEqual([track['codec'] for track in ffmpeg.probe(made.path)['subtitles']], ['mov_text'])
        with FakeModel([]):
            cues, missed = subtitles.SubtitleTranslator().translate(HEARD['cues'], 'en')
        self.assertEqual((missed, cues[0]['text']), (2, 'Czym jest entropia?'))

    def burned_area(self, size, turned=False):
        path, made = self.folder / 'plain.mp4', self.folder / 'burned.mp4'
        ffmpeg.run(['-f', 'lavfi', '-i', f'color=c=0x204060:s={size}:r=5:d=1', '-pix_fmt', 'yuv420p', str(path)])
        if turned:
            path, flat = self.folder / 'turned.mp4', path
            ffmpeg.run(['-display_rotation', '90', '-i', str(flat), '-c', 'copy', str(path)])
        words = 'Konstantynopolitańczykowianeczka przyszła wczoraj na uczelnię i powiedziała coś ważnego'
        srt = subtitles.write_srt([{'start': 0, 'end': 1, 'text': words}], str(self.folder / 'burned.srt'))
        subtitles.burn(str(path), srt, str(made), ['-c:v', 'libx264'], 1, lambda _share: None, lambda: False)
        film = cv2.VideoCapture(str(made))
        frame = film.read()[1]
        film.release()
        rows, columns = numpy.nonzero(frame.min(axis=2) > 200)
        height, width = frame.shape[:2]
        return width > height, columns.min() / width, columns.max() / width, (rows.max() - rows.min()) / height

    def test_burned_subtitles_fit_a_vertical_film(self):
        for size, turned in (('720x1280', False), ('1280x720', True), ('720x900', False)):
            with self.subTest(size=size, turned=turned):
                wide, left, right, share = self.burned_area(size, turned)
                self.assertFalse(wide)
                self.assertGreater(left, 0.02)
                self.assertLess(right, 0.98)
                self.assertLess(share, 0.19)

    def test_burned_subtitles_keep_their_size_in_a_wide_film(self):
        path = self.folder / 'wide.mp4'
        ffmpeg.run(['-f', 'lavfi', '-i', 'color=c=0x204060:s=1280x720:r=5:d=1', '-pix_fmt', 'yuv420p', str(path)])
        self.assertIn('FontSize=16.00,', subtitles.style(str(path)))
        self.assertIn('FontSize=16.00,', subtitles.style(str(self.folder / 'missing.mp4')))

    def test_burned_subtitles_change_the_picture(self):
        context = self.context()
        context.folder = str(self.folder / "O'Neil, [a]; b")
        os.makedirs(context.folder)
        path = film(self.folder / "it's.mp4")
        with mock.patch.object(SpeechService, 'transcribe', return_value=HEARD):
            made = run_steps(checked_steps([{'id': 'subtitles'}]), [Item(str(path), "it's.mp4")], context)[0]
        shot = self.folder / 'shot.png'
        ffmpeg.run(['-ss', '1', '-i', made.path, '-frames:v', '1', str(shot)])
        self.assertLess(cv2.imread(str(shot)).min(), 60)


class WorkerTest(StepsCase):
    def test_a_dead_helper_gives_its_own_error(self):
        script = self.folder / 'dead.py'
        script.write_text('import sys\nsys.stdin.close()\nsys.exit(1)\n', encoding='utf-8')
        with self.assertRaises(WorkerFailed):
            run_worker(script, {'text': 'x' * 3_000_000})


class InventedTest(unittest.TestCase):
    def test_only_words_nobody_said_are_left_out(self):
        said = {'silence': 0.01, 'confidence': -0.2, 'quiet': False}
        for text, about, wanted in (
            ('Dziękuję za uwagę.', said, False), ('Dziękuję za uwagę, a teraz pytania.', said, False), ('Thanks for watching!', said, False),
            ('Dziękuję za uwagę.', {**said, 'silence': 0.9}, True), ('Dziękuję za uwagę.', {**said, 'quiet': True}, True), ('Dziękuję za oglądanie.', {**said, 'confidence': -1.2}, True),
            ('Napisy stworzone przez społeczność Amara.org', said, True), ('Napisy by Jan', said, True), ('Napisy były za małe.', said, False),
            ('Untertitelung des ZDF, 2020', said, True), ('Untertitel im Auftrag des ZDF für funk, 2017', said, True), ('Untertitel von Stephanie Geiges', said, True),
            ('Untertitel helfen beim Lernen.', said, False), ('Zwykłe zdanie z wykładu.', {**said, 'silence': 0.9, 'quiet': True}, False), ('Dziękuję za uwagę.', {'silence': 0.01}, False),
        ):
            with self.subTest(text=text, about=about):
                self.assertIs(invented({**about, 'text': text}), wanted)

    def test_a_quiet_moment_is_told_from_speech(self):
        time_line = numpy.arange(16000 * 6) / 16000
        sound = (0.2 * numpy.sin(time_line * 900)).astype(numpy.float32)
        sound[16000 * 4:] *= 0.01
        loud = loudness(sound)
        self.assertEqual([is_quiet(sound, loud, *part) for part in ((0, 2), (2, 4), (4.2, 5.8))], [False, False, True])
        self.assertTrue(is_quiet(sound[16000 * 4:] * 0.1, loudness(sound[16000 * 4:] * 0.1), 0, 2))
        self.assertFalse(is_quiet(sound[:0], loudness(sound[:0]), 0, 1))


class ReadableTest(unittest.TestCase):
    def test_a_subtitle_stays_long_enough_to_be_read(self):
        cues = [
            {'start': 0, 'end': 0.8, 'text': 'a' * 34}, {'start': 5, 'end': 5.2, 'text': 'Tak.'}, {'start': 5.5, 'end': 5.7, 'text': 'Nie.'},
            {'start': 7, 'end': 12, 'text': 'Długo na ekranie.'}, {'start': 12, 'end': 12.1, 'text': 'Koniec.'},
        ]
        shown = readable(cues)
        self.assertEqual([cue['end'] for cue in shown], [2, 5.5, 6.5, 12, 13])
        self.assertEqual([(cue['start'], cue['text']) for cue in shown], [(cue['start'], cue['text']) for cue in cues])
        self.assertIn('00:00:05,500 --> 00:00:06,500', as_srt(cues))
        self.assertEqual(readable([]), [])


class SlidesTest(StepsCase):
    def test_slides_are_found_and_added_lines_do_not_make_a_new_one(self):
        def tiles(*filled):
            row = numpy.full(576, 250.0)
            for start, end in filled:
                row[start:end] = 90.0
            return row
        shots = [tiles((0, 60))] * 10 + [tiles((0, 60), (200, 240))] * 10 + [tiles((300, 420))] * 10 + [tiles((0, 60), (450, 520))] * 10
        means = numpy.array(shots, dtype=numpy.float32)
        means[::2, 560:570] = 10
        found = slides_video.find_slides(means, numpy.where(means < 200, 30, 0).astype(numpy.float32))
        self.assertEqual([slide['start'] for slide in found], [0, 20, 30])
        self.assertTrue(10 <= found[0]['picture'] < 20)

    def lecture_film(self, *shots):
        def slide(line, pointer=None):
            picture = numpy.full((720, 1280, 3), 255, numpy.uint8)
            for row, text in enumerate(('Prawo Ohma', 'Prad plynie w obwodzie zamknietym', line)):
                cv2.putText(picture, text, (80, 120 + row * 80), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 2, cv2.LINE_AA)
            if pointer:
                cv2.circle(picture, pointer, 9, (0, 0, 220), -1)
            return picture
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        for number, shot in enumerate(shot for shot in shots for _second in range(8)):
            cv2.imwrite(str(folder / f'shot{number:03}.png'), slide(*shot))
        path = folder / 'lecture.mp4'
        ffmpeg.run(['-framerate', '1', '-i', str(folder / 'shot%03d.png'), '-r', '10', '-crf', '30', '-pix_fmt', 'yuv420p', str(path)])
        means, spreads, edits = slides_video.tile_table(str(path), len(shots) * 8, lambda _share: None, lambda: False)
        return [slide['start'] for slide in slides_video.with_edits(slides_video.find_slides(means, spreads), edits)]

    def test_a_slide_with_one_other_line_is_not_lost(self):
        self.assertEqual(self.lecture_film(('Wzor: U = 5 V',), ('Wzor: I = 2 A',), ('Wzor: P = 9 W',)), [0, 8, 16])

    def test_a_pointer_and_added_words_do_not_make_slides(self):
        self.assertEqual(self.lecture_film(('Wzor: U = 5 V',), ('Wzor: U = 5 V', (200, 270)), ('Wzor: U = 5 V', (330, 190)), ('Wzor: U = 5 V i jeszcze opis',)), [0])

    def test_words_that_change_all_the_time_do_not_make_slides(self):
        lines = ('To jest pierwszy napis', 'Teraz mowi cos innego', 'Jeszcze kolejna mowa', 'I nastepna wypowiedz', 'Koniec tej czesci')
        self.assertEqual(self.lecture_film(*((line,) for line in lines)), [0])

    def test_the_pdf_holds_slides_with_what_was_said(self):
        first, second = self.folder / 'one.mp4', self.folder / 'two.mp4'
        film(first, 6)
        ffmpeg.run(['-f', 'lavfi', '-i', 'testsrc=s=320x180:r=25:d=6', '-f', 'lavfi', '-i', 'sine=duration=6', '-vf', "select='eq(n,0)',loop=loop=149:size=1,setpts=N/25/TB", '-pix_fmt', 'yuv420p', '-shortest', str(second)])
        whole = self.folder / 'whole.mp4'
        ffmpeg.run(['-i', str(first), '-i', str(second), '-filter_complex', '[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1', str(whole)])
        said = {**HEARD, 'cues': [{'start': 1, 'end': 3, 'text': 'Pusta tablica.'}, {'start': 8, 'end': 10, 'text': 'Kolorowe pasy.'}]}
        with mock.patch.object(SpeechService, 'transcribe', return_value=said):
            made = run_steps(checked_steps([{'id': 'slides'}]), [Item(str(whole), 'whole.mp4')], self.context())[0]
        with pymupdf.open(made.path) as doc:
            texts = [page.get_text() for page in doc]
        self.assertEqual(len(texts), 2)
        self.assertIn('Pusta tablica.', texts[0])
        self.assertIn('Kolorowe pasy.', texts[1])


    def test_a_missing_picture_does_not_move_the_words(self):
        path = film(self.folder / 'tall.mp4', 9)
        found = [{'start': 0, 'picture': 1}, {'start': 3, 'picture': 4}, {'start': 6, 'picture': 7}]
        said = {**HEARD, 'cues': [{'start': at, 'end': at + 1, 'text': text} for at, text in ((1, 'Pierwszy.'), (4, 'Drugi.'), (7, 'Trzeci.'))]}
        taken = slides_video.picture_at

        def picture(source, second, target):
            return second != 4 and taken(source, second, target)
        with mock.patch.object(SpeechService, 'transcribe', return_value=said), mock.patch.object(slides_video, 'find_slides', return_value=found), mock.patch.object(slides_video, 'picture_at', picture):
            made = run_steps(checked_steps([{'id': 'slides'}]), [Item(str(path), 'tall.mp4')], self.context())[0]
        with pymupdf.open(made.path) as doc:
            texts = [page.get_text() for page in doc]
        self.assertEqual(len(texts), 2)
        self.assertTrue('Pierwszy.' in texts[0] and 'Drugi.' in texts[0] and 'Trzeci.' in texts[1], texts)

    def test_a_phone_film_fits_the_page_with_its_words(self):
        picture = self.folder / 'tall.jpg'
        cv2.imwrite(str(picture), numpy.full((1600, 900, 3), 120, numpy.uint8))
        target = self.folder / 'tall.pdf'
        slides_video.write_slides(str(target), [{'start': 0, 'end': 5, 'picture': 1}], [{'start': 1, 'end': 2, 'text': 'Pionowy obraz.'}], [str(picture)], lambda: False)
        with pymupdf.open(target) as doc:
            self.assertEqual(len(doc), 1)
            self.assertIn('Pionowy obraz.', doc[0].get_text())
            self.assertTrue(doc[0].rect.contains(pymupdf.Rect(doc[0].get_image_info()[0]['bbox'])))


class ReadingTest(StepsCase):
    def test_text_is_prepared_for_the_voice(self):
        text = 'Wstęp\nTo jest zda-\nnie o sercu [12], np. o zastawce.\n\uf0b7 pierwszy punkt\n\uf0b7 drugi punkt\n7'
        self.assertEqual([part for block in read_aloud.paragraphs(read_aloud.spoken_text(text)) for part in read_aloud.speech_parts(block)],
                         ['Wstęp.', 'To jest zdanie o sercu, np. o zastawce.', 'pierwszy punkt.', 'drugi punkt.'])
        self.assertTrue(all(len(part) <= read_aloud.MAX_PART for part in read_aloud.speech_parts('słowo ' * 200)))

    def test_a_document_becomes_sound_with_chapters(self):
        with pymupdf.open() as doc:
            for text in FACTS[:4]:
                doc.new_page().insert_text((50, 80), text)
            doc.set_toc([[1, 'Start', 1], [1, 'Koniec', 3]])
            doc.save(self.folder / 'book.pdf')

        def speak(_context, _script, task, _on_share=None):
            parts = json.loads(Path(task['parts']).read_text(encoding='utf-8'))
            Path(task['output']).write_bytes(b'\0' * 2 * 44100 * len(parts))
            self.assertEqual((task['language'], task['voice']), ('en', read_aloud.VOICES['man']))
            return {'rate': 44100, 'starts': list(range(len(parts))), 'seconds': len(parts)}
        with mock.patch.object(SOUND_PACKS['voice'], 'file', return_value='x/voice.bin'), mock.patch.object(Context, 'worker', speak):
            made = run_steps(checked_steps([{'id': 'listen', 'options': {'voice': 'man'}}]), [Item(str(self.folder / 'book.pdf'), 'book.pdf')], self.context())[0]
        with open(made.path, 'rb') as handle:
            data = handle.read()
        self.assertIn(b'Start', data)
        self.assertIn(b'CHAP', data)


class PhotoTest(StepsCase):
    def test_corners_are_found_and_shadows_removed(self):
        path = self.folder / 'photo.jpg'
        corners = paper_photo(path)
        found = scan_photo.find_corners(scan_photo.load(str(path)))
        self.assertLess(abs(found - corners).max(), 14)
        page, whole = scan_photo.scan(str(path))
        self.assertTrue(whole)
        self.assertGreater(numpy.median(page[:, -60:]), 245)
        self.assertGreater(numpy.median(page[:, :60]), 245)

    def test_a_flat_page_is_left_whole(self):
        path = self.folder / 'flat.png'
        path.write_bytes(png_bytes('Zwykła strona', (900, 1200)))
        page, found = scan_photo.scan(str(path))
        self.assertFalse(found)
        self.assertAlmostEqual(page.shape[0] / page.shape[1], 1.41, delta=0.1)

    def bent(self, size=60):
        rows = numpy.full((1400, 1000, 3), 255, numpy.uint8)
        for y in range(120, 1300, 40):
            for x in range(80, 900, 45):
                cv2.rectangle(rows, (x, y), (x + 32, y + 14), (0, 0, 0), -1)
        down, across = numpy.mgrid[0:1400, 0:1000].astype(numpy.float32)
        picture = cv2.remap(rows, across, down + size * numpy.sin(across / 1000 * numpy.pi), cv2.INTER_LINEAR, borderValue=(255, 255, 255))
        path = self.folder / f'bent{size}.png'
        cv2.imwrite(str(path), picture)
        return str(path), rows

    def test_a_flat_page_is_the_same_with_flattening(self):
        path, _rows = self.bent(0)
        unbender = mock.Mock()
        self.assertTrue(numpy.array_equal(scan_photo.scan(path)[0], scan_photo.scan(path, 'color', unbender)[0]))
        unbender.flat.assert_not_called()

    def test_flattening_is_used_only_when_the_text_is_read_no_worse(self):
        for size, readings, better in ((15, [10, 9, 10.3], True), (15, [10, 10.1, 9], False), (60, [10, 10, 9], True), (60, [10, 9.9, 9], False), (60, [0, 0, 0], True)):
            with self.subTest(size=size, readings=readings):
                path, rows = self.bent(size)
                today = scan_photo.scan(path)[0]
                unbender = unbend.PageUnbender.__new__(unbend.PageUnbender)
                with mock.patch.object(unbender, 'flat', side_effect=lambda page, rows=rows: cv2.resize(rows, page.shape[1::-1]), create=True), mock.patch.object(unbender, 'reading', side_effect=readings, create=True):
                    found = scan_photo.scan(path, 'color', unbender)[0]
                self.assertEqual(numpy.array_equal(found, today), not better)
                self.assertEqual(scan_photo.waviness(found) < scan_photo.waviness(today) / 2, better)

    def test_flattening_works_with_every_look(self):
        path, rows = self.bent()
        for look, shape in (('color', 3), ('gray', 2), ('bw', 2)):
            with self.subTest(look):
                unbender = mock.Mock(flat=lambda page: cv2.resize(rows, page.shape[1::-1]), most_readable=lambda versions, strongly_bent: versions[1] if strongly_bent else None)
                self.assertEqual(scan_photo.scan(path, look, unbender)[0].ndim, shape)

    def test_a_page_that_is_not_straighter_stays(self):
        path, _rows = self.bent()
        unbender = mock.Mock(flat=lambda page: page)
        self.assertTrue(numpy.array_equal(scan_photo.scan(path)[0], scan_photo.scan(path, 'color', unbender)[0]))
        unbender.most_readable.assert_not_called()

    def test_the_grid_says_where_every_point_comes_from(self):
        unbender = unbend.PageUnbender.__new__(unbend.PageUnbender)
        down, across = numpy.mgrid[-1:1:45j, -1:1:31j].astype(numpy.float32)
        unbender.name, unbender.session = 'image', mock.Mock()
        picture = cv2.GaussianBlur(cv2.imread(self.bent()[0]), (0, 0), 6)
        unbender.session.run.return_value = [numpy.stack([across, down])[None]]
        self.assertLess(numpy.abs(unbender.flat(picture).astype(int) - picture).max(), 40)
        unbender.session.run.return_value = [numpy.stack([-across, down])[None]]
        self.assertLess(numpy.abs(unbender.flat(picture).astype(int) - picture[:, ::-1]).max(), 40)
        self.assertEqual(unbender.session.run.call_args.args[1]['image'].shape, (1, 3, 712, 488))

    def test_flattening_is_off_until_asked_and_needs_its_model(self):
        self.assertFalse(checked_steps([{'id': 'scan'}])[0]['options']['unbend'])
        path = self.folder / 'photo.jpg'
        paper_photo(path)
        file_id = self.upload('photo.jpg', path.read_bytes())
        steps = [{'id': 'scan', 'options': {'unbend': True}}]
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=steps, file_ids=[file_id])['code'], 'err_unbend_model_missing')
        self.assertEqual([(need['name'], need['blocks']) for need in self.call('post', '/api/steps/check', steps=steps, file_ids=[file_id])['needs']], [('unbend', False)])
        self.assertEqual(self.client.get('/api/unbend/status').get_json()['data'], {'ready': False, 'size': 31664242, 'can_download': True})


class PackTest(StepsCase):
    def test_status_and_who_can_download(self):
        self.assertEqual(self.client.get('/api/voice/status').get_json()['data'], {'ready': False, 'size': 128774318, 'can_download': True})
        self.assertEqual(other_browser(self.app).post('/api/voice/model').status_code, 403)
        self.assertIsNotNone(speech_models.folder)


if __name__ == '__main__':
    unittest.main()
