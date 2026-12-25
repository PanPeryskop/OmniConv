import json
import os
import tempfile
import time
import unittest
from datetime import datetime

import pymupdf
import openpyxl

from app import create_app
from app.services import file_table, pdf_compare, personal_data
from tests import other_browser
from tests.test_anki import FakeModel

LINES = [f'To jest akapit numer {number} opisujący warunki współpracy stron umowy w szczególe {number * 7}.' for number in range(1, 60)]


def pdf(folder, name, lines, header=None, per_page=30):
    path = os.path.join(folder, name)
    with pymupdf.open() as doc:
        for start in range(0, len(lines), per_page):
            page = doc.new_page()
            if header:
                page.insert_text((60, 30), header, fontsize=9)
            page.insert_text((300, 820), str(start // per_page + 1), fontsize=9)
            for row, line in enumerate(lines[start:start + per_page]):
                page.insert_text((60, 90 + row * 22), line, fontsize=10)
        doc.save(path)
    return path


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))

    def compare(self, before, after, **options):
        return pdf_compare.compare(pdf(self.folder, 'a.pdf', before, **options), pdf(self.folder, 'b.pdf', after, **options))

    def test_same_files_have_no_changes(self):
        result = self.compare(LINES, LINES)
        self.assertEqual((result['changes'], result['same']), ([], 1.0))

    def test_changes_are_named_and_placed(self):
        after = list(LINES)
        after[4] = after[4].replace('strony', 'x').replace('numer', 'nr')
        after.insert(10, 'Termin wynosi 14 dni.')
        del after[40]
        result = self.compare(LINES, after)
        self.assertEqual(result['counts'], {'changed': 1, 'added': 1, 'removed': 1})
        changed, added, removed = result['changes']
        self.assertEqual((changed['before'], changed['after']), ('numer', 'nr'))
        self.assertEqual((added['after'], added['left']), ('Termin wynosi 14 dni.', []))
        self.assertEqual([place['page'] for place in removed['left']], [1])
        self.assertTrue(all(0 <= edge <= 1 for edge in added['right'][0]['box']))

    def test_moved_text_is_one_change(self):
        after = list(LINES)
        after.insert(50, after.pop(3))
        self.assertEqual(self.compare(LINES, after)['counts'], {'moved': 1})

    def test_page_numbers_and_running_headers_do_not_count(self):
        lines = LINES * 3
        self.assertEqual(self.compare(lines, ['Nowy wstep do umowy.', *lines], header='Umowa 12/2026')['counts'], {'added': 1})

    def test_changed_header_is_shown_once(self):
        first = pdf(self.folder, 'a.pdf', LINES * 3, header='Umowa 12/2026')
        second = pdf(self.folder, 'b.pdf', LINES * 3, header='Umowa 15/2026')
        changes = pdf_compare.compare(first, second)['changes']
        self.assertEqual([(item['before'], item['after']) for item in changes], [('12/2026', '15/2026')])

    def test_new_picture_is_found(self):
        paths = [pdf(self.folder, name, LINES[:20]) for name in ('a.pdf', 'b.pdf')]
        picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 80), False)
        picture.clear_with(40)
        with pymupdf.open(paths[1]) as doc:
            doc[0].insert_image(pymupdf.Rect(100, 600, 300, 800), pixmap=picture)
            doc.saveIncr()
        self.assertEqual(pdf_compare.compare(*paths)['counts'], {'picture_added': 1})


