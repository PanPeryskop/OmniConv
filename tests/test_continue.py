import io
import os
import time

from app.routes.api_common import conversion_jobs
from app.services.anki_decks import decks
from app.services.formats import open_targets
from app.services.job_registry import registry
from app.services.scheduler import scheduled_cleanup
from tests.test_anki import FACTS, AppCase, FakeModel, basic, pdf_bytes, png_bytes


class ContinueCase(AppCase):
    def setUp(self):
        super().setUp()
        self.deck = f'deck-{time.time_ns()}'

    def owner(self, client=None):
        client = client or self.client
        client.post('/api/anki/sources', data={'file': (io.BytesIO(b'Some text'), 'o.txt')}, content_type='multipart/form-data')
        return list(conversion_jobs.values())[-1]['owner']

    def result(self, name, data, kind='convert'):
        path = self.folder / 'outputs' / name
        path.write_bytes(data)
        job_id = f'job-{time.time_ns()}'
        registry.start(job_id, self.owner(), kind, name, dst=name.rsplit('.', 1)[-1])
        registry.complete(job_id, str(path))
        return job_id, path

    def jobs(self):
        return {job['id']: job for job in self.client.get('/api/jobs').get_json()['data']['jobs']}


class OpenInTest(ContinueCase):
    def test_targets_follow_the_format(self):
        self.assertEqual(open_targets('a.pdf'), ['pdf', 'convert', 'compress', 'anki', 'chat'])
        self.assertEqual(open_targets('a.mp4'), ['convert', 'compress', 'anki', 'chat'])
        self.assertEqual(open_targets('a.png'), ['convert', 'compress', 'anki', 'chat'])
        self.assertEqual(open_targets('a.docx'), ['convert', 'anki', 'chat'])
        self.assertEqual(open_targets('a.md'), ['convert', 'anki', 'chat'])
        for name in ('a.zip', 'a.apkg', 'a'):
            self.assertEqual(open_targets(name), [])

    def test_result_opens_as_a_new_file_and_survives_clearing_the_list(self):
        job_id, path = self.result('report.pdf', pdf_bytes([FACTS[0]]))
        self.assertEqual(self.jobs()[job_id]['open_in'], ['pdf', 'convert', 'compress', 'anki', 'chat'])
        opened = self.client.post(f'/api/jobs/{job_id}/open').get_json()['data']
        self.assertEqual((opened['filename'], opened['group']), ('report.pdf', 'pdf'))
        self.client.delete('/api/jobs')
        self.assertFalse(path.exists())
        self.assertEqual(self.client.post('/api/pdf/info', json={'file_id': opened['file_id']}).get_json()['data']['pages'], 1)

    def test_result_of_another_browser_cannot_be_opened(self):
        job_id, _path = self.result('private.pdf', pdf_bytes([FACTS[0]]))
        other = self.app.test_client()
        other.get('/api/jobs')
        self.assertEqual(other.post(f'/api/jobs/{job_id}/open').status_code, 404)

    def test_pdf_job_offers_its_source_files_while_they_exist(self):
        upload = self.client.post('/api/upload', data={'file': (io.BytesIO(pdf_bytes([FACTS[0]])), 'a.pdf')}, content_type='multipart/form-data')
        file_id = upload.get_json()['data']['file_id']
        started = self.client.post('/api/pdf/process', json={'tool': 'page_numbers', 'file_id': file_id}).get_json()['data']['job_id']
        self.wait(f'/api/status/{started}')
        self.assertEqual(self.jobs()[started]['source_files'], [file_id])
        os.remove(conversion_jobs[file_id]['input_path'])
        self.assertEqual(self.jobs()[started]['source_files'], [])


class ClearTest(ContinueCase):
    def test_clearing_finished_keeps_running_jobs(self):
        done, _path = self.result('done.txt', b'x')
        registry.start('running-1', self.owner(), 'convert', 'long.mp4')
        conversion_jobs['running-1'] = {'status': 'processing', 'owner': self.owner()}
        self.client.delete('/api/jobs')
        self.assertEqual(list(self.jobs()), ['running-1'])
        self.client.delete('/api/jobs?running=1')
        self.assertEqual(self.jobs(), {})
        self.assertTrue(conversion_jobs.pop('running-1')['cancel_requested'])

    def test_clearing_everything_touches_only_this_browser(self):
        other = self.app.test_client()
        other.get('/api/jobs')
        foreign = other.post('/api/upload', data={'file': (io.BytesIO(b'text'), 'b.md')}, content_type='multipart/form-data').get_json()['data']['file_id']
        mine = self.client.post('/api/upload', data={'file': (io.BytesIO(b'text'), 'a.md')}, content_type='multipart/form-data').get_json()['data']['file_id']
        mine_path = conversion_jobs[mine]['input_path']
        self.client.put(f'/api/anki/decks/{self.deck}', json={'title': 'T', 'state': {'cards': [basic('Q', 'A')], 'sources': []}})
        _job, result = self.result('c.txt', b'x')
        cleared = self.client.delete('/api/data').get_json()['data']
        self.assertEqual((cleared['jobs'], cleared['decks']), (1, 1))
        self.assertFalse(os.path.exists(mine_path) or result.exists())
        self.assertTrue(os.path.exists(conversion_jobs[foreign]['input_path']))


