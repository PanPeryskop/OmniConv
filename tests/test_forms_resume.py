import json
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.routes.api_common import conversion_jobs
from app.services.forms import match
from app.services.forms import run as forms
from app.services.forms.profile import profiles
from app.services.job_registry import registry
from app.services.shutdown import stop_jobs
from app.services.step_jobs import step_jobs
from app.utils.exceptions import CodedError
from tests.form_files import tax_form
from tests.test_forms_sources import OWN, SourceCase, letter

STREET = 'Tajemna'


class ResumeTest(SourceCase):
    def setUp(self):
        super().setUp()
        self.asked, self.stop_at, self.problem, self.reached = [], None, None, threading.Event()
        self.reading = mock.Mock(wraps=forms.fill.read_form)
        self.enterContext(mock.patch.object(forms.fill, 'read_form', self.reading))
        self.enterContext(mock.patch('app.services.forms.run.model_status', return_value=('ok', 'model')))
        self.enterContext(mock.patch.object(match, 'context_room', return_value=12000))
        self.enterContext(mock.patch.object(match.FormReader, 'parallel', return_value=1))
        case = self

        def ask(reader, batch, passages):
            case.asked.append((passages[0]['text'][:12], batch[0].id))
            if len(case.asked) == case.stop_at:
                case.reached.set()
                if case.problem:
                    raise case.problem
                while True:
                    reader.check_cancelled()
                    time.sleep(0.02)
            return [{'field': field.id, 'value': STREET, 'kind': 'text', 'quote': f'Ulica: {STREET}', 'passage': 1}
                    for field in batch if 'Ulica' in field.label and OWN in field.sections and any(STREET in passage['text'] for passage in passages)]
        self.enterContext(mock.patch.object(match.FormReader, 'ask', ask))
        self.addCleanup(self.drop_kept)

    @staticmethod
    def drop_kept():
        for row in step_jobs.query('SELECT * FROM kept_jobs'):
            step_jobs.forget(row['id'])
            registry.delete(row['id'], row['owner'])

    def begin(self, profile=''):
        ids = [self.source(f'umowa{number}.pdf', letter(self.folder / f'umowa{number}.pdf', [f'Umowa numer {number}', f'Ulica: {STREET if number == 1 else "Inna"}'])) for number in (1, 2, 3)]
        file_id = self.upload('zeznanie.pdf', Path(tax_form(self.folder / 'form.pdf')).read_bytes())
        return self.call('post', '/api/forms/fill', file_id=file_id, source_ids=ids, profile=profile, ui_language='pl')['job_id']

    def stopped_at(self, number, profile=''):
        self.stop_at = number
        job_id = self.begin(profile)
        self.assertTrue(self.reached.wait(30))
        return job_id

    def listed(self, job_id):
        return next(job for job in self.call('get', '/api/jobs')['jobs'] if job['id'] == job_id)

    def values(self, job_id):
        return [(item['label'], item['value'], item['quote']) for item in self.items(self.finished(job_id)['reviews'][0]['id'])]

    def whole(self):
        self.stop_at = None
        found = self.values(self.begin())
        asked, self.asked = self.asked, []
        self.reading.reset_mock()
        return found, asked

    def test_a_form_closed_in_the_middle_goes_on_and_ends_the_same(self):
        expected, asked = self.whole()
        self.assertGreater(len(asked), 2)
        job_id = self.stopped_at(3)
        stop_jobs(5)
        found = self.listed(job_id)
        self.assertEqual((found['status'], found['kept']['done'], found['kept']['total']), ('interrupted', 2, len(asked)))
        for folder, _folders, names in os.walk(os.path.join(step_jobs.folder, job_id, 'units')):
            for name in names:
                if not name.endswith('.pdf'):
                    self.assertNotIn(STREET.encode(), Path(folder, name).read_bytes())
        self.stop_at = None
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.assertEqual(self.values(job_id), expected)
        self.assertEqual((self.asked, self.reading.call_count), ([*asked[:3], *asked[2:]], 1))
        self.assertIn(STREET, json.dumps(expected))
        self.assert_no_work_left()

    def test_a_sudden_end_of_the_program_loses_only_the_current_part(self):
        expected, asked = self.whole()
        job_id = self.stopped_at(2)
        with mock.patch.object(step_jobs, 'forget'), mock.patch.object(step_jobs, 'stop'), mock.patch.object(step_jobs, 'finish'):
            conversion_jobs[job_id]['cancel_requested'] = True
            conversion_jobs[job_id]['_worker'].cancel()
            end = time.time() + 10
            while '_worker' in conversion_jobs[job_id] and time.time() < end:
                time.sleep(0.05)
        conversion_jobs.pop(job_id)
        registry.init_app(self.app)
        step_jobs.init_app(self.app)
        self.assertEqual(self.listed(job_id)['status'], 'interrupted')
        self.stop_at = None
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.assertEqual(self.values(job_id), expected)
        self.assertEqual(len(self.asked), len(asked) + 1)

    def test_details_removed_in_the_meantime_are_not_used(self):
        self.save_details()
        job_id = self.stopped_at(2, 'me')
        stop_jobs(5)
        profiles.clear()
        self.call('post', f'/api/jobs/{job_id}/resume')
        self.assertEqual(self.finished(job_id, 'failed')['error_code'], 'err_form_details_gone')

    def test_a_part_the_model_did_not_answer_is_not_saved_as_empty(self):
        self.problem = CodedError('err_chat_failed', 'no answer')
        with mock.patch.object(forms.Kept, 'keep', autospec=True) as keep:
            self.stop_at = 1
            self.finished(self.begin())
        kept = [call.args[2] for call in keep.call_args_list if call.args[1] == 'answers']
        self.assertEqual(len(kept), len(set(kept)))
        self.assertGreater(len(self.asked), len(kept))

    def test_another_browser_cannot_use_the_details_through_a_step(self):
        context = self.context()
        context.owner = 'a' * 32
        with self.assertRaises(CodedError) as caught:
            forms.fill_form([], {'profile': 'me', 'flat': False}, context)
        self.assertEqual(caught.exception.code, 'err_access_local_only')
        file_id = self.upload('zeznanie.pdf', Path(tax_form(self.folder / 'form.pdf')).read_bytes())
        self.call('post', '/api/steps/run', 400, steps=[{'id': 'fill_form', 'options': {'profile': 'me'}}], file_ids=[file_id])


if __name__ == '__main__':
    unittest.main()
