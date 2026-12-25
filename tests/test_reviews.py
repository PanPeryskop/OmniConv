import io
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import openpyxl
import pymupdf

from app import create_app
from app.config import Config
from app.routes.api_common import conversion_jobs
from app.services import ownership, reviews as module, scheduler, table_review
from app.services.job_registry import registry
from app.services.reviews import ReviewStore, found_areas, register, reviews
from app.services.steps.core import STEPS, Step
from app.utils.client import LOCAL_OWNER
from app.utils.exceptions import CodedError
from tests import other_browser
from tests.test_anki import FakeModel, pdf_bytes, png_bytes
from tests.test_steps import StepsCase

EVIL = '<img src=x onerror=alert(1)>'


def item(name, **values):
    return {'id': name, 'label': name.upper(), 'value': f'value {name}', **values}


class ReviewCase(StepsCase):
    def setUp(self):
        super().setUp()
        self.applied = []

        def apply(review, folder):
            self.applied.append(review)
            path = Path(folder, 'any.txt')
            path.write_text(json.dumps(review.values()), encoding='utf-8')
            return str(path), 'wynik.txt'
        self.enterContext(mock.patch.dict(module.ADAPTERS))
        register('sample', apply)
        self.addCleanup(reviews.delete_all, LOCAL_OWNER)
        self.pdf = self.folder / 'umowa.pdf'
        self.pdf.write_bytes(pdf_bytes(['Pierwsza strona', 'Czynsz wynosi 1850 zl miesiecznie']))

    def restart(self):
        folders = {name: self.app.config[name] for name in ('UPLOAD_FOLDER', 'OUTPUT_FOLDER', 'DATA_FOLDER')}
        conversion_jobs.clear()
        self.app = create_app(type('SameFolders', (Config,), folders))
        self.client = self.app.test_client()

    def job(self, job_id='review-job', status='completed'):
        registry.start(job_id, LOCAL_OWNER, 'steps', 'umowa.pdf')
        if status == 'completed':
            registry.complete(job_id, None)
        elif status != 'running':
            registry.fail(job_id)
        self.addCleanup(registry._write, 'DELETE FROM jobs WHERE id = ?', (job_id,))
        return job_id

    def make(self, items, files=None, **values):
        return reviews.create(LOCAL_OWNER, 'sample', 'umowa.pdf', items, files, job_id=values.pop('job_id', None) or self.job(), **values)

    def state(self, review_id):
        return {found['id']: (found['state'], found['answer']) for found in self.call('get', f'/api/reviews/{review_id}')['items']}

    def change(self, review_id, *changes, status=200):
        return self.call('post', f'/api/reviews/{review_id}/items', status, changes=list(changes))

    def result(self, review_id):
        job_id = self.call('post', f'/api/reviews/{review_id}/apply', ui_language='pl')['job_id']
        end = time.time() + 20
        while time.time() < end:
            job = self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data']
            if job['status'] != 'processing':
                return job
            time.sleep(0.02)
        self.fail('The file was not made')