class TableTest(unittest.TestCase):
    def test_numbers_and_dates_are_checked_against_the_file(self):
        shown = [{'file': 'f.pdf', 'file_id': 'x', 'page': 2, 'unit': 2, 'chapter': '', 'text': 'Do zapłaty: 1 234,50 zł. Data wystawienia: 5.03.2026 r.', 'time': None}]
        cell = lambda **values: file_table.checked_cell({'value': '', 'kind': 'number', 'unit': '', 'quote': '', 'passage': 1, **values}, shown)
        good = cell(value='1234.50', unit='PLN', quote='Do zapłaty: 1 234,50 zł')
        self.assertEqual((good['value'], good['kind'], good['unsure'], good['place']['page']), ('1234.5', 'number', False, 2))
        self.assertTrue(cell(value='9999', quote='Do zapłaty: 1 234,50 zł')['unsure'])
        self.assertFalse(cell(value='2026-03-05', kind='date', quote='Data wystawienia: 5.03.2026')['unsure'])
        self.assertTrue(cell(value='2026-04-06', kind='date', quote='Data wystawienia: 5.03.2026')['unsure'])
        self.assertTrue(cell(value='Firma', kind='text', quote='Czegoś takiego tu nie ma')['unsure'])

    def test_a_date_needs_its_day_month_and_year(self):
        for value, quote, wanted in (
            ('2026-03-05', 'Termin: 5.03.2026', True), ('2026-04-05', 'Termin: 5.03.2026', False), ('2026-03-05', 'dnia 05-03-2026 r.', True), ('2026-03-05', 'Data: 2026-03-05', True),
            ('2026-05-03', 'Data: 2026-03-05', False), ('2026-03-05', '5 marca 2026 r.', True), ('2026-04-05', '5 marca 2026 r.', False), ('2026-03-05', 'March 5th, 2026', True),
            ('2026-05-05', 'March 5th, 2026', False), ('2026-03-05', 'den 5. März 2026', True), ('2026-05-05', 'den 5. März 2026', False), ('2026-03-05', '5 de marzo de 2026', True),
            ('2026-05-05', '5 de marzo de 2026', False), ('2026-09-07', '7 wrz 2026', True), ('2026-12-24', '24. Dez. 2026', True), ('2026-01-09', '9 ene 2026', True), ('2026-08-09', '9 Aug 26', True),
            ('2026-03-05', '05/03/2026', True), ('2026-03-25', '3/25/2026', True), ('2026-05-03', '05/03/2026', False), ('2026-03-05', '5 III 2026', True), ('2026-04-05', '5 III 2026', False),
            ('2026-03-05', '5-7.03.2026', True), ('2026-03-05', 'od 5 do 7 marca 2026', True), ('2026-04-05', 'od 5 marca do 7 kwietnia 2026', False), ('2026-04-07', 'od 5 marca do 7 kwietnia 2026', True),
            ('2026-03-01', '01.03.–31.03.2026', True), ('2026-08-05', 'rozpoczyna się 5 marca 2026', False), ('2025-03-05', '5 marca 2026', False), ('2026-03-15', '5 marca 2026', False),
            ('2026-03-05', 'marzec 2026', False), ('2026-05-04', 'May 4, 2026', True), ('2026-03-05', '5.3.26', True), ('2026-04-07', 'March 5 to April 7, 2026', True), ('2026-04-05', 'March 5 to April 7, 2026', False),
        ):
            with self.subTest(value=value, quote=quote):
                self.assertIs(file_table.confirmed(value, 'date', quote), wanted)

    def test_a_short_quote_is_a_whole_number_in_the_file(self):
        shown = [{'file': 'f.pdf', 'file_id': 'x', 'page': 2, 'unit': 2, 'chapter': '', 'text': 'Razem do zapłaty: 150 zł brutto', 'time': None}]
        cell = lambda value, quote: file_table.checked_cell({'value': value, 'kind': 'number', 'unit': 'PLN', 'quote': quote, 'passage': 1}, shown)
        self.assertFalse(cell('150', '150 zł')['unsure'])
        self.assertTrue(cell('50', '50 zł')['unsure'])

    def test_no_digit_is_lost_or_trusted_blindly(self):
        def seen(value, quote):
            shown = [{'text': quote, 'file': 'a', 'file_id': 'a', 'unit': 1, 'page': 1, 'chapter': '', 'parts': None}]
            cell = file_table.checked_cell({'value': value, 'kind': 'number', 'unit': '', 'quote': quote, 'passage': 1}, shown)
            return cell['value'], cell['kind'], cell['unsure']
        self.assertEqual(seen('123456789.12', 'Razem 123 456 789,12 PLN'), ('123456789.12', 'number', False))
        self.assertEqual(seen('12345678901.5', '12 345 678 901,50'), ('12345678901.5', 'number', False))
        self.assertEqual(seen('1500.00', '1 500,00 zl'), ('1500', 'number', False))
        self.assertEqual(seen('0.5', 'stawka 0,50'), ('0.5', 'number', False))
        self.assertEqual(seen('0', 'zostalo 0'), ('0', 'number', False))
        self.assertEqual(seen('12.99', 'cena 12,50'), ('12.99', 'number', True))
        self.assertEqual(seen('0.75', 'stawka 0,25'), ('0.75', 'number', True))
        self.assertEqual(seen('0012345', 'nr 0012345'), ('0012345', 'text', False))
        self.assertEqual(seen('12105000861000009078801234', '12 1050 0086 1000 0090 7880 1234'), ('12105000861000009078801234', 'text', False))

    def test_only_a_whole_number_from_the_quote_counts(self):
        for value, quote, wanted in (
            ('12.5', '125 zl', False), ('120', '1200 zl', False), ('99', 'kwota 1999', False), ('5', '15 szt.', False), ('12', '12,50', False), ('1250', '12,50', False),
            ('1234', '1.234 EUR', True), ('1200', '1.200,00', True), ('1234567.89', '1,234,567.89', True), ('1500', '2 x 1 500 zl', True), ('100', '2 100 zl', True),
            ('12', 'FV/12/2026', True), ('-5', '\u22125 C', True), ('23', 'VAT 23%.', True), ('0.00001', '0,00001', True), ('0', '0,00', True), ('7', 'brak', False),
        ):
            with self.subTest(value=value, quote=quote):
                self.assertIs(file_table.confirmed(value, 'number', quote), wanted)

    def test_small_and_exact_numbers_are_shown_in_full(self):
        cell = file_table.checked_cell({'value': '0,00001', 'kind': 'number', 'unit': '', 'quote': '', 'passage': 0}, [])
        self.assertEqual(cell['value'], '0.00001')
        sheet = openpyxl.Workbook().active
        for name, value, unit, wanted in (('A1', '0.125', 'kg', '#,##0.00# "kg"'), ('A2', '1234.5', 'PLN', '#,##0.00 "PLN"'), ('A3', '7', '', '#,##0'), ('A4', '7', 'EUR', '#,##0.00 "EUR"')):
            file_table.fill(sheet[name], value, 'number', unit)
            self.assertEqual(sheet[name].number_format, wanted)

    def test_excel_has_values_places_and_no_formulas(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 't.xlsx')
            cell = lambda value, kind='text', unit='': {'value': value, 'kind': kind, 'unit': unit, 'quote': f'Cytat {value}', 'place': {'page': 3}, 'unsure': kind == 'text'}
            rows = [{'file': '=evil.pdf', 'cells': [cell('2026-03-05', 'date'), cell('1234.5', 'number', 'PLN'), cell('=HYPERLINK("http://x")')]}]
            file_table.write_table(path, ['Data', 'Kwota', '=Sprzedawca'], rows, 'pl')
            book = openpyxl.load_workbook(path)
            sheet, sources = book['Tabela'], book['Źródła']
            self.assertEqual((sheet['B2'].value, sheet['C2'].value), (datetime(2026, 3, 5), 1234.5))
            self.assertEqual({sheet[name].data_type for name in ('A2', 'D1', 'D2')}, {'s'})
            self.assertIn('Źródła', sheet['C2'].hyperlink.location or sheet['C2'].hyperlink.target)
            self.assertEqual([item.value for item in sources[3]], ['=evil.pdf', 2, 'Kwota', 'strona 3', 'Cytat 1234.5'])
            book.close()


