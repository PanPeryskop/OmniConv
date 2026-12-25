import json
import os
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.routes.api_common import conversion_jobs
from app.services import steps as engine
from app.services.job_registry import INTERRUPTED_SECONDS, registry
from app.services.scheduler import run_cleanup
from app.services.shutdown import stop_jobs
from app.services.step_jobs import step_jobs
from app.services.steps.core import STEPS, Context, Item, Step, choice
from app.services.steps.units import Units
from app.utils.client import LOCAL_OWNER
from app.utils.exceptions import CodedError
from tests import other_browser
from tests.test_anki import png_bytes
from tests.test_night import NightCase


class PageStep:
    def __init__(self, pages=6):
        self.pages = pages
        self.asked = []
        self.breaks = {}
        self.reached = threading.Event()

    def page(self, context, number):
        self.asked.append(number)
        problem = self.breaks.get(number)
        if problem == 'wait':
            self.reached.set()
            while True:
                context.check()
                time.sleep(0.02)
        if problem:
            raise problem
        return {'text': f'page {number}'}

    def run(self, item, options, context):
        made = context.product(item, 'txt')
        texts = [context.unit(['page', number], lambda number=number: self.page(context, number), of=self.pages)['text'] for number in range(1, self.pages + 1)]
        Path(made.path).write_text('\n'.join(texts), encoding='utf-8')
        return [made]


class UnitsCase(NightCase):
    def setUp(self):
        super().setUp()
        self.work = PageStep()
        step = Step('paged', 'documents', ('png', 'txt'), self.work.run, options={'format': choice('txt')}, gives=lambda *_: 'txt')
        self.enterContext(mock.patch.dict(STEPS, {'paged': step}))
        self.addCleanup(self.drop_kept)

    def drop_kept(self):
        for row in self.kept():
            step_jobs.forget(row['id'])
            registry.delete(row['id'], row['owner'])

    @staticmethod
    def kept():
        return step_jobs.query('SELECT * FROM kept_jobs')

    def begin(self, *steps, **extra):
        file_id = self.upload('skan.png', png_bytes('skan'))
        return self.call('post', '/api/steps/run', steps=[{'id': name} for name in steps or ('paged',)], file_ids=[file_id], **extra)['job_id']

    def listed(self, job_id):
        return next((job for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job['id'] == job_id), None)

    def restart_suddenly(self, job_id):
        registry_state = registry._read('SELECT status FROM jobs WHERE id = ?', (job_id,))
        self.assertEqual(registry_state[0]['status'], 'running')
        with mock.patch.object(step_jobs, 'forget'), mock.patch.object(step_jobs, 'stop'), mock.patch.object(step_jobs, 'finish'):
            conversion_jobs[job_id]['cancel_requested'] = True
            conversion_jobs[job_id]['_worker'].cancel()
            self.wait_for(lambda: '_worker' not in conversion_jobs[job_id])
            time.sleep(0.1)
        conversion_jobs.pop(job_id)
        registry.init_app(self.app)
        step_jobs.init_app(self.app)

    def stopped_at(self, number):
        self.work.breaks = {number: 'wait'}
        job_id = self.begin()
        self.assertTrue(self.work.reached.wait(10))
        return job_id