class DecisionTest(ReviewCase):
    def test_decisions_are_kept_after_a_restart_and_can_be_undone(self):
        review_id = self.make([item('a', unsure=True, before='old a'), item('b'), item('c', before='old c'), item('d')])
        self.change(review_id, {'id': 'a', 'state': 'edited', 'answer': 'mine'}, {'id': 'b', 'state': 'accepted'}, {'id': 'c', 'state': 'rejected'})
        self.restart()
        self.assertEqual(self.state(review_id), {'a': ('edited', 'mine'), 'b': ('accepted', None), 'c': ('rejected', None), 'd': ('open', None)})
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).values(), {'a': 'mine', 'b': 'value b', 'c': 'old c', 'd': 'value d'})
        self.change(review_id, {'id': 'a', 'state': 'open'}, {'id': 'c', 'state': 'open'})
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).values(), {name: f'value {name}' for name in 'abcd'})

    def test_approving_certain_places_never_touches_the_unsure_ones(self):
        review_id = self.make([item('a'), item('b', unsure=True), item('c', depends_on=['b']), item('d', depends_on=['c']), item('e'), item('f')])
        self.change(review_id, {'id': 'e', 'state': 'rejected'})
        changed = self.call('post', f'/api/reviews/{review_id}/accept')
        self.assertEqual([found['id'] for found in changed['items']], ['a', 'f'])
        self.assertEqual([state for state, _answer in self.state(review_id).values()], ['accepted', 'open', 'open', 'open', 'rejected', 'accepted'])
        self.change(review_id, {'id': 'b', 'state': 'accepted'})
        self.assertEqual([found['id'] for found in self.call('post', f'/api/reviews/{review_id}/accept')['items']], ['c', 'd'])

    def test_a_place_does_not_count_without_the_one_it_depends_on(self):
        review_id = self.make([item('a', before='A'), item('b', before='B', unsure=True, depends_on=['a']), item('c', before='C', depends_on=['b'])])
        self.change(review_id, {'id': 'a', 'state': 'rejected'})
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).values(), {'a': 'A', 'b': 'B', 'c': 'C'})
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).unchecked(), [])
        self.assertEqual(self.change(review_id, {'id': 'c', 'state': 'accepted'}, status=400)['code'], 'err_review_depends')
        self.change(review_id, {'id': 'a', 'state': 'open'})
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).values()['c'], 'value c')

    def test_a_circle_of_dependencies_does_not_hang(self):
        review = reviews.load(self.make([item('a', depends_on=['b']), item('b', depends_on=['a'])]), LOCAL_OWNER)
        self.assertEqual((len(review.certain()), review.values()), (2, {'a': 'value a', 'b': 'value b'}))

    def test_wrong_changes_are_refused_as_a_whole(self):
        review_id = self.make([item('a'), item('b')])
        for wrong in ({'id': 'x', 'state': 'accepted'}, {'id': 'b', 'state': 'boom'}, {'id': 'b', 'state': 'edited'}, {'id': ['b'], 'state': 'open'}, {'id': 'b', 'state': []}, 'b', None):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.change(review_id, {'id': 'a', 'state': 'accepted'}, wrong, status=400)['code'], 'err_review_change')
        self.assertEqual(self.state(review_id)['a'], ('open', None))
        self.assertEqual(self.client.post(f'/api/reviews/{review_id}/items', json={'changes': []}).status_code, 400)

    def test_an_adapter_makes_the_file(self):
        review_id = self.make([item('a', unsure=True), item('b')])
        self.change(review_id, {'id': 'b', 'state': 'edited', 'answer': 'Łódź'})
        job = self.result(review_id)
        self.assertEqual((job['status'], job['result']['filename'], job['result']['unchecked']), ('completed', 'wynik.txt', 1))
        self.assertEqual(json.loads(self.client.get(job['result']['download_url']).data), {'a': 'value a', 'b': 'Łódź'})
        self.assertEqual(self.applied[0].language, 'pl')
        register('sample', mock.Mock(side_effect=ValueError('boom')))
        with self.assertLogs('app.routes.api_anki', 'ERROR'):
            self.assertEqual(self.result(review_id)['error']['code'], 'err_review_failed')

    def test_wrong_descriptions_stop_the_author(self):
        for items, files in (([item('a'), item('a')], None), ([item('a', place={'file': 'x'})], None), ([item('a', crop='x')], None), ([item('a')], {'../x': (str(self.pdf), 'a.pdf')})):
            with self.assertRaises(ValueError):
                self.make(items, files)
        with self.assertRaises(ValueError):
            reviews.create(LOCAL_OWNER, 'unknown', 'a', [item('a')])
        self.assertEqual(os.listdir(reviews.folder), [])