class DeckTest(ContinueCase):
    def save(self, state, client=None, deck=None):
        return (client or self.client).put(f'/api/anki/decks/{deck or self.deck}', json={'title': 'Biologia', 'state': {'cards': [], 'sources': [], **state}})

    def test_deck_returns_with_its_source_after_cleanup_and_restart(self):
        source = self.source('lecture.pdf', pdf_bytes([FACTS[0], FACTS[1]]))
        card = {'type': 'basic', 'front': 'Q', 'back': 'A', 'source': {'file_id': source['file_id'], 'unit': 2}, 'quote': FACTS[1]}
        self.assertEqual(self.save({'cards': [card], 'sources': [source]}).status_code, 200)
        os.remove(conversion_jobs.pop(source['file_id'])['input_path'])
        scheduled_cleanup(self.app)
        listed = self.client.get('/api/anki/decks').get_json()['data']['decks']
        self.assertEqual([(deck['id'], deck['title'], deck['cards']) for deck in listed], [(self.deck, 'Biologia', 1)])
        self.assertEqual(self.client.get(f'/api/anki/decks/{self.deck}').get_json()['data']['state']['cards'], [card])
        self.assertEqual(self.client.get(f"/api/anki/sources/{source['file_id']}").get_json()['data'], source)
        self.assertEqual(self.client.get(f"/api/anki/sources/{source['file_id']}/page/2").status_code, 200)
        with FakeModel([[basic('What is alpha?', 'The first', FACTS[0], 1)]]):
            job = self.run_job('/api/anki/generate', {'file_ids': [source['file_id']], 'count': 1})
        self.assertEqual(job['status'], 'completed')

    def test_generated_cards_wait_in_the_deck_when_the_tab_is_closed(self):
        source = self.source('lecture.pdf', pdf_bytes([FACTS[0]]))
        self.save({'sources': [source]})
        with FakeModel([[basic('What is alpha?', 'The first', FACTS[0], 1)]]):
            job = self.run_job('/api/anki/generate', {'file_ids': [source['file_id']], 'count': 1, 'deck_id': self.deck})
        listed = self.jobs()[job['job_id']]
        self.assertEqual((listed['status'], listed['dst'], listed['deck_id']), ('completed', 'cards', self.deck))
        conversion_jobs.pop(job['job_id'])
        again = self.client.get(f"/api/anki/jobs/{job['job_id']}").get_json()['data']
        self.assertEqual(again['result']['cards'], job['result']['cards'])
        self.assertEqual(self.client.get('/api/anki/decks').get_json()['data']['decks'][0]['cards'], 1)
        self.save({'cards': job['result']['cards'], 'sources': [source]})
        self.assertEqual(self.client.get(f"/api/anki/jobs/{job['job_id']}").status_code, 404)

    def test_decks_belong_to_one_browser(self):
        self.save({'cards': [basic('Q', 'A')]})
        other = self.app.test_client()
        other.get('/api/jobs')
        self.assertEqual(other.get(f'/api/anki/decks/{self.deck}').status_code, 404)
        self.assertEqual(self.save({}, other).status_code, 400)
        self.assertEqual(other.delete(f'/api/anki/decks/{self.deck}').status_code, 404)
        self.assertEqual(len(self.client.get(f'/api/anki/decks/{self.deck}').get_json()['data']['state']['cards']), 1)

    def test_unused_files_and_deleted_decks_leave_no_files(self):
        source = self.source('scan.png', png_bytes('x'))
        self.save({'cards': [basic('Q', 'A')], 'sources': [source]})
        folder = self.folder / 'data' / 'anki' / self.deck
        self.assertEqual(len(list(folder.iterdir())), 2)
        self.save({'cards': [basic('Q', 'A')]})
        self.assertEqual(list(folder.iterdir()), [])
        self.assertEqual(self.client.delete(f'/api/anki/decks/{self.deck}').status_code, 200)
        self.assertFalse(folder.exists())

    def test_removed_file_is_kept_again_when_it_comes_back(self):
        source = self.source('scan.png', png_bytes('x'))
        folder = self.folder / 'data' / 'anki' / self.deck
        for sources, files in (([source], 2), ([], 0), ([source], 2)):
            self.save({'cards': [basic('Q', 'A')], 'sources': sources})
            self.assertEqual(len(list(folder.iterdir())), files)

    def test_deck_names_cannot_leave_the_folder(self):
        for name in ('..%2F..%2Fevil1234', 'short', 'a' * 65):
            self.assertIn(self.save({'cards': [basic('Q', 'A')]}, deck=name).status_code, (400, 404))

    def test_export_links_back_to_the_deck(self):
        cards = [{'type': 'basic', 'front': 'Q', 'back': 'A'}]
        self.save({'cards': cards})
        exported = self.client.post('/api/anki/export', json={'cards': cards, 'deck_name': 'Biologia', 'deck_id': self.deck}).get_json()['data']
        self.assertEqual(self.jobs()[exported['job_id']]['deck_id'], self.deck)
        self.client.delete(f'/api/anki/decks/{self.deck}')
        self.assertIsNone(self.jobs()[exported['job_id']]['deck_id'])
