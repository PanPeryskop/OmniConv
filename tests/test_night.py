import os
import sqlite3
import threading
import time
import unittest
from datetime import datetime
from unittest import mock

import run
from app.routes.api_common import conversion_jobs
from app.services import step_jobs as module
from app.services import steps as engine
from app.services.editor_tasks import TASKS
from app.services.live_lecture import live_lectures
from app.services.settings import settings
from app.services.shutdown import stop_jobs, unfinished_work
from app.services.step_jobs import step_jobs
from app.utils.client import LOCAL_OWNER
from tests.test_anki import png_bytes
from tests.test_steps import StepsCase


class NightCase(StepsCase):
    def setUp(self):
        super().setUp()
        settings.update(night_hour=(datetime.now().hour + 2) % 24)
        self.addCleanup(settings.update, night_hour=23)
        self.addCleanup(self.drop_night_jobs)

    def drop_night_jobs(self):
        for row in self.rows():
            self.client.delete(f'/api/jobs/{row["id"]}')
            step_jobs.forget(row['id'])

    @staticmethod
    def rows():
        return step_jobs.query('SELECT * FROM night_jobs')

    def night_job(self):
        file_id = self.upload('noc.png', png_bytes('noc'))
        return self.call('post', '/api/convert', file_id=file_id, output_format='jpg', tonight=True)['job_id']

    def start_again(self):
        for job_id in [row['id'] for row in self.rows()]:
            conversion_jobs.pop(job_id, None)
        step_jobs.init_app(self.app)

    @staticmethod
    def night_comes():
        step_jobs.query('UPDATE night_jobs SET starts_at = ?', time.time() - 1)

    def now(self):
        self.night_comes()
        for row in self.rows():
            conversion_jobs[row['id']]['starts_at'] = time.time() - 1

    def wait_for(self, check, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail('Nothing happened')

    def stuck(self):
        entered = threading.Event()

        def run_steps(steps, items, context):
            entered.set()
            while True:
                context.check()
                time.sleep(0.02)
        return entered, mock.patch.object(engine, 'run_steps', run_steps)


class CloseTest(NightCase):
    def test_a_waiting_night_job_survives_closing(self):
        job_id = self.night_job()
        self.assertEqual(unfinished_work(), {'stopped': 0, 'live': 0, 'night_started': 0, 'night_waiting': 1})
        stop_jobs(2)
        time.sleep(1.2)
        self.assertEqual([row['id'] for row in self.rows()], [job_id])
        self.start_again()
        self.assertGreater(self.client.get(f'/api/status/{job_id}').get_json()['data']['starts_at'], time.time() + 1800)
        self.now()
        self.assertEqual(self.finished(job_id)['result_names'], ['noc.jpg'])
        self.wait_for(lambda: not self.rows())

    def test_a_started_night_job_comes_back_after_closing(self):
        entered, blocked = self.stuck()
        first, second = self.night_job(), self.night_job()
        with blocked:
            self.now()
            self.assertTrue(entered.wait(10))
            self.assertEqual(unfinished_work(), {'stopped': 0, 'live': 0, 'night_started': 1, 'night_waiting': 1})
            entered.clear()
            stop_jobs(5)
            time.sleep(1.2)
            self.assertFalse(entered.is_set())
        self.assertEqual({row['id'] for row in self.rows()}, {first, second})
        self.start_again()
        for job_id in (first, second):
            self.finished(job_id)
        self.wait_for(lambda: not self.rows())

    def test_a_full_disk_does_not_stop_closing(self):
        entered, blocked = self.stuck()
        job_id = self.night_job()
        with blocked:
            self.now()
            self.assertTrue(entered.wait(10))
            full = sqlite3.OperationalError('database or disk is full')
            with mock.patch.object(step_jobs, 'query', side_effect=full), mock.patch('app.services.job_registry.registry.fail', side_effect=full):
                stop_jobs(5)
        self.assertEqual([row['id'] for row in self.rows()], [job_id])

    def test_work_in_the_pdf_editor_is_seen(self):
        task, quick = TASKS.create(LOCAL_OWNER, 'translate'), TASKS.create(LOCAL_OWNER, 'search')
        forgotten = TASKS.create(LOCAL_OWNER, 'ocr')
        forgotten.updated_at -= 3600
        self.addCleanup(lambda: [TASKS.finish(item.id) for item in (quick, forgotten)])
        self.assertEqual(unfinished_work()['stopped'], 1)
        stop_jobs(1)
        self.assertTrue(task.cancelled)
        self.assertEqual(unfinished_work()['stopped'], 0)

    def test_a_lecture_being_recorded_is_seen(self):
        lecture_id = live_lectures.start(LOCAL_OWNER, 'pl')
        self.addCleanup(live_lectures.drop, lecture_id)
        self.assertEqual(unfinished_work()['live'], 0)
        with mock.patch.object(live_lectures, 'listener', return_value=None):
            live_lectures.add_sound(live_lectures.owned(lecture_id, LOCAL_OWNER), 0, b'\0' * 32000)
        self.assertEqual(unfinished_work()['live'], 1)
        os.utime(live_lectures.sound(lecture_id), (time.time() - 60, time.time() - 60))
        self.assertEqual(unfinished_work()['live'], 0)

    def test_a_started_night_job_can_still_be_cancelled(self):
        entered, blocked = self.stuck()
        job_id = self.night_job()
        with blocked:
            self.now()
            self.assertTrue(entered.wait(10))
            self.call('post', f'/api/cancel/{job_id}')
            self.finished(job_id, 'cancelled')
        self.wait_for(lambda: not self.rows() and not os.listdir(step_jobs.folder))


class CrashTest(NightCase):
    def crash(self, job_id):
        self.night_comes()
        entered, blocked = self.stuck()
        with blocked:
            self.start_again()
            started = entered.wait(3)
            with mock.patch.object(step_jobs, 'forget'), mock.patch.object(step_jobs, 'finish'):
                conversion_jobs.get(job_id, {})['cancel_requested'] = True
                worker = conversion_jobs.get(job_id, {}).get('_worker')
                if worker:
                    worker.cancel()
                time.sleep(1.2)
        return started

    def test_a_job_that_closed_the_program_twice_is_not_started_again(self):
        job_id = self.night_job()
        self.assertEqual([self.crash(job_id), self.crash(job_id)], [True, True])
        self.start_again()
        self.assertEqual((self.rows(), os.listdir(step_jobs.folder)), ([], [job_id]))
        listed = next(job for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job['id'] == job_id)
        self.assertEqual((listed['status'], listed['error_code']), ('interrupted', 'err_steps_crashed'))
        self.start_again()
        self.assertNotIn(job_id, conversion_jobs)
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.assertEqual(self.finished(job_id)['result_names'], ['noc.jpg'])
        self.wait_for(lambda: not os.listdir(step_jobs.folder))

    def test_closing_the_program_is_not_a_failed_try(self):
        job_id = self.night_job()
        for _ in range(3):
            entered, blocked = self.stuck()
            with blocked:
                self.night_comes()
                self.start_again()
                self.assertTrue(entered.wait(10))
                self.assertEqual(self.rows()[0]['attempts'], 1)
                stop_jobs(5)
            self.assertEqual(self.rows()[0]['attempts'], 0)
        self.start_again()
        self.finished(job_id)

    def test_a_list_from_an_older_version_gets_the_counter(self):
        job_id = self.night_job()
        step_jobs.query('ALTER TABLE night_jobs DROP COLUMN attempts')
        before = self.rows()
        self.start_again()
        self.assertEqual(self.rows(), [{**before[0], 'attempts': 0}])
        self.now()
        self.finished(job_id)

    def test_one_unreadable_job_does_not_stop_the_start(self):
        broken, job_id = self.night_job(), self.night_job()
        step_jobs.query('UPDATE night_jobs SET files = ? WHERE id = ?', '{', broken)
        with self.assertLogs('app.services.step_jobs', 'ERROR'):
            self.start_again()
        self.assertIn(job_id, conversion_jobs)
        self.assertEqual({row['id'] for row in self.rows()}, {broken, job_id})


class AwakeTest(NightCase):
    def test_the_computer_does_not_sleep_during_any_work(self):
        calls = []
        with mock.patch.object(module, 'CHECK_SECONDS', 0.05), mock.patch.object(module, 'keep_awake', calls.append):
            step_jobs.init_app(self.app)
            time.sleep(0.3)
            self.assertEqual(calls, [])
            conversion_jobs['day'] = {'job_id': 'day', 'status': 'converting', 'owner': LOCAL_OWNER}
            self.wait_for(lambda: calls)
            conversion_jobs['day']['status'] = 'completed'
            self.wait_for(lambda: calls[-1] is False)
            count = len(calls)
            conversion_jobs['day'].update(status='converting', created_at=time.time() - 3 * 24 * 3600)
            time.sleep(0.3)
            self.assertEqual(len(calls), count)
            conversion_jobs.pop('day')
            task = TASKS.create(LOCAL_OWNER, 'translate')
            self.wait_for(lambda: calls[-1])
            TASKS.finish(task.id)
            self.wait_for(lambda: not calls[-1])
        self.addCleanup(step_jobs.init_app, self.app)


class QuestionTest(unittest.TestCase):
    def asked(self, quitting, **work):
        found = {'stopped': 0, 'night_started': 0, 'night_waiting': 0, **work}
        with mock.patch('app.services.shutdown.unfinished_work', return_value=found), mock.patch.object(run, 'show_message', return_value=True) as shown:
            self.assertTrue(run.agreed_to_close(quitting))
        return shown.call_args[0][0] if shown.called else None

    def test_the_question_tells_what_happens(self):
        self.assertIsNone(self.asked(True))
        self.assertIsNone(self.asked(False, night_waiting=2))
        text = self.asked(True, night_waiting=2)
        self.assertIn(run.tr('close_night_waiting', count=2), text)
        self.assertNotIn(run.tr('close_stopped', count=0), text)
        self.assertIn(run.tr('close_live', count=1), self.asked(False, live=1))
        text = self.asked(False, stopped=1, night_started=3)
        self.assertIn(run.tr('close_stopped', count=1), text)
        self.assertIn(run.tr('close_night_started', count=3), text)

    def test_a_refusal_keeps_everything_running(self):
        with mock.patch('app.services.shutdown.unfinished_work', return_value={'stopped': 1}), mock.patch.object(run, 'show_message', return_value=False):
            self.assertFalse(run.agreed_to_close(True))


if __name__ == '__main__':
    unittest.main()