class PlaceTest(ReviewCase):
    def test_the_place_is_found_by_the_quote_or_the_box(self):
        (self.folder / 'foto.png').write_bytes(png_bytes('Kwota'))
        review_id = self.make([
            item('quote', quote='Czynsz wynosi 1850 zl', place={'file': 'umowa', 'page': 2}), item('short', quote='1850 zl', place={'file': 'umowa', 'page': 2}),
            item('box', place={'file': 'foto', 'box': [100, 50, 300, 100], 'size': [1000, 500]}), item('gone', quote='tego nie ma', place={'file': 'umowa', 'page': 1}),
            item('nowhere'), item('far', place={'file': 'umowa', 'page': 9}),
        ], {'umowa': (str(self.pdf), 'umowa.pdf'), 'foto': (str(self.folder / 'foto.png'), 'foto.png')})
        spot = lambda name: self.call('get', f'/api/reviews/{review_id}/items/{name}/place')
        found = spot('quote')
        self.assertEqual((found['visual'], found['page'], found['pages'], found['name'], len(found['boxes'])), (True, 2, 2, 'umowa.pdf', 1))
        short = spot('short')['boxes'][0]
        self.assertGreater(short[0], found['boxes'][0][0])
        self.assertEqual(spot('box')['boxes'], [[0.1, 0.1, 0.3, 0.2]])
        self.assertEqual(spot('gone')['boxes'], [])
        self.assertEqual((spot('nowhere')['visual'], spot('far')['visual']), (False, False))
        whole = self.client.get(f'/api/reviews/{review_id}/files/umowa/page/2?w=600')
        self.assertEqual((whole.status_code, whole.mimetype), (200, 'image/jpeg'))
        self.assertEqual(self.client.get(f'/api/reviews/{review_id}/files/umowa/page/2?x0=0.1&y0=0.1&x1=0.5&y1=0.2').mimetype, 'image/png')
        self.assertEqual(self.client.get(f'/api/reviews/{review_id}/files/umowa/page/7').status_code, 404)

    def test_a_quote_on_a_turned_page_stays_inside(self):
        with pymupdf.open(self.pdf) as doc:
            doc[1].set_rotation(90)
            self.assertTrue(found_areas(doc[1], '1850 zl'))
            boxes = [module.share(area * doc[1].rotation_matrix, doc[1].rect) for area in found_areas(doc[1], '1850 zl')]
        self.assertTrue(all(x1 > x0 and y1 > y0 for x0, y0, x1, y1 in boxes), boxes)

    def test_the_original_file_can_disappear(self):
        review_id = self.make([item('a', quote='Pierwsza strona', place={'file': 'umowa'})], {'umowa': (str(self.pdf), 'umowa.pdf')})
        os.remove(self.pdf)
        self.assertTrue(self.call('get', f'/api/reviews/{review_id}/items/a/place')['visual'])


class SafetyTest(ReviewCase):
    def test_only_the_owner_sees_the_list_and_its_files(self):
        review_id = self.make([item('a', place={'file': 'umowa'})], {'umowa': (str(self.pdf), 'umowa.pdf')})
        phone = other_browser(self.app)
        for method, path in (('get', ''), ('post', '/items'), ('post', '/accept'), ('post', '/apply'), ('get', '/items/a/place'), ('get', '/files/umowa/page/1')):
            with self.subTest(path=path):
                body = {'json': {'changes': [{'id': 'a', 'state': 'accepted'}]}} if method == 'post' else {}
                self.assertEqual(getattr(phone, method)(f'/api/reviews/{review_id}{path}', **body).status_code, 404)
        self.assertEqual(self.state(review_id), {'a': ('open', None)})

    def test_files_outside_the_folder_stay_closed(self):
        review_id = self.make([item('a', place={'file': 'umowa'})], {'umowa': (str(self.pdf), 'umowa.pdf')})
        for name in ('..%2f..%2fomniconv.db', '..', '..%5c0.pdf', 'other', '0.pdf'):
            self.assertEqual(self.client.get(f'/api/reviews/{review_id}/files/{name}/page/1').status_code, 404, name)
        for path in (str(self.pdf), os.path.join(reviews.folder, review_id, '..', '..', 'umowa.pdf')):
            reviews.write('UPDATE review_files SET path = ? WHERE review_id = ?', path, review_id)
            self.assertEqual(self.client.get(f'/api/reviews/{review_id}/files/umowa/page/1').status_code, 404)

    def test_text_from_a_document_is_never_put_into_the_page_as_html(self):
        review_id = reviews.create(LOCAL_OWNER, 'sample', EVIL, [item('a', value=EVIL)], job_id=self.job())
        page = self.client.get(f'/review/{review_id}').get_data(as_text=True)
        self.assertNotIn(EVIL, page)
        self.assertNotIn('<b>', self.client.get('/review/"><b>x').get_data(as_text=True).split('id="review"')[1][:200])
        script = Path('app/static/js/review.js').read_text(encoding='utf-8')
        for unsafe in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'i18n.html'):
            self.assertNotIn(unsafe, script)