class ResumeTest(UnitsCase):
    def test_a_job_goes_on_from_the_next_part_after_a_sudden_end(self):
        job_id = self.stopped_at(5)
        self.restart_suddenly(job_id)
        time.sleep(0.3)
        self.assertEqual(self.work.asked, [1, 2, 3, 4, 5])
        found = self.listed(job_id)
        self.assertEqual((found['status'], found['error_code'], found['kept']['done'], found['kept']['total']), ('interrupted', 'err_job_interrupted', 4, 6))
        self.assertGreater(found['kept']['size'], 1000)
        self.work.breaks = {}
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.finished(job_id)
        self.assertEqual(self.work.asked, [1, 2, 3, 4, 5, 5, 6])
        self.assertEqual(self.client.get(f'/api/download/{job_id}').data.decode().splitlines(), [f'page {number}' for number in range(1, 7)])
        self.wait_for(lambda: not self.kept() and not os.listdir(step_jobs.folder))
        self.assertEqual(self.call('post', f'/api/jobs/{job_id}/resume', 404)['code'], 'err_job_gone')

    def test_a_failed_job_can_go_on_as_soon_as_it_is_shown(self):
        seen, stop = [], step_jobs.stop
        self.work.breaks = {4: RuntimeError('broken')}

        def watched(job_id, code=None):
            seen.append(conversion_jobs[job_id]['status'])
            stop(job_id, code)
        with mock.patch.object(step_jobs, 'stop', watched):
            job_id = self.begin()
            self.finished(job_id, 'failed')
        self.assertEqual(seen, ['processing'])
        self.work.breaks = {}
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.finished(job_id)

    def test_closing_the_program_keeps_the_day_job(self):
        job_id = self.stopped_at(3)
        stop_jobs(5)
        found = self.listed(job_id)
        self.assertEqual((found['status'], found['error_code'], found['kept']['done']), ('interrupted', None, 2))
        self.work.breaks = {}
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.finished(job_id)
        self.assertEqual(self.work.asked, [1, 2, 3, 3, 4, 5, 6])

    def test_a_failure_after_saved_parts_can_be_resumed(self):
        self.work.breaks = {4: CodedError('err_anki_llm_offline', 'offline')}
        job_id = self.begin()
        self.finished(job_id, 'failed')
        self.wait_for(lambda: self.listed(job_id)['status'] == 'interrupted')
        self.assertEqual((self.listed(job_id)['error_code'], self.listed(job_id)['kept']['done']), ('err_anki_llm_offline', 3))
        self.work.breaks = {1: CodedError('err_anki_llm_offline', 'offline')}
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.finished(job_id)
        self.assertEqual(self.work.asked, [1, 2, 3, 4, 4, 5, 6])

    def test_a_failure_without_saved_parts_ends_as_before(self):
        self.work.breaks = {1: CodedError('err_anki_llm_offline', 'offline')}
        job_id = self.begin()
        self.finished(job_id, 'failed')
        self.wait_for(lambda: not self.kept() and not os.listdir(step_jobs.folder))
        self.assertEqual(self.listed(job_id)['status'], 'failed')
        self.assertNotIn('kept', self.listed(job_id))

    def test_cancelling_removes_the_saved_parts(self):
        job_id = self.stopped_at(3)
        self.call('post', f'/api/cancel/{job_id}')
        self.finished(job_id, 'cancelled')
        self.wait_for(lambda: not self.kept() and not os.listdir(step_jobs.folder))

    def test_removing_and_clearing_free_the_place(self):
        job_id = self.stopped_at(3)
        stop_jobs(5)
        self.call('delete', '/api/jobs')
        self.assertIsNotNone(self.listed(job_id))
        self.call('delete', f'/api/jobs/{job_id}')
        self.assertEqual((self.kept(), os.listdir(step_jobs.folder), self.listed(job_id)), ([], [], None))
        self.work.reached.clear()
        job_id = self.stopped_at(3)
        stop_jobs(5)
        self.call('delete', '/api/jobs?running=1')
        self.assertEqual((self.kept(), os.listdir(step_jobs.folder), self.listed(job_id)), ([], [], None))

    def test_an_old_interrupted_job_is_cleaned(self):
        job_id = self.stopped_at(3)
        stop_jobs(5)
        run_cleanup(self.app)
        self.assertEqual(len(self.kept()), 1)
        with mock.patch('app.services.job_registry.time.time', return_value=time.time() + INTERRUPTED_SECONDS + 60):
            run_cleanup(self.app)
        self.assertEqual((self.kept(), os.listdir(step_jobs.folder), self.listed(job_id)), ([], [], None))

    def test_only_the_owner_can_resume(self):
        job_id = self.stopped_at(3)
        stop_jobs(5)
        phone = other_browser(self.app)
        self.assertEqual(phone.post(f'/api/jobs/{job_id}/resume').status_code, 404)
        self.assertEqual(phone.delete(f'/api/jobs/{job_id}').status_code, 404)
        self.assertEqual(len(self.kept()), 1)

    def test_a_second_click_does_not_start_the_job_twice(self):
        job_id = self.stopped_at(3)
        stop_jobs(5)
        self.work.reached.clear()
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.assertTrue(self.work.reached.wait(10))
        self.call('post', f'/api/jobs/{job_id}/resume', 404)
        self.assertEqual(self.work.asked, [1, 2, 3, 3])
        self.call('post', f'/api/cancel/{job_id}')
        self.finished(job_id, 'cancelled')

    def test_a_finished_step_of_a_recipe_is_not_repeated(self):
        first = PageStep(2)
        with mock.patch.dict(STEPS, {'first': Step('first', 'documents', ('png',), first.run, gives=lambda *_: 'txt')}):
            self.work.breaks = {2: 'wait'}
            job_id = self.begin('first', 'paged')
            self.assertTrue(self.work.reached.wait(10))
            self.restart_suddenly(job_id)
            self.assertEqual((self.listed(job_id)['kept']['done'], self.listed(job_id)['kept']['total']), (1, 6))
            self.work.breaks = {}
            self.call('post', f'/api/jobs/{job_id}/resume')
            self.finished(job_id)
        self.assertEqual((first.asked, self.work.asked), ([1, 2], [1, 2, 2, 3, 4, 5, 6]))

    def test_a_night_job_also_goes_on(self):
        self.work.breaks = {3: 'wait'}
        job_id = self.begin(tonight=True)
        self.now()
        self.assertTrue(self.work.reached.wait(10))
        self.restart_suddenly(job_id)
        self.work.breaks = {}
        self.finished(job_id)
        self.assertEqual(self.work.asked[-4:], [3, 4, 5, 6])
        self.assertEqual(self.work.asked.count(1), 1)


class StoreTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.folder = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))

    def context(self, saved=True):
        work = os.path.join(self.folder, 'work')
        os.makedirs(work, exist_ok=True)
        return Context(work, units=Units(self.folder) if saved else None)

    def test_the_value_is_the_same_the_first_time_and_later(self):
        for saved in (False, True, True):
            self.assertEqual(self.context(saved).unit(('a', 1), lambda: ({'x': (1, 2)},)), [{'x': [1, 2]}])
        self.assertIsNone(self.context().unit('nothing', lambda: None))
        self.assertIsNone(self.context().unit('nothing', self.fail))

    def test_a_file_is_kept_only_when_it_is_whole(self):
        def broken(path):
            Path(path).write_text('half', encoding='utf-8')
            raise ValueError('stop')
        for saved in (False, True):
            with self.assertRaises(ValueError):
                self.context(saved).unit('p1', broken, file='p1.txt')
            path = self.context(saved).unit('p1', lambda target: Path(target).write_text('whole', encoding='utf-8'), file='../p1.txt')
            self.assertEqual(Path(path).read_text(encoding='utf-8'), 'whole')
            self.assertTrue(os.path.abspath(path).startswith(os.path.abspath(self.folder)))
        self.assertEqual(self.context().unit('p1', self.fail, file='p1.txt'), path)
        os.remove(path)
        self.context().unit('p1', lambda target: Path(target).write_text('again', encoding='utf-8'), file='p1.txt')
        self.assertEqual(Path(path).read_text(encoding='utf-8'), 'again')

    def test_parts_from_many_threads(self):
        from concurrent.futures import ThreadPoolExecutor
        context = self.context()
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(lambda number: context.unit(number, lambda: number * 2, of=60), range(60))), [number * 2 for number in range(60)])
        self.assertEqual(Units(self.folder).count(), (60, 60))

    def test_a_damaged_store_begins_again(self):
        self.context().unit('a', lambda: 1)
        Path(Units(self.folder).path).write_bytes(b'broken' * 500)
        with self.assertLogs('app.services.steps.units', 'WARNING'):
            self.assertEqual(self.context().unit('a', lambda: 2), 2)

    def test_files_in_a_step_have_separate_parts(self):
        asked = []

        def run(item, options, context):
            made = context.product(item, 'txt')
            Path(made.path).write_text(context.unit('page', lambda: asked.append(item.name) or item.name), encoding='utf-8')
            return [made]
        items = []
        for name in ('a.png', 'b.png'):
            Path(self.folder, name).write_text(name)
            items.append(Item(os.path.join(self.folder, name), name))
        with mock.patch.dict(STEPS, {'one': Step('one', 'documents', ('png',), run)}):
            for _ in range(2):
                made = engine.run_steps([{'id': 'one', 'options': {}}], items, self.context())
                self.assertEqual([Path(item.path).read_text() for item in made], ['a.png', 'b.png'])
        self.assertEqual(asked, ['a.png', 'b.png'])


class OwnerTest(UnitsCase):
    def test_interrupted_jobs_move_with_the_owner(self):
        self.stopped_at(2)
        stop_jobs(5)
        step_jobs.query('UPDATE kept_jobs SET owner = ?', 'old-phone')
        self.assertIn('old-phone', step_jobs.other_owners(LOCAL_OWNER))
        step_jobs.move_owner('old-phone', LOCAL_OWNER)
        self.assertEqual([row['owner'] for row in self.kept()], [LOCAL_OWNER])

    def test_a_job_runs_when_it_cannot_be_saved(self):
        query = step_jobs.query

        def failing(sql, *params):
            if sql.startswith('INSERT INTO kept_jobs'):
                raise sqlite3.OperationalError('database is locked')
            return query(sql, *params)
        with mock.patch.object(step_jobs, 'query', failing), self.assertLogs('app.services.step_jobs', 'WARNING'):
            job_id = self.begin()
            self.finished(job_id)
        self.assertEqual(json.loads(json.dumps(self.work.asked)), [1, 2, 3, 4, 5, 6])


if __name__ == '__main__':
    unittest.main()
