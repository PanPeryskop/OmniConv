import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.table import Table

from app.services.translation import xlsx_file
from app.services.translation.sheet_text import Frozen, area, q
from app.services.translation.tagged import core
from tests.fakes.translation_files import sheet_file, with_shared_strings
from tests.translation_case import broken, lost, upper


class SheetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.folder = Path(cls.temporary.name)
        inline = sheet_file(str(cls.folder / 'inline.xlsx'))
        cls.sources = [inline, with_shared_strings(inline, str(cls.folder / 'shared.xlsx'))]

    def make(self, change, source, marked=False, **options):
        target, before = str(self.folder / 'b.xlsx'), Path(source).read_bytes()
        content = xlsx_file.extract(source, options)
        for segment in content.segments:
            head, middle, tail = core(segment.source)
            segment.target, segment.marked = head + change(middle) + tail, marked
        notes = xlsx_file.apply(source, content.segments, target, {'target': 'de', **options})
        self.assertEqual(Path(source).read_bytes(), before)
        return target, content, notes

    def cells(self, path):
        return {(sheet.title, cell.coordinate): cell.value for sheet in load_workbook(path, rich_text=True) for row in sheet for cell in row if cell.value is not None}

    def test_the_same_text_changes_nothing(self):
        for source in self.sources:
            target, _content, _notes = self.make(lambda text: text, source)
            with zipfile.ZipFile(source) as first, zipfile.ZipFile(target) as second:
                self.assertEqual({name: first.read(name) for name in first.namelist()}, {name: second.read(name) for name in second.namelist()})

    def test_words_change_and_formulas_stay(self):
        for source in self.sources:
            target, content, _notes = self.make(upper, source)
            first, second = self.cells(source), self.cells(target)
            for place, value in first.items():
                kept = not isinstance(value, str) or value.startswith('=') or value in ('Tak', 'Nie', 'Woda', 'Kwota')
                if place != ('Koszty', 'A10'):
                    self.assertEqual(second[place], value if kept else value.upper(), place)
            rich = second['Koszty', 'A10']
            self.assertEqual((str(rich), rich[1].font.b), ('UWAGA: NIE PŁAĆ GOTÓWKĄ W KASIE', True))
            self.assertEqual(content.notes, [('note_translate_frozen', 5)])
            sheet = load_workbook(target)['Koszty']
            self.assertEqual([column.name for column in sheet.tables['Koszty'].tableColumns], ['POZYCJA', 'Kwota', 'ZAPŁACONE', 'UWAGI'])
            self.assertEqual((sheet['B3'].comment.text, sheet.oddHeader.center.text), ('SPRAWDŹ KWOTĘ W UMOWIE', 'BIURO RACHUNKOWE &P'))
            with zipfile.ZipFile(target) as package:
                self.assertIn('KOSZTY W MIESIĄCU', package.read('xl/charts/chart1.xml').decode())
                self.assertIn('fullCalcOnLoad="1"', package.read('xl/workbook.xml').decode())
        _target, content, _notes = self.make(upper, self.sources[0], comments=False)
        self.assertNotIn('comment', {segment.kind for segment in content.segments})

    def test_lost_marks_do_not_stop_the_work(self):
        for source in self.sources:
            for change in (lost, broken):
                target, _content, _notes = self.make(change, source)
                self.assertEqual(self.cells(target)['Koszty', 'A11'].count('\n'), 1)

    def test_unchecked_cells_are_yellow_and_long_ones_are_wrapped(self):
        for source in self.sources:
            target, _content, _notes = self.make(lambda text: f'{text} i jeszcze więcej słów', source, marked=True)
            sheet = load_workbook(target)['Koszty']
            self.assertEqual((sheet['A12'].fill.fgColor.rgb, sheet['A12'].font.color.rgb), ('FFFFFF00', 'FF000000'))
            self.assertTrue(sheet['A3'].alignment.wrap_text)
            self.assertFalse(load_workbook(source)['Koszty']['A3'].alignment.wrap_text)
            self.assertEqual(sheet['A1'].font.size, 16)

    def test_two_headers_never_get_the_same_name(self):
        book = Workbook()
        for row in (('Koszt', 'Wydatek', 'Uwagi'), (1, 2, 'Kot')):
            book.active.append(row)
        book.active.add_table(Table(displayName='T', ref='A1:C2'))
        source = str(self.folder / 'headers.xlsx')
        book.save(source)
        for path in (source, with_shared_strings(source, str(self.folder / 'headers2.xlsx'))):
            target, _content, notes = self.make(lambda text: {'Koszt': 'Cost', 'Wydatek': 'cost', 'Uwagi': 'Wydatek'}.get(text, 'Cat'), path)
            sheet = load_workbook(target).active
            self.assertEqual([cell.value for cell in sheet[1]], [column.name for column in sheet.tables['T'].tableColumns])
            self.assertEqual(len({cell.value.casefold() for cell in sheet[1]}), 3)
            self.assertGreaterEqual(dict(notes)['note_translate_clash'], 2)

    def test_words_used_by_formulas_are_found(self):
        frozen = Frozen()
        for formula in ('=IF(A1="Tak","Pełna ""kwota""",0)', '=COUNTIF(A:A,"kot*")', '=ISNUMBER(SEARCH("pilne",A1))', "=SUM(T[[#This Row],[Cena '#1]])", '=T[@Marża]'):
            frozen.add_formula(formula)
        for text in ('tak', 'Pełna "kwota"', 'Kotek', 'To jest pilne!', 'cena #1', 'Marża'):
            self.assertIn(text, frozen, text)
        for text in ('Tak jest', 'Pies', 'Kwota'):
            self.assertNotIn(text, frozen)
        self.assertEqual((area('$B$2:AA10'), area('C3'), area('')), ((2, 2, 10, 27), (3, 3, 3, 3), None))

    def test_long_sheets_are_quick(self):
        import time
        book = Workbook(write_only=True)
        sheet = book.create_sheet()
        for number in range(20_000):
            sheet.append((f'Pozycja {number}', number, 'Opis pozycji', 'Tak'))
        source = str(self.folder / 'long.xlsx')
        book.save(source)
        start = time.time()
        target, content, _notes = self.make(upper, with_shared_strings(source, str(self.folder / 'long2.xlsx')))
        self.assertLess(time.time() - start, 30)
        self.assertEqual(len(content.segments), 20_002)
        with zipfile.ZipFile(target) as package:
            self.assertEqual(sum(1 for _ in etree.fromstring(package.read('xl/sharedStrings.xml')).iter(q('si'))), 20_002)


if __name__ == '__main__':
    unittest.main()