class LifeTest(ReviewCase):
    def test_a_list_goes_away_with_its_job(self):
        job_id = self.job('kept-job')
        review_id = self.make([item('a', unsure=True, place={'file': 'umowa'})], {'umowa': (str(self.pdf), 'umowa.pdf')}, job_id=job_id)
        listed = next(job for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job['id'] == job_id)
        self.assertEqual(listed['reviews'], [{'id': review_id, 'title': 'umowa.pdf', 'unsure': 1}])
        self.assertEqual(self.client.get(f'/api/reviews/{review_id}/files/umowa/page/1').status_code, 200)
        scheduler.run_cleanup(self.app)
        self.assertTrue(os.path.isdir(os.path.join(reviews.folder, review_id)))
        self.call('delete', f'/api/jobs/{job_id}')
        self.assertEqual((os.listdir(reviews.folder), reviews.read('SELECT * FROM review_items'), reviews.read('SELECT * FROM review_files')), ([], [], []))
        self.assertEqual(self.call('get', f'/api/reviews/{review_id}', 404)['code'], 'err_review_gone')

    def test_lists_of_failed_jobs_and_loose_folders_are_cleaned(self):
        failed, running = self.make([item('a')], job_id=self.job('bad', 'failed')), self.make([item('a')], job_id=self.job('going', 'running'))
        reviews.clean()
        self.assertEqual([row['id'] for row in reviews.read('SELECT id FROM reviews')], [running])
        self.assertNotEqual(failed, running)
        os.makedirs(os.path.join(reviews.folder, 'apply_left'))
        ReviewStore().init_app(self.app)
        self.assertEqual(os.listdir(reviews.folder), [running])

    def test_clearing_all_data_and_changing_the_owner(self):
        review_id = self.make([item('a')])
        reviews.write('UPDATE reviews SET owner = ?', 'old-phone')
        self.assertIn('old-phone', ownership.other_owners(LOCAL_OWNER))
        ownership.adopt('old-phone', LOCAL_OWNER)
        self.assertEqual(reviews.load(review_id, LOCAL_OWNER).id, review_id)
        with mock.patch('app.routes.api_jobs.delete_cookies', return_value=0):
            self.assertEqual(self.call('delete', '/api/data')['reviews'], 1)
        self.assertEqual(os.listdir(reviews.folder), [])

    def test_a_step_leaves_a_list_and_makes_only_one_after_a_repeat(self):
        def run(found, options, context):
            for _ in range(2):
                context.review('sample', found.name, [item('a', unsure=True)])
            made = context.product(found, 'txt')
            Path(made.path).write_text('x', encoding='utf-8')
            return [made]
        with mock.patch.dict(STEPS, {'checked': Step('checked', 'documents', ('png',), run, gives=lambda *_: 'txt')}):
            files = [self.upload(name, png_bytes(name)) for name in ('a.png', 'b.png')]
            job_id = self.call('post', '/api/steps/run', steps=[{'id': 'checked'}], file_ids=files)['job_id']
            state = self.finished(job_id)
        self.assertEqual([(found['title'], found['unsure']) for found in state['reviews']], [('a.png', 1), ('b.png', 1)])

    def test_a_large_list_is_quick(self):
        begun = time.time()
        review_id = self.make([item(f'i{number}', unsure=number % 9 == 0) for number in range(20000)])
        self.call('get', f'/api/reviews/{review_id}')
        self.call('post', f'/api/reviews/{review_id}/accept')
        self.client.get('/api/jobs')
        self.assertLess(time.time() - begun, 10)


