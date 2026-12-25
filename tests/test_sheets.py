import csv
import datetime
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl
import pymupdf
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as SheetImage
from openpyxl.styles import Font
from PIL import Image

from app.services import office
from app.services.document import DocumentConverter
from app.services.office_links import clean_package
from app.services.sheets import page_setup
from app.services.sheets.delimited import read_delimited
from app.services.sheets.model import Cell
from app.services.sheets.numbers import shown
from app.utils.exceptions import CodedError

POLISH = 'Imię;Kod;Kwota;Data;Telefon;Udział\nŻółć Łąka;00123;1 234,50 zł;12.03.2024;601 234 567;12,5%\nŚwit;01234;-5,00 zł;01.04.2024;602 111 222;3%\n'


def workbook(path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Sprzedaż'
    sheet.append(['Data', 'Kod', 'Kwota', 'Udział'])
    for number in range(30):
        sheet.append([datetime.date(2025, 1 + number % 12, 5), f'{number:05}', number * 100.5, number / 40])
        sheet.cell(number + 2, 1).number_format = 'mm-dd-yy'
        sheet.cell(number + 2, 3).number_format = '#,##0.00\\ "zł"'
        sheet.cell(number + 2, 4).number_format = '0.0%'
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.row_dimensions[4].hidden = True
    sheet['A33'] = 'Razem | wszystko'
    sheet.merge_cells('A33:B33')
    sheet['C33'] = '=SUM(C2:C31)'
    picture = io.BytesIO()
    Image.new('RGB', (40, 30), (200, 0, 0)).save(picture, 'PNG')
    sheet.add_image(SheetImage(picture), 'F2')
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=3, min_row=1, max_row=5))
    sheet.add_chart(chart, 'F10')
    hidden = book.create_sheet('Tajny')
    hidden['A1'] = 'sekret'
    hidden.sheet_state = 'hidden'
    wide = book.create_sheet('Szeroki')
    for row in range(5):
        wide.append([f'K{column}' if not row else row * 1000000 + column for column in range(40)])
    book.save(path)


class SheetCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = mock.patch.object(office, 'engine_for', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return str(path)

    def change(self, path, output, **options):
        converter = DocumentConverter()
        target = str(self.folder / f'wynik.{output}')
        made = converter.convert(str(path), target, output, {'title': 'Dane', 'language': 'pl', **options})
        return Path(made), {note['code']: note['count'] for note in converter.notes}


class DelimitedTest(SheetCase):
    def cells(self, text, encoding='utf-8', tabbed=False):
        return read_delimited(self.file('x.csv', text.encode(encoding)), 'x', tabbed).sheets[0].rows

    def test_polish_table_from_an_old_program(self):
        rows = self.cells(POLISH, 'cp1250')
        self.assertEqual([cell.value for cell in rows[1]], ['Żółć Łąka', '00123', 1234.5, datetime.datetime(2024, 3, 12), '601 234 567', 0.125])
        self.assertEqual(rows[2][2].value, -5.0)

    def test_codes_and_long_numbers_stay_text(self):
        rows = self.cells('a,b,c\n007,12345678901234567890,1.5\n12,1,2\n')
        self.assertEqual([cell.value for cell in rows[1]], ['007', '12345678901234567890', 1.5])
        self.assertEqual([cell.value for cell in rows[2]], ['12', '1', 2])

    def test_american_dates_and_thousands(self):
        rows = self.cells('a,b\n12/31/2024,"1,234.50"\n01/02/2025,"2,000"\n')
        self.assertEqual([row[0].value.date().isoformat() for row in rows[1:]], ['2024-12-31', '2025-01-02'])
        self.assertEqual([row[1].value for row in rows[1:]], [1234.5, 2000])

    def test_unclear_values_are_not_guessed(self):
        rows = self.cells('a;b\n1.234;03/04/2024\n5.678;05/06/2024\n')
        self.assertEqual([cell.value for cell in rows[1]], ['1.234', '03/04/2024'])

    def test_separators_quotes_and_encodings(self):
        self.assertEqual([[cell.value for cell in row] for row in self.cells('x\ty\nzdanie, z przecinkiem\t"a\nb"\n', 'utf-16', True)], [['x', 'y'], ['zdanie, z przecinkiem', 'a\nb']])
        self.assertEqual([cell.value for cell in self.cells('sep=|\na|b\n')[0]], ['a', 'b'])
        self.assertEqual(self.cells(''), [])

    def test_excel_file_keeps_types_and_never_gets_formulas(self):
        made, _notes = self.change(self.file('dane.csv', (POLISH + '=1+1;;;;;\n').encode('cp1250')), 'xlsx')
        sheet = openpyxl.load_workbook(made).active
        self.assertEqual([cell.data_type for cell in sheet[2]], ['s', 's', 'n', 'd', 's', 'n'])
        self.assertEqual((sheet['A4'].value, sheet['A4'].data_type), ('=1+1', 's'))
        self.assertEqual((sheet.freeze_panes, sheet['A1'].font.b), ('A2', True))

    def test_text_outputs_keep_the_writing_of_the_file(self):
        made, _notes = self.change(self.file('dane.csv', POLISH.encode()), 'md')
        self.assertIn('| Żółć Łąka | 00123 | 1 234,50 zł | 12.03.2024 | 601 234 567 | 12,5% |', made.read_text('utf-8'))
        made, _notes = self.change(self.file('dane.tsv', 'a\tb\n@SUM(1)\t-5\n'.encode()), 'csv', csv_style='standard')
        self.assertEqual(made.read_text('utf-8-sig').splitlines(), ['a,b', "'@SUM(1),-5"])

    def test_both_kinds_of_csv_write_numbers_their_way(self):
        source = self.file('dane.tsv', 'a\tb\tc\nx\t1 234,50\t00123\ny\t-5,00\t01\n'.encode())
        self.assertEqual(self.change(source, 'csv', csv_style='standard')[0].read_text('utf-8-sig').splitlines(), ['a,b,c', 'x,1234.50,00123', 'y,-5.00,01'])
        self.assertEqual(self.change(source, 'csv')[0].read_text('utf-8-sig').splitlines(), ['a;b;c', 'x;1234,50;00123', 'y;-5,00;01'])

    def test_web_table_saved_as_an_old_sheet(self):
        page = '<html><body><table><tr><th>Imię</th><th>Kwota</th></tr><tr><td>Żaneta</td><td>1 234,50</td></tr></table><script>alert(1)</script></body></html>'
        made, _notes = self.change(self.file('eksport.xls', page.encode('cp1250')), 'xlsx')
        self.assertEqual([cell.value for cell in openpyxl.load_workbook(made).active[2]], ['Żaneta', 1234.5])


class WorkbookTest(SheetCase):
    def setUp(self):
        super().setUp()
        self.source = self.folder / 'dane.xlsx'
        workbook(self.source)

    def test_every_sheet_has_its_own_csv(self):
        made, notes = self.change(self.source, 'csv')
        with zipfile.ZipFile(made) as archive:
            self.assertEqual(archive.namelist(), ['Sprzedaż.csv', 'Szeroki.csv'])
            rows = list(csv.reader(io.StringIO(archive.read('Sprzedaż.csv').decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(rows[2], ['2025-02-05', '00001', '100,5', '0,025'])
        self.assertEqual((len(rows), notes), (33, {'note_formulas_empty': 1, 'note_sheets_hidden': 1}))

    def test_two_results_do_not_overwrite_each_other(self):
        self.assertNotEqual(self.change(self.source, 'csv')[0], self.change(self.source, 'csv')[0])

    def test_web_page_and_notes(self):
        made, notes = self.change(self.source, 'html')
        page = made.read_text('utf-8')
        self.assertIn('<td class="number">05.02.2025</td><td>00001</td><td class="number">100,50 zł</td><td class="number">2,5%</td>', page)
        self.assertIn('<td colspan="2">Razem | wszystko</td>', page)
        self.assertIn('data:image/png;base64', page)
        self.assertNotIn('sekret', page)
        self.assertNotIn('>00002<', page)
        self.assertEqual(notes, {'note_formulas_empty': 1, 'note_sheets_hidden': 1, 'note_cells_hidden': 1, 'note_charts': 1})

    def test_markdown_escapes_the_table_sign(self):
        text = self.change(self.source, 'md')[0].read_text('utf-8')
        self.assertIn('Razem \\| wszystko', text)
        self.assertIn('## Szeroki', text)

    def test_printed_columns_are_split_and_nothing_is_lost(self):
        made, notes = self.change(self.source, 'pdf')
        with pymupdf.open(made) as doc:
            words = {word[4] for page in doc for word in page.get_text('words')}
            self.assertLessEqual({f'K{column}' for column in range(40)} | {str(4000000 + column) for column in range(40)} | {'Sprzedaż', 'zł', '00029'}, words)
            self.assertEqual([entry[1] for entry in doc.get_toc()], ['Sprzedaż', 'Szeroki'])
            for page in doc:
                self.assertTrue(all(pymupdf.Rect(word[:4]) in page.rect + (20, 20, -20, -20) for word in page.get_text('words')))
        self.assertIn('note_sheet_layout', notes)

    def test_author_page_setup_is_kept_and_the_rest_fits(self):
        book = openpyxl.load_workbook(self.source)
        book['Sprzedaż'].page_setup.scale = 60
        book.save(self.source)
        target = self.folder / 'ready.xlsx'
        self.assertEqual(page_setup.prepare(str(self.source), str(target)), 1)
        ready = openpyxl.load_workbook(target)
        self.assertEqual((ready['Sprzedaż'].page_setup.scale, ready['Sprzedaż'].page_setup.fitToWidth), (60, None))
        setup = ready['Szeroki'].page_setup
        self.assertEqual((setup.orientation, setup.fitToHeight, setup.fitToWidth > 1, ready['Szeroki'].sheet_properties.pageSetUpPr.fitToPage), ('landscape', 0, True, True))

    def test_damaged_and_dangerous_files_are_refused(self):
        with zipfile.ZipFile(self.source) as package, zipfile.ZipFile(self.folder / 'zly.xlsx', 'w') as copy:
            for name in package.namelist():
                data = package.read(name)
                copy.writestr(name, re.sub(rb'^(<\?xml.*?\?>)?', b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>', data, count=1) if name.endswith('sheet1.xml') else data)
        for name, code in ((str(self.folder / 'zly.xlsx'), 'err_office_unsafe'), (self.file('pusty.xlsx', b'abc'), 'err_office_damaged'), (self.file('stary.xls', office.OLE_HEADER + bytes(600)), 'err_office_damaged')):
            with self.subTest(name=name), self.assertRaises((CodedError, office.OfficeError)) as caught:
                self.change(name, 'csv')
            self.assertEqual(caught.exception.code, code)

    def test_excel_gets_a_copy_that_cannot_use_the_network(self):
        book = openpyxl.load_workbook(self.source)
        book['Szeroki']['A9'] = '=_xlfn.WEBSERVICE("http://example.com/x")'
        book['Szeroki']['A10'] = '=SUM(B2:B3)'
        book.save(self.source)
        target = self.folder / 'copy.xlsx'
        with zipfile.ZipFile(self.source, 'a') as package:
            package.writestr('xl/connections.xml', '<connections><connection id="1" refreshOnLoad="1" name="x"/></connections>')
            package.writestr('xl/calcChain.xml', '<calcChain/>')
        clean_package(str(self.source), str(target))
        with zipfile.ZipFile(target) as package:
            whole = b''.join(package.read(name) for name in package.namelist() if name.endswith('.xml'))
            self.assertNotIn('xl/calcChain.xml', package.namelist())
        self.assertNotIn(b'WEBSERVICE', whole)
        self.assertNotIn(b'refreshOnLoad', whole)
        self.assertIn(b'<f>SUM(B2:B3)</f>', whole)


class NumberTest(unittest.TestCase):
    def test_values_look_like_in_excel(self):
        moment = datetime.datetime(2025, 3, 7, 14, 5, 9)
        for value, pattern, language, wanted in (
            (1234.5, '#,##0.00', 'pl', '1\u00a0234,50'), (1234.5, '#,##0.00', 'en', '1,234.50'), (0.125, '0%', 'en', '13%'), (-3.2, '0.00;(0.00)', 'en', '(3.20)'),
            (0, '0;-0;"brak"', 'pl', 'brak'), (12345.678, '0.00E+00', 'en', '1.23E+04'), (0.1 + 0.2, 'General', 'pl', '0,3'), (1e15, 'General', 'en', '1E+15'),
            (1500000, '0.0,,"M"', 'en', '1.5M'), (-0.001, '0.00', 'en', '0.00'), (5, '000', 'en', '005'), (7, '[$-415]0" szt."', 'pl', '7 szt.'),
            (moment, 'yyyy-mm-dd hh:mm', 'pl', '2025-03-07 14:05'), (moment, 'h:mm AM/PM', 'en', '2:05 PM'), (moment, 'd mmmm yyyy', 'pl', '7 marzec 2025'),
            (moment, 'mm:ss', 'en', '05:09'), (datetime.timedelta(hours=30, minutes=5), '[h]:mm', 'en', '30:05:00'), (True, 'General', 'en', 'TRUE'),
        ):
            with self.subTest(value=value, pattern=pattern):
                self.assertEqual(shown(Cell(value, pattern), language), wanted)


if __name__ == '__main__':
    unittest.main()