class PersonalDataTest(unittest.TestCase):
    def test_addresses_are_found(self):
        pattern = personal_data.PATTERNS['address'][0]
        for text in ('ul. Długa 12/4', 'ul. Jana Pawła II 5a, 00-950 Warszawa', 'al. Niepodległości 124 m. 3', '30-059 Kraków', 'Hauptstraße 12, 10115 Berlin'):
            self.assertEqual(pattern.search(f'Adres: {text}.').group(0), text)
        for text in ('Art. 12 ustawy', 'strona 12-345', 'w dniach 10-120'):
            self.assertIsNone(pattern.search(text))


class AddressTest(unittest.TestCase):
    def test_capitals_and_other_forms(self):
        for text in ('Ul. Długa 5, 00-238 Warszawa', 'UL. DŁUGA 5/7', 'Al. Jerozolimskie 100', 'przy ulicy Długiej 5', 'na placu Zbawiciela 2', 'Os. Tysiąclecia 14 m. 3'):
            found = personal_data.PATTERNS['address'][0].search(text)
            self.assertTrue(found and found[0][-1].isalnum() and ('00-238' not in text or found[0] == text), (text, found))
        for text in ('Umowa nr 5 z dnia 3 maja', 'na osiedlu mieszka około 300 osób', 'plac zabaw ma 20 metrów', 'przy tej ulicy rośnie ponad 100 drzew'):
            self.assertIsNone(personal_data.PATTERNS['address'][0].search(text), text)
        for text in ('ULICA DŁUGA 5', 'ulica długa 5', 'alei 3 Maja 5', 'placu Trzech Krzyży 3'):
            self.assertEqual(personal_data.PATTERNS['address'][0].search(f'Adres: {text}.')[0], text)

    def test_strange_text_does_not_stop_the_search(self):
        begun = time.time()
        for text in ('A-' * 20000, 'ul. ' + 'a ' * 20000, 'A' * 40000):
            personal_data.PATTERNS['address'][0].findall(text)
        self.assertLess(time.time() - begun, 1)


class DocumentRoutesTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix='documents_', ignore_cleanup_errors=True))
        self.folder = folder
        self.client = create_app().test_client()

    def upload(self, path):
        with open(path, 'rb') as handle:
            return self.client.post('/api/upload', data={'file': (handle, os.path.basename(path))}).get_json()['data']['file_id']

    def result(self, answer):
        body = answer.get_json()
        self.assertTrue(body['success'], body)
        for _ in range(600):
            job = self.client.get(f'/api/anki/jobs/{body["data"]["job_id"]}').get_json()['data']
            if job['status'] != 'processing':
                self.assertEqual(job['status'], 'completed', job)
                return job['result']
            time.sleep(0.05)
        self.fail('The job did not finish')

    def test_two_files_are_compared(self):
        left, right = (self.upload(pdf(self.folder, name, lines)) for name, lines in (('stara.pdf', LINES), ('nowa.pdf', LINES[:-1])))
        result = self.result(self.client.post('/api/compare', json={'left': left, 'right': right}))
        self.assertEqual((result['counts'], result['left']['name'], result['right']['file_id']), ({'removed': 1}, 'stara.pdf', right))

    def test_foreign_files_stay_closed(self):
        file_id = self.upload(pdf(self.folder, 'a.pdf', LINES[:3]))
        other = other_browser(self.client.application)
        for path, body in (('/api/compare', {'left': file_id, 'right': file_id}), ('/api/table', {'file_ids': [file_id], 'columns': ['data']}), ('/api/pdf/private', {'file_id': file_id, 'kinds': ['pesel']})):
            self.assertEqual(other.post(path, json=body).status_code, 404)

    def test_a_table_is_made_from_files(self):
        files = [self.upload(pdf(self.folder, f'faktura{number}.pdf', ['Sprzedawca: Biuro Nowak', f'Do zaplaty: {number}00,50 zl'])) for number in (1, 2)]
        answer = lambda number: json.dumps({'rows': [{
            'c1': {'value': 'Biuro Nowak', 'kind': 'text', 'unit': '', 'quote': 'Sprzedawca: Biuro Nowak', 'passage': 1},
            'c2': {'value': f'{number}00.50', 'kind': 'number', 'unit': 'PLN', 'quote': f'Do zaplaty: {number}00,50 zl', 'passage': 1},
        }]})
        with FakeModel([answer(1), answer(2)]):
            result = self.result(self.client.post('/api/table', json={'file_ids': files, 'columns': ['sprzedawca', 'kwota']}))
        self.assertEqual([row['cells'][1]['value'] for row in result['rows']], ['100.5', '200.5'])
        self.assertEqual({cell['unsure'] for row in result['rows'] for cell in row['cells']}, {False})
        place = result['rows'][1]['cells'][1]['place']
        self.assertEqual(self.client.get(f'/api/anki/sources/{place["file_id"]}/place?unit={place["unit"]}&quote=Do zaplaty').status_code, 200)
        made = self.client.post('/api/table/export', json={'columns': result['columns'], 'rows': result['rows'], 'title': 'Faktury', 'ui_language': 'pl'}).get_json()['data']
        file = self.client.get(made['download_url'])
        self.assertEqual(file.status_code, 200)
        file.close()

    def test_a_table_needs_columns_and_a_model(self):
        file_id = self.upload(pdf(self.folder, 'a.pdf', LINES[:3]))
        code = lambda body: self.client.post('/api/table', json=body).get_json()['error']['code']
        self.assertEqual(code({'file_ids': [file_id], 'columns': []}), 'err_table_columns')
        self.assertEqual(code({'file_ids': [file_id], 'columns': ['data']}), 'err_anki_llm_offline')

    def test_personal_data_is_found_and_removed_for_good(self):
        file_id = self.upload(pdf(self.folder, 'umowa.pdf', ['Jan Kowalski, PESEL 44051401359', 'tel. 601 202 303', 'Podpis: Jana Kowalskiego', 'Tajny Projekt']))
        names = json.dumps({'items': [{'text': 'Jan Kowalski', 'kind': 'person'}, {'text': 'Jana Kowalskiego', 'kind': 'person'}, {'text': 'Wymyslony Czlowiek', 'kind': 'person'}]})
        with FakeModel([names]):
            result = self.result(self.client.post('/api/pdf/private', json={'file_id': file_id, 'kinds': ['pesel', 'phone'], 'words': ['tajny projekt'], 'names': True}))
        self.assertEqual(sorted(match['kind'] for match in result['matches']), ['person', 'person', 'pesel', 'phone', 'word'])
        ops = [{'type': 'redact', 'page': match['page'], 'rects': match['rects']} for match in result['matches']]
        started = self.client.post('/api/pdf/process', json={'tool': 'edit', 'file_id': result['file_id'], 'options': {'ops': ops}}).get_json()['data']
        for _ in range(200):
            state = self.client.get(f'/api/status/{started["job_id"]}').get_json()['data']
            if state['status'] != 'processing':
                break
            time.sleep(0.05)
        answer = self.client.get(f'/api/jobs/{started["job_id"]}/download')
        with pymupdf.open(stream=answer.data, filetype='pdf') as doc:
            text = doc[0].get_text()
        answer.close()
        for secret in ('Kowalsk', '44051401359', '601', 'Tajny'):
            self.assertNotIn(secret, text)
        self.assertIn('Podpis', text)

    def test_missing_model_still_finds_numbers(self):
        file_id = self.upload(pdf(self.folder, 'umowa.pdf', ['PESEL 44051401359']))
        result = self.result(self.client.post('/api/pdf/private', json={'file_id': file_id, 'kinds': ['pesel'], 'names': True}))
        self.assertEqual((len(result['matches']), result['problem']), (1, 'err_anki_llm_offline'))
        self.assertEqual(self.client.post('/api/pdf/private', json={'file_id': file_id}).get_json()['error']['code'], 'err_private_nothing')