class TableTest(ReviewCase):
    def table(self, data, name, cells, columns):
        keys = {f'c{number}': {'unit': '', 'kind': 'text', 'passage': 1, **cell} for number, cell in enumerate(cells, 1)}
        file_id = self.upload(name, data)
        with FakeModel([json.dumps({'rows': [keys]})]):
            job_id = self.call('post', '/api/table', file_ids=[file_id], columns=columns, ui_language='pl')['job_id']
            end = time.time() + 30
            while (job := self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data'])['status'] == 'processing' and time.time() < end:
                time.sleep(0.05)
        self.assertEqual(job['status'], 'completed', job)
        return job['result']

    def invoice(self):
        return self.table(pdf_bytes(['Sprzedawca: Biuro Nowak. Do zaplaty: 805,04 zl. Wystawiono 5.03.2026']), 'faktura.pdf', [
            {'value': '805.04', 'kind': 'number', 'unit': 'PLN', 'quote': 'Do zaplaty: 805,04 zl'}, {'value': 'Zmyslona Firma', 'quote': 'Sprzedawca: Biuro Nowak'},
            {'value': '2026-03-06', 'kind': 'date', 'quote': 'Wystawiono 5.03.2026'}, {'value': '999', 'kind': 'number', 'quote': 'Do zaplaty: 805,04 zl'}, {'value': '', 'quote': ''},
        ], ['kwota', 'sprzedawca', 'data', 'rabat', 'uwagi'])

    def test_a_table_can_be_checked_after_a_restart(self):
        result = self.invoice()
        review_id = result['review_id']
        self.restart()
        listed = next(job for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job.get('reviews'))
        self.assertEqual((listed['reviews'][0]['id'], listed['reviews'][0]['unsure'], listed['dst'], listed['title']), (review_id, 3, 'table', 'faktura.pdf'))
        items = {found['label']: found for found in self.call('get', f'/api/reviews/{review_id}')['items']}
        self.assertEqual({name: found['unsure'] for name, found in items.items()}, {'kwota': False, 'sprzedawca': True, 'data': True, 'rabat': True})
        self.assertEqual(items['sprzedawca']['reason'], 'no_proof')
        self.assertEqual(len(self.call('get', f'/api/reviews/{review_id}/items/{items["data"]["id"]}/place')['boxes']), 1)
        self.change(review_id, {'id': items['sprzedawca']['id'], 'state': 'edited', 'answer': 'Biuro Nowak'}, {'id': items['data']['id'], 'state': 'edited', 'answer': '2026-03-05'},
                    {'id': items['rabat']['id'], 'state': 'rejected'}, {'id': items['kwota']['id'], 'state': 'edited', 'answer': '1 805,04 PLN'})
        made = self.result(review_id)['result']
        answer = self.client.get(made['download_url'])
        sheet = openpyxl.load_workbook(io.BytesIO(answer.data)).worksheets[0]
        answer.close()
        row = [cell.value for cell in sheet[2]]
        self.assertEqual((row[0], row[1], row[2], f'{row[3]:%Y-%m-%d}', row[4]), ('faktura.pdf', 1805.04, 'Biuro Nowak', '2026-03-05', None))
        self.assertEqual({cell.fill.fgColor.rgb for cell in sheet[2]}, {'00000000'})
        self.assertEqual((sheet['B2'].number_format, made['unchecked']), ('#,##0.00 "PLN"', 0))

    def test_unchecked_cells_stay_marked(self):
        review_id = self.invoice()['review_id']
        answer = self.client.get(self.result(review_id)['result']['download_url'])
        sheet = openpyxl.load_workbook(io.BytesIO(answer.data)).worksheets[0]
        answer.close()
        self.assertEqual([cell.fill.fgColor.rgb for cell in sheet[2]].count('00FFF4CC'), 3)

    def test_a_file_without_pages_shows_the_text_around(self):
        result = self.table('Umowa najmu lokalu. Czynsz wynosi 1850 zl miesiecznie. Kaucja jest zwrotna.'.encode(), 'umowa.md', [{'value': 'najem', 'quote': 'Czynsz wynosi 1850 zl'}], ['rodzaj'])
        found = self.call('get', f'/api/reviews/{result["review_id"]}/items/r0c0/place')
        self.assertFalse(found['visual'])
        self.assertEqual((found['context'][0].strip(), found['context'][1].strip()), ('Umowa najmu lokalu.', 'miesiecznie. Kaucja jest zwrotna.'))

    def test_a_table_is_shown_also_when_it_cannot_be_kept(self):
        tables = lambda: [job['id'] for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job['dst'] == 'table']
        before = tables()
        with mock.patch.object(reviews, 'create', side_effect=OSError('No space left')), self.assertLogs('app.routes.api_documents', 'ERROR'):
            result = self.invoice()
        self.assertEqual((result['review_id'], len(result['rows'])), (None, 1))
        self.assertEqual(tables(), before)

    def test_a_corrected_number_may_become_text(self):
        cell = {'kind': 'number', 'unit': 'PLN', 'value': '5'}
        self.assertEqual(table_review.corrected(cell, 'brak')['kind'], 'text')
        self.assertEqual(table_review.corrected(cell, '7,50 PLN'), {'value': '7.5'})
        self.assertEqual(table_review.corrected({'kind': 'date', 'unit': '', 'value': ''}, 'w maju')['kind'], 'text')
        with self.assertRaises(CodedError):
            reviews.load('missing', LOCAL_OWNER)


if __name__ == '__main__':
    unittest.main()
