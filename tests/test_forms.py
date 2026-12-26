import json
import logging
import os
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from app import create_app
from app.config import Config
from app.routes.api_common import conversion_jobs
from app.services import ownership
from app.services.database import database
from app.services.finder import finder
from app.services.forms import checks, fill, meaning, pdf, values
from app.services.forms.fields import Field
from app.services.forms.profile import all_details, checked_profile, problems, profiles
from app.services.reviews import reviews
from app.services.steps.core import Context
from app.utils.client import LOCAL_OWNER
from app.utils.exceptions import CodedError
from tests import other_browser
from tests.form_files import IBAN, ME, NIP, PESEL, SECRETS, SPOUSE, SPOUSE_PESEL, ink_in, sideways, tax_form, text_in
from tests.test_steps import StepsCase

MARKS = ('account', 'signature', 'consent')


class FormCase(StepsCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(reviews.delete_all, LOCAL_OWNER)
        self.addCleanup(profiles.clear)

    def save_details(self, *people):
        return self.call('put', '/api/forms/profile', profiles=list(people or (ME, SPOUSE)))['profiles']

    def waited(self, job_id, client=None):
        end = time.time() + 60
        while time.time() < end:
            job = (client or self.client).get(f'/api/{"status" if conversion_jobs.get(job_id, {}).get("file_type") == "steps" else "anki/jobs"}/{job_id}').get_json()['data']
            if job['status'] != 'processing':
                return job
            time.sleep(0.02)
        self.fail('The job did not finish')

    def filled(self, path, **options):
        file_id = self.upload(options.pop('name', 'zeznanie.pdf'), Path(path).read_bytes())
        job = self.waited(self.call('post', '/api/forms/fill', file_id=file_id, **{'profile': 'me', 'ui_language': 'pl', **options})['job_id'])
        self.assertEqual(job['status'], 'completed', job)
        return job['reviews'][0]['id']

    def items(self, review_id):
        return self.call('get', f'/api/reviews/{review_id}')['items']

    def by_label(self, review_id):
        return {(item['group'], re.sub(r'^\d+\. ', '', item['label'])): item for item in self.items(review_id)}

    def change(self, review_id, *changes):
        return self.call('post', f'/api/reviews/{review_id}/items', changes=list(changes))

    def applied(self, review_id):
        return self.waited(self.call('post', f'/api/reviews/{review_id}/apply', ui_language='pl')['job_id'])

    def made(self, review_id):
        job = self.applied(review_id)
        self.assertEqual(job['status'], 'completed', job)
        answer = self.client.get(job['result']['download_url'])
        path = self.folder / f'wynik{len(os.listdir(self.folder))}{os.path.splitext(job["result"]["filename"])[1]}'
        path.write_bytes(answer.data)
        answer.close()
        return str(path), job['result']['filename']


class MeaningTest(unittest.TestCase):
    def test_labels_of_official_forms_are_understood(self):
        expected = {
            '10. Nazwisko': ('surname',), 'Pierwsze imię': ('first_name',), 'Imię i nazwisko': ('full_name',), 'Nazwisko rodowe': ('maiden_name',), 'Imię ojca': ('father_name',),
            'Numer PESEL': ('pesel',), 'Data urodzenia (dzień - miesiąc - rok)': ('birth_date',), 'Kod pocztowy': ('postcode',), 'Nr domu': ('house',), 'Ulica': ('street',),
            'Urząd skarbowy, do którego adresowane jest zeznanie': ('tax_office',), 'Numer rachunku bankowego': ('iban',), 'Adres e-mail': ('email',), 'Numer telefonu': ('phone',),
            'First name': ('first_name',), 'Date of birth': ('birth_date',), 'Vorname': ('first_name',), 'Geburtsdatum': ('birth_date',), 'Apellidos': ('surname',), 'Fecha de nacimiento': ('birth_date',),
            'Kwota zwrotu': (), 'Uwagi': (), 'Data': (), 'Miejscowość i data': (), 'Nazwisko rodowe matki': (), 'Poprzednie nazwisko': (), '1': (),
        }
        self.assertEqual({label: meaning.keys_of(label)[0] for label in expected}, expected)
        self.assertEqual(meaning.keys_of('1. Identyfikator podatkowy NIP / numer PESEL podatnika'), (('nip', 'pesel'), True))

    def test_the_owner_of_a_section_is_known(self):
        for texts, person in (
                (['C.1. Dane podatnika', 'Nazwisko'], 'self'), (['C.2. Dane małżonka', 'Nazwisko'], 'spouse'), (['Dane dziecka', 'PESEL'], 'child'), (['Adres do doręczeń', 'Ulica'], 'other'),
                (['Dane pełnomocnika', 'Imię'], 'other'), (['Spouse', 'Surname'], 'spouse'), (['Ehegatte', 'Vorname'], 'spouse'), ([], 'self')):
            self.assertEqual(meaning.person_of(texts), person, texts)

    def test_numbers_are_checked(self):
        for check, good, bad in (
                (checks.is_pesel, PESEL, '44051401459'), (checks.is_pesel, SPOUSE_PESEL, '99999999999'), (checks.is_nip, '526-104-08-28', '5261040829'),
                (checks.is_iban, IBAN, IBAN[:-1] + '5'), (checks.is_iban, IBAN[2:], '61109010140000071219812875'), (checks.is_date, '14.05.1944', '31.02.2000')):
            self.assertEqual((check(good), check(bad)), (True, False), good)
        self.assertEqual(checks.date_of_pesel(PESEL).isoformat(), '1944-05-14')
        self.assertFalse(checks.is_iban('ż' * 26))

    def test_a_value_takes_the_shape_of_its_field(self):
        comb = lambda cells, label='': Field('f', 'text', cells=cells, label=label)
        plain = lambda label='': Field('f', 'text', label=label)
        cases = (
            (comb(8), 'birth_date', '1944-05-14', '14051944'), (comb(8, 'Data (rrrr-mm-dd)'), 'birth_date', '1944-05-14', '19440514'), (plain(), 'birth_date', '1944-05-14', '14.05.1944'),
            (comb(26), 'iban', IBAN, IBAN[2:]), (comb(28), 'iban', IBAN, IBAN), (plain(), 'iban', IBAN, 'PL61 1090 1014 0000 0712 1981 2874'), (comb(5), 'postcode', '00-950', '00950'),
            (comb(6), 'postcode', '00-950', '00-950'), (comb(10), 'nip', '526-104-08-28', '5261040828'), (comb(20), 'surname', 'Łącka-Próbna', 'Łącka-Próbna'),
        )
        for field, key, value, written in cases:
            self.assertEqual(values.written(field, values.shown(field, key, value)), written, (field.cells, key))

    def test_a_number_is_written_as_in_the_source(self):
        field = Field('f1', 'text', label='Length')
        for value, quote, expected in (
            ('7.4', 'Length: 7.4 m', '7.4'), ('7.4', 'Długość 7,4 m', '7,4'), ('120.5', 'Kwota: 120,50 zł', '120,50'), ('120.50', 'Total 120.50', '120.50'),
            ('1234.5', '1 234,5 zł', '1234,50'), ('7.4', 'wersja 17.42 i 7.4.1', '7,40'), ('38', '38 m', '38'),
        ):
            with self.subTest(quote):
                self.assertEqual(values.for_field(field, value, 'number', quote), expected)

    def test_one_line_answers_stand_in_the_middle_of_their_box(self):
        for text, height, expected in (('Nora Fielding', 31, False), ('Nora Fielding', 60, True), ('Nora\nFielding', 31, True), ('Nora Fielding ' * 12, 31, True), ('Nora Fielding ' * 12, 20, False)):
            with self.subTest((len(text), height)):
                self.assertEqual(pdf.needs_lines(text, pymupdf.Rect(0, 0, 200, height)), expected)

    def test_details_are_completed_only_from_numbers_that_are_right(self):
        person = checked_profile(ME)
        self.assertEqual({key: all_details(person)[key] for key in ('birth_date', 'address', 'full_name')},
                         {'birth_date': '1944-05-14', 'address': 'Zmyślona 7a/12, 00-950 Wymyślin', 'full_name': 'Żaneta Łącka-Próbna'})
        wrong = checked_profile({**ME, 'details': {**ME['details'], 'pesel': '44051401459', 'nip': '1'}})
        self.assertEqual(problems(wrong), ['pesel', 'nip'])
        self.assertFalse({'pesel', 'nip', 'birth_date'} & set(all_details(wrong)))
        self.assertEqual(problems(checked_profile({**ME, 'details': {'pesel': PESEL, 'birth_date': '1950-01-01'}})), ['birth_date'])


class ProfileFormTest(FormCase):
    def test_own_details_go_to_the_right_person(self):
        self.save_details()
        for fields in (True, False):
            found = self.by_label(self.filled(tax_form(self.folder / f'form{fields}.pdf', fields)))
            own, other = 'C.1. Dane podatnika', 'C.2. Dane małżonka'
            expected = {'Nazwisko': 'Łącka-Próbna', 'Pierwsze imię': 'Żaneta', 'Data urodzenia (dzień - miesiąc - rok)': '14.05.1944', 'Numer PESEL': PESEL, 'Ulica': 'Zmyślona',
                        'Numer domu': '7a', 'Numer lokalu': '12', 'Miejscowość': 'Wymyślin', 'Kod pocztowy': '00-950'}
            self.assertEqual({label: (found[own, label]['value'], found[own, label]['unsure']) for label in expected}, {label: (value, False) for label, value in expected.items()})
            self.assertEqual([(found[other, label]['value'], found[other, label]['unsure'], found[other, label]['reason']) for label in ('Nazwisko', 'Pierwsze imię', 'Numer PESEL')],
                             [('Udawany', True, 'person'), ('Błażej', True, 'person'), (SPOUSE_PESEL, True, 'person')])
            self.assertEqual([item['value'] for item in found.values() if item['label'].endswith(('Kwota zwrotu', 'Uwagi', 'Data'))], ['', '', ''])

    def test_a_spouse_without_saved_details_stays_empty(self):
        self.save_details(ME)
        found = self.by_label(self.filled(tax_form(self.folder / 'form.pdf')))
        self.assertEqual({item['value'] for (group, _label), item in found.items() if 'małżonka' in group}, {''})

    def test_account_signature_and_consent_need_their_own_answer(self):
        self.save_details()
        for fields in (True, False):
            review_id = self.filled(tax_form(self.folder / f'form{fields}.pdf', fields))
            marked = {item['reason']: item for item in self.items(review_id) if item['reason'] in MARKS}
            self.assertEqual(set(marked), set(MARKS))
            self.assertTrue(all(item['unsure'] for item in marked.values()))
            self.assertEqual((marked['consent']['value'], marked['signature']['value'], marked['account']['value'][:4]), ('', '', 'PL61'))
            accepted = {item['id'] for item in self.call('post', f'/api/reviews/{review_id}/accept')['items']}
            self.assertFalse(accepted & {item['id'] for item in marked.values()})
            text = text_in(self.made(review_id)[0])
            self.assertIn('Łącka-Próbna', text)
            self.assertNotIn('1090', text)

    def test_nothing_is_written_without_a_decision(self):
        self.save_details()
        source = tax_form(self.folder / 'form.pdf')
        before = Path(source).read_bytes()
        review_id = self.filled(source)
        job = self.applied(review_id)
        self.assertEqual((job['status'], job['error']['code'] if 'error' in job else job.get('error_code')), ('failed', 'err_form_nothing'))
        found = self.by_label(review_id)
        self.change(review_id, {'id': found['C.1. Dane podatnika', 'Pierwsze imię']['id'], 'state': 'accepted'}, {'id': found['C.1. Dane podatnika', 'Nazwisko']['id'], 'state': 'rejected'})
        path, name = self.made(review_id)
        with pymupdf.open(path) as doc:
            self.assertEqual([widget.field_value for page in doc for widget in page.widgets() if widget.field_value not in ('', 'Off', None)], ['Żaneta'])
        self.assertRegex(name, r'^zeznanie_wypelniony(_\d+)?\.pdf$')
        self.assertEqual(Path(source).read_bytes(), before)

    def test_accepted_values_are_visible_in_their_places(self):
        self.save_details()
        straight = tax_form(self.folder / 'flat.pdf', False)
        for source, flat in ((tax_form(self.folder / 'fields.pdf'), False), (straight, False), (straight, True), (sideways(straight, self.folder / 'turned.pdf'), True)):
            review_id = self.filled(source, flat=flat)
            found = [item for item in self.items(review_id) if item['value']]
            self.change(review_id, *({'id': item['id'], 'state': 'accepted'} for item in found))
            path, _name = self.made(review_id)
            for item in found:
                self.assertGreater(ink_in(path, item['target']['box']), 15, (source, item['label']))
            with pymupdf.open(path) as doc:
                self.assertEqual(any(True for _ in doc[0].widgets()), not flat)
            text = re.sub(r'\s', '', text_in(path))
            for value in ('Żaneta', 'Łącka-Próbna', PESEL, '14051944', 'Błażej', '61109010140000071219812874'):
                self.assertIn(value, text, source)

    def test_a_ticked_consent_and_a_corrected_value_are_written(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        found = {item['reason'] or item['label']: item for item in self.items(review_id)}
        street = next(item for item in self.items(review_id) if item['label'].endswith('Ulica'))
        self.change(review_id, {'id': found['consent']['id'], 'state': 'edited', 'answer': 'on'}, {'id': street['id'], 'state': 'edited', 'answer': 'Świętej Próby'})
        with pymupdf.open(self.made(review_id)[0]) as doc:
            values_of = {widget.field_name: widget.field_value for widget in doc[0].widgets()}
        self.assertEqual((values_of['pole17'], values_of['pole5']), ('Yes', 'Świętej Próby'))

    def test_a_value_that_does_not_fit_is_refused_without_showing_it(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        pesel = self.by_label(review_id)['C.1. Dane podatnika', 'Numer PESEL']
        self.change(review_id, {'id': pesel['id'], 'state': 'edited', 'answer': '4405140145812345'})
        job = self.applied(review_id)
        self.assertEqual(job['status'], 'failed')
        self.assertIn('err_form_too_long', json.dumps(job))
        self.assertIn('PESEL', json.dumps(job))
        self.assertNotIn('44051401458', json.dumps(job))

    def test_forms_that_cannot_be_filled_are_explained(self):
        def dynamic(doc):
            xfa = doc.get_new_xref()
            doc.update_object(xfa, '<<>>')
            doc.update_stream(xfa, b'<xdp/>')
            doc.xref_set_key(doc.pdf_catalog(), 'AcroForm', f'<</Fields [] /XFA {xfa} 0 R>>')
        cases = (('xfa', dynamic, {}, 'err_form_xfa'), ('empty', lambda doc: None, {}, 'err_form_no_fields'),
                 ('locked', lambda doc: None, {'encryption': pymupdf.PDF_ENCRYPT_AES_256, 'user_pw': 'x', 'owner_pw': 'y'}, 'err_pdf_password'))
        for name, prepare, saving, code in cases:
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 50), 'Please wait...')
                prepare(doc)
                doc.save(self.folder / f'{name}.pdf', **saving)
            with self.assertRaises(CodedError) as failed:
                fill.read_pdf_form(str(self.folder / f'{name}.pdf'), 'a.pdf', Context(str(self.folder)))
            self.assertEqual(failed.exception.code, code)


class PrivacyTest(FormCase):
    def stored(self):
        for folder, _folders, names in os.walk(self.app.config['DATA_FOLDER']):
            for name in names:
                path = os.path.join(folder, name)
                yield path, Path(path).read_bytes()

    def assert_clean(self, data, where):
        for secret in SECRETS:
            for form in {secret.encode(), json.dumps(secret)[1:-1].encode(), json.dumps(secret).encode('utf-16-le')[2:-2]}:
                self.assertNotIn(form, data, where)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows protects the details')
    def test_details_are_encrypted_in_every_stored_file(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        street = next(item for item in self.items(review_id) if item['label'].endswith('Ulica'))
        self.change(review_id, {'id': street['id'], 'state': 'edited', 'answer': 'Zmyślona Nowa'})
        finder.sync(LOCAL_OWNER, now=True)
        database.renew_copies()
        copies = [path for path, _data in self.stored() if 'backups' in path]
        self.assertTrue(copies)
        for path, data in self.stored():
            self.assert_clean(data, path)
        self.assertEqual(next(item['answer'] for item in self.items(review_id) if item['id'] == street['id']), 'Zmyślona Nowa')

    def test_details_are_never_in_logs_errors_or_names(self):
        earlier = set(conversion_jobs)
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug('begin')
            self.save_details()
            for name in ('app.services.forms.fill.items_of', 'app.services.forms.review.fill.write_pdf'):
                target, error = name, ValueError(' '.join(SECRETS))
                file_id = self.upload('zeznanie.pdf', Path(tax_form(self.folder / 'form.pdf')).read_bytes())
                if name.endswith('items_of'):
                    with mock.patch(target, side_effect=error):
                        job = self.waited(self.call('post', '/api/forms/fill', file_id=file_id, profile='me')['job_id'])
                else:
                    review_id = self.filled(self.folder / 'form.pdf')
                    self.call('post', f'/api/reviews/{review_id}/accept')
                    with mock.patch(target, side_effect=error):
                        job = self.applied(review_id)
                self.assertEqual(job['status'], 'failed')
                self.assertIn('err_form_failed', json.dumps(job))
                self.assert_clean(json.dumps(job).encode(), name)
            self.made(review_id)
        self.assertIn('ValueError', ' '.join(logs.output))
        self.assert_clean('\n'.join(logs.output).encode(), 'logs')
        self.assert_clean(repr([job for job_id, job in conversion_jobs.items() if job_id not in earlier]).encode(), 'jobs')
        self.assert_clean(self.client.get('/api/jobs').data, 'job list')
        self.assert_clean('\n'.join(name for folder in ('DATA_FOLDER', 'OUTPUT_FOLDER', 'UPLOAD_FOLDER') for _path, _folders, names in os.walk(self.app.config[folder]) for name in names).encode(), 'names')

    def test_a_phone_and_an_extension_never_see_the_details(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        phone = other_browser(self.app)
        extension = {'Origin': 'chrome-extension://' + 'a' * 32}
        for method in ('get', 'put', 'delete'):
            self.assertEqual(getattr(phone, method)('/api/forms/profile', json={'profiles': []}).status_code, 403)
            self.assertEqual(getattr(self.client, method)('/api/forms/profile', json={'profiles': []}, headers=extension).status_code, 403)
        for address in (f'/api/reviews/{review_id}', f'/api/reviews/{review_id}/items/f1/place', f'/api/reviews/{review_id}/files/form/page/1'):
            self.assertEqual(phone.get(address).status_code, 404)
        with mock.patch('app.utils.network.extensions.accepts', return_value=True):
            self.assertEqual(self.client.get(f'/api/reviews/{review_id}', headers=extension).get_json()['error']['code'], 'err_access_local_only')
        with open(self.folder / 'form.pdf', 'rb') as handle:
            file_id = phone.post('/api/upload', data={'file': (handle, 'form.pdf')}, content_type='multipart/form-data').get_json()['data']['file_id']
        self.assertEqual(phone.post('/api/forms/fill', json={'file_id': file_id, 'profile': 'me'}).get_json()['error']['code'], 'err_access_local_only')
        job = self.waited(phone.post('/api/forms/fill', json={'file_id': file_id}).get_json()['data']['job_id'], phone)
        body = phone.get(f'/api/reviews/{job["reviews"][0]["id"]}').data
        self.assert_clean(body, 'phone')
        self.assertEqual(len(profiles.load()), 2)

    def test_an_unreadable_file_is_put_aside_and_never_overwritten(self):
        self.save_details()
        Path(profiles.path).write_bytes(b'broken')
        self.assertEqual(self.call('get', '/api/forms/profile', 400)['code'], 'err_form_details_lost')
        self.assertEqual([data for path, data in self.stored() if path.endswith('.unreadable')], [b'broken'])
        self.assertEqual(self.call('get', '/api/forms/profile')['profiles'], [])

    def test_details_survive_a_restart_and_go_away_with_all_data(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        folders = {name: self.app.config[name] for name in ('UPLOAD_FOLDER', 'OUTPUT_FOLDER', 'DATA_FOLDER')}
        self.client = create_app(type('SameFolders', (Config,), folders)).test_client()
        self.assertEqual(self.call('get', '/api/forms/profile')['profiles'][0]['details']['pesel'], PESEL)
        self.assertEqual(self.by_label(review_id)['C.1. Dane podatnika', 'Numer PESEL']['value'], PESEL)
        with mock.patch('app.routes.api_jobs.delete_cookies', return_value=0):
            self.assertTrue(self.call('delete', '/api/data')['details'])
        self.assertFalse(os.path.exists(profiles.path))

    def test_a_list_moves_with_its_owner(self):
        self.save_details()
        review_id = self.filled(tax_form(self.folder / 'form.pdf'))
        reviews.write('UPDATE reviews SET owner = ?', 'old-phone')
        ownership.adopt('old-phone', LOCAL_OWNER)
        self.assertEqual(self.by_label(review_id)['C.1. Dane podatnika', 'Numer PESEL']['value'], PESEL)

    def test_wrong_details_are_refused(self):
        for wrong in (None, [{}], [{'relation': 'self', 'details': {}}] * 21, [ME, ME]):
            self.assertEqual(self.call('put', '/api/forms/profile', 400, profiles=wrong)['code'], 'err_form_details')
        saved = self.save_details({'relation': 'self', 'details': {'surname': ' Kot  Próbny ', 'nip': '123', 'unknown': 'x', 'pesel': 5}})
        self.assertEqual((saved[0]['details'], saved[0]['wrong']), ({'surname': 'Kot Próbny', 'nip': '123'}, ['nip']))
        self.assertNotIn(NIP, json.dumps(saved))


if __name__ == '__main__':
    unittest.main()
