import io
import time
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import openpyxl
import pymupdf

from app.routes import api_invoices
from app.services.invoices import payment
from app.services.invoices.accounts import accounts
from app.services.invoices.ksef import read_invoice
from tests import invoice_files as files
from tests import other_browser
from tests.test_steps import StepsCase

KSEF = '5265877635-20250826-0100001AF629-AF'


class FakeTable(files.FakeReader):
    def cancel(self):
        pass


class InvoiceApiTest(StepsCase):
    def setUp(self):
        super().setUp()
        accounts.clear()
        self.addCleanup(accounts.clear)
        self.model = 'ok'
        for target, value in (('model_status', lambda: (self.model, 'x')), ('FileTable', FakeTable)):
            patch = mock.patch.object(api_invoices, target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def waited(self, job_id):
        end = time.time() + 60
        while time.time() < end:
            job = self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data']
            if job['status'] != 'processing':
                return job
            time.sleep(0.02)
        self.fail('The job did not finish')

    def given(self, name, data, status=200):
        response = self.client.post('/api/invoices/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()['data']['file_id'] if status == 200 else response.get_json()['error']['code']

    def opened(self, *given):
        ids = [self.given(name, data) for name, data in given]
        job = self.waited(self.call('post', '/api/invoices/read', file_ids=ids, ui_language='pl')['job_id'])
        self.assertEqual(job['status'], 'completed', job)
        return job['result']

    def rows(self, job_id):
        return self.call('get', f'/api/invoices/{job_id}?ui_language=pl')['rows']

    def one(self, job_id, index=0, more=''):
        return self.call('get', f'/api/invoices/{job_id}/{index}?ui_language=pl{more}')

    def download(self, made):
        with self.client.get(made['download_url']) as answer:
            self.assertEqual(answer.status_code, 200)
            return io.BytesIO(answer.data)

    def test_files_are_read_and_a_bad_one_does_not_stop_the_rest(self):
        result = self.opened(('a.xml', files.invoice_xml('A/1')), ('zly.xml', files.invoice_xml(head='<!DOCTYPE Faktura>')), ('b.xml', files.invoice_xml('A/1')), ('c.xml', files.invoice_xml('A/2', total='1.00')))
        self.assertEqual((result['count'], result['failed'], result['without_model']), (3, [{'file': 'zly.xml', 'code': 'err_invoice_doctype'}], 0))
        rows = self.rows(result['job_id'])
        self.assertEqual([(row['number'], row['level']) for row in rows], [('A/1', ''), ('A/1', 'bad'), ('A/2', 'look')])
        self.assertIn('a.xml', self.one(result['job_id'], 1)['problems'][0]['text'])
        view = self.one(result['job_id'])
        self.assertIn('<h3>Faktura A/1</h3>', view['html'])
        self.assertEqual((view['fields'], view['transfer']['amount'], view['transfer']['title']), ([], '123,00', 'A/1'))

    def test_wrong_types_and_strangers_are_refused(self):
        self.assertEqual(self.given('a.docx', b'x', 400), 'err_invoice_type')
        self.assertEqual(self.call('post', '/api/invoices/read', 404)['code'], 'err_file_missing')
        job_id = self.opened(('a.xml', files.invoice_xml()))['job_id']
        stranger = other_browser(self.app)
        for path in (f'/api/invoices/{job_id}', f'/api/invoices/{job_id}/0'):
            self.assertEqual(stranger.get(path).status_code, 404)
        self.assertEqual(stranger.post(f'/api/invoices/{job_id}/export', json={'format': 'xlsx'}).status_code, 404)
        self.assertEqual(self.call('get', f'/api/invoices/{job_id}/5', 404)['code'], 'err_file_missing')
        self.assertEqual(self.client.get(f'/api/invoices/{job_id}').headers['Cache-Control'], 'no-store')

    def test_accounts_are_kept_only_after_a_click_and_another_one_needs_its_own_consent(self):
        job_id = self.opened(('a.xml', files.invoice_xml('A/1')))['job_id']
        self.assertEqual(self.one(job_id)['history']['state'], 'first')
        self.assertEqual(self.call('get', '/api/invoices/accounts'), {'invoices': 0, 'companies': 0, 'trouble': ''})
        self.assertEqual(self.call('post', f'/api/invoices/{job_id}/remember'), {'kept': 1, 'skipped': 0})
        self.assertEqual(self.one(job_id)['problems'], [])
        other = self.opened(('b.xml', files.invoice_xml('A/2', pay=files.payment(files.OTHER_ACCOUNT))))['job_id']
        view = self.one(other)
        self.assertEqual((view['history']['state'], view['history']['count'], view['problems'][0]['code'], view['transfer']['reason'], view['transfer']['picture']), ('other', 1, 'other_account', 'other_account', ''))
        self.assertIn('Zadzwoń do firmy pod numer, który znasz', view['problems'][0]['text'])
        self.assertEqual(self.call('post', f'/api/invoices/{other}/remember'), {'kept': 0, 'skipped': 1})
        with mock.patch.object(payment, 'KSEF_IN_TITLE', date.max):
            self.assertTrue(self.one(other, more='&known=1')['transfer']['picture'].startswith('data:image/png;base64,'))
        self.assertEqual(self.call('post', f'/api/invoices/{other}/remember', indexes=[0], other=True), {'kept': 1, 'skipped': 0})
        again = self.opened(('c.xml', files.invoice_xml('A/1')))['job_id']
        self.assertEqual(self.one(again)['problems'][0]['code'], 'repeated_saved')
        self.assertEqual(self.call('delete', '/api/invoices/accounts'), {'removed': True})
        self.assertEqual(self.one(again)['history']['state'], 'first')

    def test_a_phone_is_warned_about_another_account_but_learns_nothing_more(self):
        accounts.remember([read_invoice(files.invoice_xml(f'A/{number}'), 'a.xml') for number in (1, 2)])
        self.client = other_browser(self.app)
        changed = files.invoice_xml('A/2', pay=files.payment(files.OTHER_ACCOUNT))
        job_id = self.opened(('a.xml', files.invoice_xml('A/2')), ('b.xml', changed), ('c.xml', files.invoice_xml('A/3', nip=files.FACTOR_NIP)))['job_id']
        same, other, first = (self.one(job_id, index) for index in range(3))
        self.assertEqual([view['history'] for view in (same, other, first)], [{'state': 'same'}, {'state': 'other'}, {'state': 'first'}])
        self.assertEqual((same['problems'], other['transfer']['reason'], other['transfer']['picture']), ([], 'other_account', ''))
        warning = next(problem['text'] for problem in other['problems'] if problem['code'] == 'other_account_far')
        self.assertIn('Zadzwoń do firmy pod numer, który znasz', warning)
        self.assertNotRegex(warning, r'\d')
        self.assertNotIn('repeated_saved', [problem['code'] for problem in other['problems']])
        self.assertEqual(self.rows(job_id)[1]['level'], 'bad')
        with mock.patch.object(payment, 'KSEF_IN_TITLE', date.max):
            self.assertTrue(self.one(job_id, 1, '&known=1')['transfer']['picture'])
        for method, path in (('post', f'/api/invoices/{job_id}/remember'), ('get', '/api/invoices/accounts'), ('delete', '/api/invoices/accounts')):
            self.assertEqual(self.client.open(path, method=method.upper(), json={}).status_code, 403)
        self.assertEqual(accounts.size(), {'invoices': 2, 'companies': 1})

    def test_two_accounts_of_one_company_in_one_batch_are_not_kept_together(self):
        job_id = self.opened(('a.xml', files.invoice_xml('A/1')), ('b.xml', files.invoice_xml('A/2', pay=files.payment(files.OTHER_ACCOUNT))))['job_id']
        self.assertEqual(self.call('post', f'/api/invoices/{job_id}/remember'), {'kept': 1, 'skipped': 1})

    def test_no_text_says_that_an_invoice_is_true_or_an_account_safe(self):
        from app.services.invoices import labels
        for texts in (*labels.TEXTS.values(), *labels.PROBLEMS.values()):
            said = ' '.join(texts.values()).lower()
            for forbidden in ('prawdziwa', 'bezpieczne', 'genuine', 'account is safe', 'echt', 'auténtica'):
                self.assertNotIn(forbidden, said)

    def test_a_paper_invoice_is_checked_field_by_field_before_it_gives_a_code(self):
        job_id = self.opened(('faktura.pdf', files.paper_pdf(files.paper_text())))['job_id']
        view = self.one(job_id)
        fields = {field['name']: field for field in view['fields']}
        self.assertEqual((fields['total']['value'], fields['account']['value'], view['html'], bool(view['file_id'])), ('1230.00', f'PL{files.ACCOUNT}', '', True))
        page = self.client.get(f'/api/anki/sources/{view["file_id"]}/page/1?quote=FV/12/2026')
        self.assertEqual((page.status_code, page.mimetype), (200, 'image/jpeg'))
        address = f'/api/invoices/{job_id}/0'
        self.assertEqual(self.call('patch', address, 400, fields={'total': 'dużo'})['code'], 'err_invoice_value')
        self.assertEqual(self.call('patch', address, fields={'total': '1 231,00'}, ui_language='pl')['transfer']['amount'], '1\xa0231,00')
        self.assertEqual(self.call('patch', address, 400, ksef=KSEF[:-1] + '0')['code'], 'err_invoice_ksef')
        self.assertEqual(self.call('patch', address, ksef=KSEF)['transfer']['ksef'], KSEF)

    def test_without_the_model_xml_works_fully_and_paper_says_what_is_missing(self):
        self.model = 'llm_offline'
        result = self.opened(('a.xml', files.invoice_xml()), ('faktura.pdf', files.paper_pdf(files.paper_text())))
        self.assertEqual((result['count'], result['without_model']), (2, 1))
        self.assertEqual(self.one(result['job_id'])['problems'], [])
        view = self.one(result['job_id'], 1)
        self.assertEqual((view['transfer']['reason'], view['transfer']['picture']), ('check', ''))
        self.assertIn('fields_missing', [problem['code'] for problem in view['problems']])
        self.assertEqual(self.call('post', f'/api/invoices/{result["job_id"]}/remember', indexes=[1]), {'kept': 0, 'skipped': 1})
        self.call('patch', f'/api/invoices/{result["job_id"]}/1', fields={'seller_name': 'Firma', 'seller_nip': files.SELLER_NIP, 'number': 'FV/12/2026'}, confirmed=True)
        self.assertNotEqual(self.one(result['job_id'], 1)['transfer']['reason'], 'check')

    def test_a_ksef_file_cannot_be_changed(self):
        job_id = self.opened(('a.xml', files.invoice_xml()))['job_id']
        self.assertEqual(self.call('patch', f'/api/invoices/{job_id}/0', 400, fields={'total': '1,00'})['code'], 'err_invoice_field')

    def test_excel_has_numbers_dates_and_no_formulas(self):
        evil = '=HYPERLINK("http://x.test","kliknij")'
        job_id = self.opened(('a.xml', files.invoice_xml(evil, name='+48 firma', lines=files.line(1, name='@SUM(A1)', quantity='1.5', price='66.6667'))), ('b.xml', files.correction_xml()))['job_id']
        book = openpyxl.load_workbook(self.download(self.call('post', f'/api/invoices/{job_id}/export', format='xlsx', ui_language='pl')))
        self.assertEqual(book.sheetnames, ['Faktury', 'Pozycje'])
        sheet = book['Faktury']
        rows = [dict(zip([cell.value for cell in sheet[1]], row, strict=True)) for row in sheet.iter_rows(min_row=2)]
        self.assertEqual([(cell.value, cell.data_type) for cell in (rows[0]['Numer'], rows[0]['Sprzedawca'])], [(evil, 's'), ('+48 firma', 's')])
        self.assertEqual([(cell.value, cell.data_type) for cell in (rows[0]['Brutto'], rows[1]['Brutto'])], [(123, 'n'), (-24.6, 'n')])
        self.assertEqual((rows[0]['Data wystawienia'].value, rows[0]['Sprzedawca: NIP'].value), (datetime(2026, 12, 1), files.SELLER_NIP))
        self.assertFalse(any(cell.data_type == 'f' for page in book for row in page.iter_rows() for cell in row))

    def test_the_zip_has_a_pdf_for_every_invoice(self):
        paper = files.paper_pdf(files.paper_text())
        job_id = self.opened(('a.xml', files.invoice_xml('A/1')), ('b.xml', files.invoice_xml('A/1')), ('faktura.pdf', paper))['job_id']
        job = self.waited(self.call('post', f'/api/invoices/{job_id}/export', format='zip', ui_language='pl')['job_id'])
        with zipfile.ZipFile(self.download(job['result'])) as archive:
            names = archive.namelist()
            self.assertEqual((len(names), len(set(names))), (3, 3))
            self.assertEqual(archive.read(names[2]), paper)
            with pymupdf.open(stream=archive.read(names[0])) as doc:
                self.assertIn('Faktura A/1', doc[0].get_text())
        one = self.call('post', f'/api/invoices/{job_id}/export', format='pdf', index=0, ui_language='pl')
        self.assertTrue(self.download(one).read().startswith(b'%PDF'))
        self.assertEqual(self.call('post', f'/api/invoices/{job_id}/export', 400, format='exe')['code'], 'err_invoice_nothing')

    def test_three_hundred_files_take_a_few_seconds(self):
        started = time.perf_counter()
        invoices = [read_invoice(files.invoice_xml(f'A/{number}', lines=files.line(1) * 20, sums={'P_13_1': '2000.00', 'P_14_1': '460.00'}, total='2460.00'), f'{number}.xml') for number in range(300)]
        api_invoices.export.write_excel(str(self.folder / 'x.xlsx'), invoices, {}, 'pl')
        self.assertLess(time.perf_counter() - started, 20)

    def broken(self):
        accounts.clear()
        Path(accounts.path).write_bytes(b'broken')
        accounts.init_app(self.app)

    def test_a_lost_history_is_told_whatever_is_asked_first(self):
        job_id = self.opened(('a.xml', files.invoice_xml()))['job_id']
        ways = {
            'list': lambda: self.rows(job_id), 'one': lambda: self.one(job_id), 'size': lambda: self.call('get', '/api/invoices/accounts'),
            'excel': lambda: self.call('post', f'/api/invoices/{job_id}/export', format='xlsx'), 'remember': lambda: self.client.post(f'/api/invoices/{job_id}/remember', json={}),
        }
        for name, first in ways.items():
            with self.subTest(first=name), mock.patch.object(payment, 'KSEF_IN_TITLE', date.max):
                self.broken()
                first()
                for _turn in range(2):
                    self.assertEqual(self.call('get', f'/api/invoices/{job_id}')['history'], 'lost')
                    self.assertEqual(self.call('get', '/api/invoices/accounts')['trouble'], 'lost')
                    view = self.one(job_id)
                    self.assertEqual((view['history']['state'], view['transfer']['reason'], view['transfer']['picture']), ('lost', 'history_lost', ''))
                self.assertTrue(self.one(job_id, more='&known=1')['transfer']['picture'])
                self.assertEqual(other_browser(self.app).post('/api/invoices/accounts/seen').status_code, 403)
                self.call('post', '/api/invoices/accounts/seen')
                self.assertEqual((self.call('get', f'/api/invoices/{job_id}')['history'], self.one(job_id)['history']['state']), ('', 'first'))
                self.assertTrue(self.one(job_id)['transfer']['picture'])

    def test_a_phone_is_told_that_the_history_is_lost(self):
        self.broken()
        self.client = other_browser(self.app)
        job_id = self.opened(('a.xml', files.invoice_xml()))['job_id']
        self.assertEqual((self.one(job_id)['history'], self.call('get', f'/api/invoices/{job_id}')['history']), ({'state': 'lost'}, 'lost'))


if __name__ == '__main__':
    unittest.main()
