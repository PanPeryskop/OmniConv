import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import openpyxl
from docx import Document
from docx.oxml import parse_xml
from docx.shared import RGBColor
from openpyxl.chart import BarChart, Reference
from PIL import Image
from pptx import Presentation

from app.services.sending.formulas import Removed
from app.services.sending.office_clean import clean_office, look_office
from app.utils.exceptions import CodedError
from tests import check_office_files as files


def raw(path):
    with zipfile.ZipFile(path) as package:
        return b'\n'.join(name.encode() + b' ' + package.read(name) for name in package.namelist())


class SendingOfficeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def made(self, maker, name, *args):
        path = str(self.folder / name)
        maker(path, *args)
        return path

    def look(self, path):
        found = look_office(path)[0]
        return {entry['kind']: entry for entry in found.listed()}, found

    def clean(self, path, *kinds):
        before = Path(path).read_bytes()
        target = str(self.folder / f'czysty{Path(path).suffix}')
        result = clean_office(path, target, dict.fromkeys(kinds, 'remove'))
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertEqual((result['left'], result['still']), ({}, []))
        return target, result

    def assertGone(self, path, *words):
        data = raw(path)
        self.assertEqual([word for word in words if word.encode() in data], [])

    def test_ordinary_files_list_only_their_details(self):
        for maker, name in ((files.word, 'a.docx'), (files.slides, 'a.pptx')):
            with self.subTest(name=name):
                kinds, found = self.look(self.made(maker, name, False))
                self.assertLessEqual(set(kinds), {'metadata', 'thumbnail'})
                self.assertEqual(found.warnings, [])

    def test_everything_hidden_in_word_is_found(self):
        kinds, _found = self.look(self.made(files.word, 'a.docx'))
        self.assertEqual(set(kinds) - {'thumbnail'}, {'metadata', 'gps', 'paths', 'comments', 'changes', 'hidden_text', 'cropped'})
        self.assertEqual([item['quote'] for item in kinds['hidden_text']['items']], ['ukrytamarza', 'ukrytystylem'])
        self.assertEqual([(item['label'], item['quote']) for item in kinds['changes']['items']], [('deleted', 'skreslonacena'), ('inserted', '1200 zl')])
        self.assertEqual((kinds['comments']['items'][0]['quote'], kinds['comments']['items'][0]['author']), ('komentarzwewnetrzny', 'Anna Recenzentka'))
        self.assertEqual(kinds['paths']['items'][0]['quote'], 'C:\\Users\\jkowalski\\Pictures\\foto.jpg')

    def test_word_is_cleaned_and_what_was_seen_stays(self):
        path = self.made(files.word, 'a.docx')
        target, _result = self.clean(path, *self.look(path)[0])
        self.assertGone(target, 'Recenzentka', 'Kowalski', 'komentarzwewnetrzny', 'skreslonacena', 'ukrytamarza', 'ukrytystylem', 'jkowalski', 'SECRETMAKERNOTE1')
        doc = Document(target)
        text = [paragraph.text for paragraph in doc.paragraphs]
        self.assertEqual([text[0], text[1], text[2]], ['Umowa z klientem.', 'Cena wynosi 1200 zl', 'Jawny poczatek  jawny koniec.'])
        self.assertIn('widoczny mimo stylu', text)
        self.assertIn('Koniec dokumentu https://example.com/a i http://x.pl/b.', text)
        with zipfile.ZipFile(target) as package:
            media = [name for name in package.namelist() if '/media/' in name]
            self.assertEqual(len(media), 1)
            with Image.open(io.BytesIO(package.read(media[0]))) as image:
                self.assertEqual(image.size, (260, 300))

    def test_white_text_is_found_only_where_nobody_can_see_it(self):
        def maker(path):
            doc = Document()

            def white(paragraph, text, color='FFFFFF'):
                paragraph.add_run(text).font.color.rgb = RGBColor.from_string(color)
            line = doc.add_paragraph('Jawne slowa ')
            white(line, 'bialenabialym')
            white(doc.add_paragraph(), 'prawiebiale', 'FEFEFE')
            white(doc.add_paragraph(), 'czerwone', 'FF0000')
            dark = doc.add_paragraph()
            white(dark, 'biale na granatowym')
            dark._p.get_or_add_pPr().append(parse_xml(f'<w:shd {files.W} w:val="clear" w:fill="1F3864"/>'))
            plain = doc.add_table(1, 2)
            for number, fill in enumerate(('1F3864', 'FFFFFF')):
                cell = plain.cell(0, number)
                cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {files.W} w:val="clear" w:fill="{fill}"/>'))
                white(cell.paragraphs[0], f'komorka{number}')
            styled = doc.add_table(1, 1, style='Medium Shading 1 Accent 1')
            white(styled.cell(0, 0).paragraphs[0], 'naglowekstylu')
            doc.save(path)
        path = self.made(maker, 'a.docx')
        kinds, found = self.look(path)
        self.assertEqual([(item['quote'], item['label']) for item in kinds['hidden_text']['items']], [('bialenabialym', 'white'), ('prawiebiale', 'white'), ('komorka1', 'white')])
        self.assertEqual(found.unchecked, [{'code': 'unseen_white', 'count': 1}])
        target, _result = self.clean(path, 'hidden_text')
        self.assertGone(target, 'bialenabialym', 'prawiebiale', 'komorka1')
        self.assertIn(b'naglowekstylu', raw(target))
        self.assertIn(b'komorka0', raw(target))

    def test_changes_can_go_while_comments_stay(self):
        target, _result = self.clean(self.made(files.word, 'a.docx'), 'changes')
        kinds, _found = self.look(target)
        self.assertNotIn('changes', kinds)
        self.assertEqual(kinds['comments']['count'], 1)

    def test_slides_are_cleaned(self):
        path = self.made(files.slides, 'a.pptx')
        kinds, _found = self.look(path)
        self.assertEqual(set(kinds) - {'thumbnail'}, {'metadata', 'gps', 'speaker_notes', 'hidden_slides', 'off_slide', 'cropped'})
        self.assertEqual((kinds['off_slide']['count'], kinds['off_slide']['items'][0]['quote'], kinds['hidden_slides']['items'][0]['slide']), (1, 'pozaslajdem', 2))
        target, _result = self.clean(path, *kinds)
        self.assertGone(target, 'notatkaprelegenta', 'ukrytyslajd', 'pozaslajdem', 'Kowalski')
        deck = Presentation(target)
        self.assertEqual(len(deck.slides), 2)
        self.assertEqual([shape.text_frame.text for shape in deck.slides[1].shapes if shape.has_text_frame], ['wystaje troche'])
        self.assertEqual(deck.slides[0].shapes.title.text, 'Oferta')

    def test_hidden_places_of_a_workbook_are_found(self):
        kinds, _found = self.look(self.made(files.excel, 'a.xlsx'))
        self.assertEqual(set(kinds), {'metadata', 'hidden_sheets', 'hidden_cells', 'comments'})
        self.assertEqual([(item['sheet'], item.get('label')) for item in kinds['hidden_sheets']['items']], [('Marze i koszty', None), ('Tajny', 'very_hidden')])
        self.assertIn('produkt & ukryty', kinds['hidden_sheets']['items'][0]['quote'])
        self.assertEqual((kinds['hidden_sheets']['warning'], kinds['hidden_sheets']['used']), ('used_in_formulas', 2))
        place = kinds['hidden_cells']['items'][0]
        self.assertEqual((place['rows'], place['columns'], place['cells']), ('3', 'C', 5))
        self.assertEqual((kinds['comments']['items'][0]['cell'], kinds['comments']['items'][0]['quote']), ('A2', 'notatkaukryta'))

    def test_a_chart_of_hidden_data_is_told(self):
        def maker(path, source, place):
            book = openpyxl.Workbook()
            offer, costs = book.active, book.create_sheet('Koszty')
            offer.title, costs.sheet_state = 'Oferta', 'hidden'
            for sheet in (offer, costs):
                for row in ((1000,), (2000,), (3000,)):
                    sheet.append(row)
            chart = BarChart()
            chart.add_data(Reference(book[source], min_col=1, min_row=1, max_row=3))
            book[place].add_chart(chart, 'D2')
            book.save(path)
        for source, place, charts in (('Koszty', 'Oferta', 1), ('Oferta', 'Oferta', None), ('Koszty', 'Koszty', None)):
            with self.subTest(source=source, place=place):
                kinds, _found = self.look(self.made(maker, 'a.xlsx', source, place))
                self.assertEqual(kinds['hidden_sheets'].get('charts'), charts)

    def test_hidden_sheets_go_and_the_shown_numbers_stay(self):
        target, _result = self.clean(self.made(files.excel, 'a.xlsx'), 'hidden_sheets')
        self.assertGone(target, 'marzaukryta', 'ukryty</t>', 'haslobardzotajne', 'wpisanytekst', 'Marze', 'Stawka', 'Tajny', 'calcChain')
        plain, values = openpyxl.load_workbook(target), openpyxl.load_workbook(target, data_only=True)
        self.assertEqual(plain.sheetnames, ['Oferta', 'Razem'])
        self.assertEqual((values['Oferta']['A5'].value, values['Oferta']['E5'].value, values['Oferta']['A3'].value), (22, 11, 'ukrytywiersz'))
        self.assertEqual((plain['Oferta']['A5'].value, plain['Oferta']['B5'].value, plain['Razem']['B1'].value), (22, '=B4+400', '=Oferta!B2'))
        self.assertEqual([rule.sqref.coord if hasattr(rule.sqref, 'coord') else str(rule.sqref) for rule in plain['Oferta'].data_validations.dataValidation], ['G2'])
        self.assertIn('Lokalna', plain['Razem'].defined_names)
        self.assertEqual(plain.active.title, 'Oferta')

    def test_hidden_rows_and_columns_are_emptied_and_the_shown_numbers_stay(self):
        target, _result = self.clean(self.made(files.excel, 'a.xlsx'), 'hidden_cells')
        self.assertGone(target, 'ukrytywiersz', 'Zakup', '>70.5')
        plain, values = openpyxl.load_workbook(target)['Oferta'], openpyxl.load_workbook(target, data_only=True)['Oferta']
        self.assertEqual((values['D2'].value, values['D4'].value, values['F5'].value, values['A4'].value), (170.5, 300, 600, 'Towar B'))
        self.assertEqual((plain['D2'].value, plain['D4'].value, plain['F5'].value, plain['B5'].value, plain['A3'].value, plain['C2'].value), (170.5, 300, 600, '=B4+400', None, None))
        self.assertTrue(plain.row_dimensions[3].hidden)

    def test_notes_of_cells_go_with_their_drawings(self):
        target, _result = self.clean(self.made(files.excel, 'a.xlsx'), 'comments')
        self.assertGone(target, 'notatkaukryta', 'Recenzentka', 'legacyDrawing', 'vml1')
        self.assertEqual(openpyxl.load_workbook(target)['Oferta']['A4'].value, 'Towar B')

    def test_a_formula_without_a_saved_result_is_not_lost(self):
        def change(parts, _kinds):
            parts['xl/worksheets/sheet2.xml'] = parts['xl/worksheets/sheet2.xml'].replace('*2</f><v>22</v>', '*2</f>')
        with self.assertRaises(CodedError) as caught:
            self.clean(self.made(files.excel, 'a.xlsx', change), 'hidden_sheets')
        self.assertEqual(caught.exception.code, 'err_check_formulas')

    def test_links_to_other_workbooks_become_plain_numbers(self):
        def change(parts, kinds):
            parts['xl/worksheets/sheet4.xml'] = parts['xl/worksheets/sheet4.xml'].replace('Oferta!B2', '[1]Arkusz1!B2')
            parts['xl/workbook.xml'] = parts['xl/workbook.xml'].replace('<definedNames>', '<externalReferences><externalReference r:id="rId7"/></externalReferences><definedNames>')
            parts['xl/_rels/workbook.xml.rels'] = files.rels(*(('worksheet', f'worksheets/sheet{number}.xml') for number in range(1, 5)), ('sharedStrings', 'sharedStrings.xml'), ('calcChain', 'calcChain.xml'), ('externalLink', 'externalLinks/externalLink1.xml'))
            parts['xl/externalLinks/externalLink1.xml'] = f'{files.HEAD}<externalLink {files.MAIN}><externalBook r:id="rId1"/></externalLink>'
            parts['xl/externalLinks/_rels/externalLink1.xml.rels'] = files.rels(('externalLinkPath', 'file:///C:/Firma/tajneceny.xlsx', True))
            kinds['xl/externalLinks/externalLink1.xml'] = f'{files.SHEET}.externalLink+xml'
        path = self.made(files.excel, 'a.xlsx', change)
        self.assertEqual(self.look(path)[0]['links']['items'][0]['quote'], 'file:///C:/Firma/tajneceny.xlsx')
        target, _result = self.clean(path, 'links')
        self.assertGone(target, 'tajneceny', 'externalReference')
        self.assertEqual(openpyxl.load_workbook(target)['Razem']['B1'].value, 100)

    def test_signed_file_is_told_before(self):
        def change(parts, kinds):
            parts['_xmlsignatures/sig1.xml'] = '<Signature/>'
            kinds['_xmlsignatures/sig1.xml'] = 'application/vnd.openxmlformats-package.digital-signature-xmlsignature+xml'
        path = self.made(files.excel, 'a.xlsx', change)
        self.assertEqual(self.look(path)[1].warnings, ['warn_signed'])
        self.assertGone(self.clean(path, 'metadata')[0], '_xmlsignatures')

    def test_a_trap_in_the_xml_is_refused(self):
        def change(parts, _kinds):
            parts['xl/worksheets/sheet2.xml'] = '<!DOCTYPE a [<!ENTITY b "c">]>' + parts['xl/worksheets/sheet2.xml'][len(files.HEAD):]
        with self.assertRaises(CodedError) as caught:
            self.look(self.made(files.excel, 'a.xlsx', change))
        self.assertEqual(caught.exception.code, 'err_office_unsafe')

    def test_formulas_that_use_removed_places_are_recognised(self):
        gone = Removed(['Dane 1'], ['Oferta', 'Dane 1', 'Razem'], {'oferta': ([3, 9], [4])}, ['Stawka'])
        for formula, touched in (
            ("'Dane 1'!A1", True), ('"\'Dane 1\'!A1"', False), ('Oferta:Razem!A1', True), ('SUM(A1:A2)', False), ('SUM(A1:A3)', True), ('D1', True), ('A:C', True), ('A:F', True),
            ('4:8', True), ('$A$9', True), ('stawka*2', True), ('STAWKA1', False), ('INDIRECT("A"&1)', True), ('LOG10(5)', False), ('Razem!D1', False),
        ):
            with self.subTest(formula=formula):
                self.assertEqual(gone.touches(formula, 'Oferta'), touched)


if __name__ == '__main__':
    unittest.main()
