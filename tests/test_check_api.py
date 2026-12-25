import io
import time
import zipfile
from unittest import mock

import pymupdf

from app.services import personal_data
from app.services.step_jobs import step_jobs
from tests import check_files as files
from tests import check_office_files as office
from tests import other_browser
from tests.test_steps import StepsCase


def locked():
    with pymupdf.open(stream=files.pdf_covered()) as doc:
        return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='tajne', owner_pw='tajne')


def words(data, password=None):
    with pymupdf.open(stream=data) as doc:
        if password:
            doc.authenticate(password)
        return ' '.join(page.get_text() for page in doc)


class CheckApiTest(StepsCase):
    def send(self, name, data, status=200):
        response = self.client.post('/api/check/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()['data']['file_id'] if status == 200 else response.get_json()['error']

    def answered(self, url, **data):
        job_id = self.call('post', url, **data)['job_id']
        end = time.time() + 60
        while time.time() < end:
            job = self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data']
            if job['status'] != 'processing':
                return job
            time.sleep(0.05)
        self.fail('The job did not finish')

    def looked(self, file_id, **data):
        job = self.answered('/api/check', file_id=file_id, **data)
        self.assertEqual(job['status'], 'completed', job)
        return job['result']

    def cleaned(self, *given):
        started = self.call('post', '/api/check/clean', files=list(given), ui_language='pl')
        state = self.finished(started['job_id'])
        return state, self.client.get(f'/api/jobs/{started["job_id"]}/download').data

    def test_a_file_is_looked_at_and_its_copy_cleaned(self):
        file_id = self.send('umowa.pdf', files.pdf_covered())
        result = self.looked(file_id)
        self.assertEqual((result['family'], result['name'], [entry['kind'] for entry in result['kinds']]), ('pdf', 'umowa.pdf', ['covered', 'behind_picture', 'comments']))
        self.assertEqual([entry['chosen'] for entry in result['kinds']], [True, False, False])
        self.assertEqual(self.client.get(f'/api/check/page/{file_id}/0?w=300').mimetype, 'image/jpeg')
        self.assertEqual(self.client.get(f'/api/check/page/{file_id}/7').status_code, 404)
        state, data = self.cleaned({'file_id': file_id, 'chosen': {'covered': 'remove'}, 'signed': True})
        self.assertEqual(state['result_names'], ['umowa_do_wyslania.pdf'])
        self.assertEqual({note['code'] for note in state['notes']}, {'note_check_signed', 'note_check_proved'})
        self.assertNotIn('Kowalski', words(data))
        self.assertIn('Kowalski', words(self.client.get(f'/api/files/{file_id}/download').data))

    def test_many_files_give_one_archive_and_files_without_a_choice_stay_out(self):
        path = self.folder_file(office.excel, 'ceny.xlsx')
        ids = [self.send('a.pdf', files.pdf_like_word()), self.send('foto.jpg', files.jpeg()), self.send('ceny.xlsx', path), self.send('b.pdf', files.pdf_like_word())]
        _state, data = self.cleaned(*({'file_id': file_id, 'chosen': {'metadata': 'remove'}} for file_id in ids[:3]), {'file_id': ids[3], 'chosen': {}})
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(sorted(archive.namelist()), ['a_do_wyslania.pdf', 'ceny_do_wyslania.xlsx', 'foto_do_wyslania.jpg'])

    def folder_file(self, maker, name):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            maker(str(Path(folder) / name))
            return (Path(folder) / name).read_bytes()

    def test_a_password_is_asked_for_and_never_written_down(self):
        file_id = self.send('umowa.pdf', locked())
        self.assertEqual(self.answered('/api/check', file_id=file_id)['error']['code'], 'err_pdf_password')
        self.assertEqual(self.answered('/api/check', file_id=file_id, password='zle')['error']['code'], 'err_pdf_wrong_password')
        self.assertEqual(self.client.get(f'/api/check/page/{file_id}/0').status_code, 423)
        self.assertEqual(self.looked(file_id, password='tajne')['kinds'][0]['kind'], 'covered')
        self.assertEqual(self.client.get(f'/api/check/page/{file_id}/0').status_code, 200)
        with mock.patch.object(step_jobs, 'query', wraps=step_jobs.query) as query:
            _state, data = self.cleaned({'file_id': file_id, 'chosen': {'covered': 'remove'}})
        self.assertNotIn('tajne', str(query.call_args_list))
        with pymupdf.open(stream=data) as doc:
            self.assertTrue(doc.needs_pass)
        self.assertNotIn('Kowalski', words(data, 'tajne'))

    def test_wrong_requests_are_refused(self):
        self.assertEqual(self.send('stary.doc', b'x', 400)['code'], 'err_check_type')
        file_id = self.send('umowa.pdf', files.pdf_covered())
        for given in ([], [{'file_id': file_id, 'chosen': {}}], [{'file_id': file_id, 'chosen': {'nieznane': 'remove'}}], [None], 'x'):
            with self.subTest(given=given):
                self.assertEqual(self.call('post', '/api/check/clean', 400, files=given)['code'], 'err_check_nothing')
        self.assertEqual(self.call('post', '/api/steps/run', 400, steps=[{'id': 'safe_copy'}], file_ids=[file_id])['code'], 'err_steps_unknown')
        stranger = other_browser(self.app)
        self.assertEqual(stranger.post('/api/check', json={'file_id': file_id}).status_code, 404)
        self.assertEqual(stranger.get(f'/api/check/page/{file_id}/0').status_code, 404)
        self.assertEqual(self.answered('/api/check', file_id=self.send('zly.pdf', b'to nie pdf'))['status'], 'failed')

    def test_names_come_from_the_model_only_when_they_are_in_the_file(self):
        file_id = self.send('umowa.pdf', files.pdf_covered())
        with mock.patch('app.routes.api_check.model_status', return_value=('llm_offline', 'x')):
            self.assertEqual(self.call('post', '/api/check/names', 503, file_id=file_id)['code'], 'err_anki_llm_offline')
        found = [('person', 'Jan Kowalski'), ('person', 'Zbigniew Zmyslony'), ('address', 'Zmyslona 7, Wymyslin')]
        with mock.patch('app.routes.api_check.model_status', return_value=('ok', 'x')), mock.patch.object(personal_data.PersonalData, 'names', return_value=found):
            result = self.answered('/api/check/names', file_id=file_id)['result']
        self.assertEqual([item['quote'] for item in result['names']], ['Jan Kowalski', 'Zmyslona 7, Wymyslin'])
