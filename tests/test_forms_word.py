import hashlib
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from app.services.forms import word
from app.utils.exceptions import CodedError
from tests.form_files import IBAN, word_form
from tests.test_forms import FormCase


def lines_of(path):
    document = Document(path)
    return [''.join(node.text or '' for node in paragraph.iter(qn('w:t'))) for paragraph in document.element.body.iter(qn('w:p'))]


class WordTest(FormCase):
    def setUp(self):
        super().setUp()
        self.path = word_form(self.folder / 'wniosek.docx')

    def review(self):
        self.save_details()
        return self.filled(self.path, name='wniosek.docx')

    def test_fields_of_a_word_form_are_found(self):
        fields, _capitals = word.read_fields(word.open_word(self.path))
        found = [(field.kind, field.label, field.row, field.person, field.guard) for field in fields]
        self.assertEqual(found, [
            ('text', 'Imię i nazwisko', 0, 'self', ''), ('text', 'PESEL', 0, 'self', ''), ('text', 'Telefon', 0, 'self', ''), ('text', 'Adres e-mail', 0, 'self', ''),
            ('text', 'Numer rachunku bankowego', 0, 'self', 'account'), ('text', 'Uwagi', 0, 'self', ''), ('text', 'Imię', 0, 'other', ''),
            ('text', 'Nazwa towaru', 1, 'other', ''), ('text', 'Kwota', 1, 'other', ''), ('text', 'Nazwa towaru', 2, 'other', ''), ('text', 'Kwota', 2, 'other', ''),
            ('check', 'odbiór osobisty', 0, 'self', ''), ('check', 'wysyłka pocztą', 0, 'self', ''), ('text', 'Miejscowość', 0, 'self', ''), ('choice', 'Dostawa', 0, 'self', ''),
            ('check', 'Wyrażam zgodę na przetwarzanie danych', 0, 'self', 'consent'), ('text', 'Województwo', 0, 'self', ''), ('text', 'data', 0, 'self', ''),
            ('text', 'podpis wnioskodawcy', 0, 'self', 'signature'),
        ])

    def test_only_approved_answers_are_written(self):
        before = hashlib.sha256(Path(self.path).read_bytes()).digest()
        review_id = self.review()
        items = {item['label']: item for item in self.items(review_id) if ' · ' not in item['label']}
        self.assertEqual((items['Imię i nazwisko']['value'], items['Imię']['value'], items['Numer rachunku bankowego']['unsure']), ('Żaneta Łącka-Próbna', '', True))
        place = self.call('get', f'/api/reviews/{review_id}/items/{items["PESEL"]["id"]}/place?side=target')
        self.assertFalse(place['visual'])
        self.assertTrue(place['context'][0].endswith('PESEL: '))
        self.call('post', f'/api/reviews/{review_id}/accept')
        self.change(review_id, *({'id': items[label]['id'], 'state': 'edited', 'answer': answer} for label, answer in
                                 (('Dostawa', 'pocztą'), ('wysyłka pocztą', 'on'), ('Wyrażam zgodę na przetwarzanie danych', 'on'), ('Województwo', 'opolskie'))))
        path, name = self.made(review_id)
        self.assertRegex(name, r'^wniosek_wypelniony(_\d+)?\.docx$')
        self.assertEqual(hashlib.sha256(Path(self.path).read_bytes()).digest(), before)
        lines = lines_of(path)
        for line in ('Imię i nazwisko: Żaneta Łącka-Próbna', 'PESEL: 44051401458  Telefon: 600 100 200', 'zaneta@example.com', '☐ odbiór osobisty   ☒ wysyłka pocztą', 'Miejscowość: Wymyślin',
                     'Dostawa: pocztą', '☒ Wyrażam zgodę na przetwarzanie danych', 'Województwo: opolskie', 'Zgodnie z umową... wynajmuję lokal itd. ... od dawna.', 'Imię: ......................'):
            self.assertIn(line, lines)
        self.assertNotIn(IBAN[-8:], ''.join(lines).replace(' ', ''))
        checked = next(Document(path).element.body.iter(f'{word.W14}checked'))
        self.assertEqual(checked.get(f'{word.W14}val'), '1')
        self.assertIsNone(next(Document(path).element.body.iter(qn('w:showingPlcHdr')), None))

    def test_details_never_go_to_the_row_of_a_company(self):
        document = Document()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text, table.cell(1, 0).text, table.cell(1, 1).text = 'Nazwa osoby prawnej', '..........', 'telefon ..........'
        table.add_column(100)
        table.cell(0, 2).text, table.cell(1, 2).text = 'Siedziba', '..........'
        fields, _capitals = word.read_fields(document)
        self.assertEqual({field.label: field.person for field in fields}, {'Nazwa osoby prawnej': 'other', 'telefon': 'other', 'Siedziba': 'other'})

    def test_answers_that_do_not_fit_are_refused(self):
        for label, answer, code in (('Dostawa', 'gołębiem', 'err_form_choice'), ('Województwo', 'zachodniopomorskie', 'err_form_too_long')):
            document = word.open_word(self.path)
            fields, _capitals = word.read_fields(document)
            with self.assertRaises(CodedError) as failed:
                word.write_values(document, fields, {next(field.id for field in fields if field.label == label): answer})
            self.assertEqual((failed.exception.code, failed.exception.details['fields']), (code, label))

    def test_a_damaged_file_is_refused(self):
        (self.folder / 'zly.docx').write_bytes(b'PK\x03\x04zly')
        with self.assertRaises(CodedError) as failed:
            word.open_word(str(self.folder / 'zly.docx'))
        self.assertEqual(failed.exception.code, 'err_form_unreadable')
