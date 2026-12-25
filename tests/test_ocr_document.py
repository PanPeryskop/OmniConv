import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy
import openpyxl
import pymupdf
from docx import Document as WordDocument

from app.services.ocr import OCRService, build
from app.services.ocr.layout import Region
from app.services.ocr.models import FILES, PageModels, page_models
from app.services.ocr.prepare import Picture
from app.services.ocr.tables import Place
from app.services.pages import Block, Cell, Document, DocumentStore, Page, Span
from app.services.pages.text import as_html, as_markdown, as_text
from app.services.pages.write_docx import write_docx
from app.services.pages.write_xlsx import amount, write_xlsx
from app.utils.exceptions import OCRError

RAPID = {'rapid': {'available': True, 'reason': None}, 'qwen': {'available': False, 'reason': 'llm_offline'}, 'correction': {'available': False, 'reason': 'llm_offline'}}
WIDTH, HEIGHT = 1240, 1754


def line(text, x, y, width, height=30):
    return text, 0.99, (x, y, x + width, y + height)


def region(label, *box):
    return Region(label, 0.9, box)


def grid(rows, columns, left=100, top=800, width=250, height=50):
    return [Place(row, column, 1, 1, (left + column * width, top + row * height, left + (column + 1) * width, top + (row + 1) * height)) for row in range(rows) for column in range(columns)]


def plain(text, kind='paragraph', **more):
    return Block('', kind, spans=[Span(text)], **more)


class PageCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = DocumentStore(self.folder / 'document')
        self.picture = numpy.full((HEIGHT, WIDTH, 3), 255, numpy.uint8)
        self.frame = Picture('', WIDTH, HEIGHT, numpy.eye(3))

    def page(self, items, regions=(), cells=()):
        page = build.build_page(1, items, list(regions), self.picture, self.frame, self.store, lambda picture, box: list(cells))
        build.heading_levels(Document([page]))
        return page

    def kinds(self, page):
        return [(block.kind, block.text) for block in page.blocks]


class BuildTests(PageCase):
    def test_labels_become_blocks(self):
        items = [line('Report', 500, 100, 240, 60), line('First words of a long', 100, 300, 1000), line('paragraph.', 100, 340, 300), line('Page 7', 580, 1680, 80)]
        page = self.page(items, [region('doc_title', 480, 90, 760, 170), region('text', 90, 290, 1110, 380), region('footer', 570, 1670, 670, 1720)])
        self.assertEqual(self.kinds(page), [('title', 'Report'), ('paragraph', 'First words of a long paragraph.'), ('footer', 'Page 7')])
        self.assertEqual((page.width, page.height, page.blocks[0].align, page.blocks[0].level), (595, 842, 'center', 1))
        self.assertAlmostEqual(page.blocks[1].box[0], 100 * 595 / WIDTH, places=3)

    def test_a_line_outside_every_region_becomes_its_own_paragraph(self):
        items = [line(f'Line number {number} of the text', 100, 300 + number * 40, 900) for number in range(4)] + [line('A forgotten note', 100, 600, 400), line('The end of the page', 100, 900, 400)]
        page = self.page(items, [region('text', 90, 290, 1010, 460), region('text', 90, 890, 510, 940)])
        self.assertEqual([text for _, text in self.kinds(page)][1:], ['A forgotten note', 'The end of the page'])

    def test_a_layout_that_misses_most_lines_is_ignored(self):
        items = [line(f'Line number {number} of the text', 100, 300 + number * 40, 900) for number in range(10)]
        page = self.page(items, [region('table', 90, 290, 1010, 380)])
        self.assertEqual([block.kind for block in page.blocks], ['paragraph'])

    def test_a_footer_in_the_middle_of_the_page_is_text(self):
        items = [line('Signature of the tenant', 100, 700, 400), line('Text below the signature line', 100, 1000, 900)]
        page = self.page(items, [region('footer', 90, 690, 510, 740), region('text', 90, 990, 1010, 1040)])
        self.assertEqual([block.kind for block in page.blocks], ['paragraph', 'paragraph'])

    def test_list_items_keep_their_numbers(self):
        items = [line('1. First thing to do', 100, 300, 500), line('that takes two lines', 140, 340, 500), line('2. Second thing', 100, 380, 500), line('• a dot', 100, 600, 200), line('• another dot', 100, 640, 240)]
        page = self.page(items, [region('text', 90, 290, 700, 420), region('text', 90, 590, 700, 680)])
        self.assertEqual([(block.kind, block.list_kind, block.marker, block.text) for block in page.blocks], [
            ('list_item', 'number', '1.', 'First thing to do that takes two lines'), ('list_item', 'number', '2.', 'Second thing'),
            ('list_item', 'bullet', '•', 'a dot'), ('list_item', 'bullet', '•', 'another dot'),
        ])

    def test_a_divided_word_is_joined_and_the_reading_is_kept(self):
        page = self.page([line('The agree-', 100, 300, 900), line('ment ends today and nothing more', 100, 340, 900)], [region('text', 90, 290, 1010, 380)])
        self.assertEqual(page.blocks[0].text, 'The agreement ends today and nothing more')
        self.assertEqual(page.blocks[0].spans[0].readings[0].text, 'The agree-')

    def test_an_address_keeps_its_lines(self):
        items = [line('Green Workshop Ltd', 100, 300, 420), line('12 Spring Street', 100, 340, 400), line('VAT: 725 018', 100, 380, 410)]
        self.assertEqual(self.page(items, [region('text', 90, 290, 540, 420)]).blocks[0].text, 'Green Workshop Ltd\n12 Spring Street\nVAT: 725 018')

    def test_headings_with_the_same_numbering_share_a_level(self):
        items = [line('1. Results', 100, 100, 300, 60), line('1.1. Water', 100, 300, 300, 46), line('1.2. Air', 100, 600, 300, 36), line('Body of the text', 100, 800, 900)]
        page = self.page(items, [region('paragraph_title', *item[2]) for item in items[:3]] + [region('text', *items[3][2])])
        self.assertEqual([block.level for block in page.blocks], [1, 2, 2, 0])

    def test_a_picture_is_cut_out_and_its_text_is_kept(self):
        self.picture[200:600, 200:800] = (200, 120, 40)
        page = self.page([line('Words on the picture', 300, 300, 300), line('Caption of it', 300, 640, 300), line('Text under it', 100, 800, 900)], [region('image', 200, 200, 800, 600), region('figure_title', 290, 630, 610, 680), region('text', 90, 790, 1010, 840)])
        self.assertEqual([block.kind for block in page.blocks], ['picture', 'paragraph', 'caption', 'paragraph'])
        cut = cv2.imdecode(numpy.frombuffer(self.store.picture(page.blocks[0].picture), numpy.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(cut.shape, (400, 600, 3))

    def test_lines_go_to_the_cells_of_a_table(self):
        items = [line(text, 110 + column * 250, 810 + row * 50, 90) for row, texts in enumerate((('Name', 'Price', 'Total'), ('Chair', '10,00', '20,00'), ('Table', '7,50', '7,50'))) for column, text in enumerate(texts)]
        table = self.page(items, [region('table', 90, 790, 860, 960)], grid(3, 3)).blocks[0]
        self.assertEqual([[cell.text for cell in row] for row in table.rows()], [['Name', 'Price', 'Total'], ['Chair', '10,00', '20,00'], ['Table', '7,50', '7,50']])
        self.assertEqual([cell.header for cell in table.cells], [True] * 3 + [False] * 6)

    def test_one_line_read_across_two_cells_is_divided(self):
        items = [line('Chair 10,00', 110, 810, 450), line('Lamp', 110, 860, 90), line('5,00', 360, 860, 90)]
        table = self.page(items, [region('table', 90, 790, 610, 900)], grid(2, 2)).blocks[0]
        self.assertEqual([cell.text for cell in table.cells], ['Chair', '10,00', 'Lamp', '5,00'])

    def test_a_row_moved_by_a_wrong_column_edge_is_matched_in_order(self):
        cells = grid(2, 3)
        items = [line('Place', 110, 810, 90), line('2024', 200, 860, 60), line('2025', 285, 860, 60), line('2026', 640, 860, 60), line('Water', 370, 810, 90), line('Air', 640, 810, 90)]
        table = self.page(items, [region('table', 90, 790, 860, 900)], cells).blocks[0]
        self.assertEqual([cell.text for cell in table.rows()[1]], ['2024', '2025', '2026'])

    def test_a_table_that_cannot_be_read_stays_as_text(self):
        items = [line('Chair', 110, 810, 90), line('10,00', 360, 810, 90), line('Lamp', 110, 860, 90), line('5,00', 360, 860, 90)]
        page = self.page(items, [region('table', 90, 790, 610, 900)])
        self.assertEqual(' '.join(page.blocks[0].text.split()), 'Chair 10,00 Lamp 5,00')

    def test_no_line_is_ever_lost(self):
        dice = numpy.random.default_rng(3)
        labels = ['text', 'table', 'image', 'paragraph_title', 'footer', 'header', 'figure_title', 'seal', 'number', 'algorithm']
        for _ in range(120):
            items = [line(f'text{index}x', *dice.uniform(0, 1100, 2), dice.uniform(20, 600), dice.uniform(12, 60)) for index in range(dice.integers(1, 25))]
            regions = [region(str(dice.choice(labels)), x, y, x + w, y + h) for x, y, w, h in ((*dice.uniform(0, 900, 2), *dice.uniform(30, 700, 2)) for _ in range(dice.integers(0, 8)))]
            text = '\n'.join(block.text for block in self.page(items, regions, grid(3, 2) if dice.random() < 0.7 else ()).blocks)
            for item in items:
                self.assertIn(item[0], text)


class WriterTests(PageCase):
    def document(self):
        cells = [Cell(0, 0, 1, 2, True, [plain('Costs')])] + [Cell(row, column, blocks=[plain(text)]) for row, texts in enumerate((('Chair', '1 916,34 zł'), ('VAT', '23%')), 1) for column, text in enumerate(texts)]
        blocks = [
            plain('Notes 12', 'header', box=(60, 20, 200, 30)), plain('Report', 'title', level=1, size=20, box=(60, 60, 300, 80)), plain('One <b> & two', size=11, box=(60, 100, 500, 120)),
            plain('third', 'list_item', list_kind='number', marker='3.'), plain('fourth', 'list_item', list_kind='number', marker='4.'),
            Block('', 'table', cells=cells), plain('27', 'page_number', box=(280, 800, 300, 810)),
        ]
        for index, block in enumerate(blocks):
            block.id = f'p1-b{index}'
        return Document([Page(1, 595, 842, blocks=blocks), Page(2, 595, 842, blocks=[plain('Notes 12', 'header', box=(60, 20, 200, 30)), plain('Second page', box=(60, 60, 300, 80)), plain('Its end', box=(60, 90, 300, 110)), plain('28', 'page_number', box=(280, 800, 300, 810))])])

    def test_word_file(self):
        path = self.folder / 'made.docx'
        write_docx(self.document(), self.store, path)
        made = WordDocument(path)
        self.assertEqual([(p.style.name, p.text) for p in made.paragraphs if p.text], [('Heading 1', 'Report'), ('Normal', 'One <b> & two'), ('List Number', 'third'), ('List Number', 'fourth'), ('Normal', 'Second page'), ('Normal', 'Its end')])
        self.assertEqual([p.text for p in made.paragraphs if p.paragraph_format.page_break_before], ['Second page'])
        table = made.tables[0]
        self.assertEqual([[cell.text for cell in row.cells] for row in table.rows], [['Costs', 'Costs'], ['Chair', '1 916,34 zł'], ['VAT', '23%']])
        self.assertIn('<w:startOverride w:val="3"/>', zipfile.ZipFile(path).read('word/numbering.xml').decode())
        self.assertEqual((round(made.sections[0].page_width.pt), round(made.sections[0].page_height.pt)), (595, 842))
        everything = ''.join(zipfile.ZipFile(path).read(name).decode() for name in zipfile.ZipFile(path).namelist() if name.startswith('word/') and name.endswith('.xml'))
        self.assertIn('Notes 12', everything)
        self.assertIn('<w:pgNumType w:start="27"/>', everything)

    def test_a_numbered_heading_stays_readable_in_markdown(self):
        self.assertEqual(as_markdown(Document([Page(1, 595, 842, blocks=[plain('3. Results', 'heading', level=2), plain('3. Not a list')])])), ['## 3. Results\n\n3\\. Not a list'])

    def test_plain_text_and_markdown_and_html(self):
        text, _ = as_text(self.document())
        self.assertEqual(text, 'Notes 12\n\nReport\n\nOne <b> & two\n\n3. third\n4. fourth\n\nCosts\nChair\t1 916,34 zł\nVAT\t23%\n\n27')
        marked, _ = as_markdown(self.document())
        self.assertIn('# Report', marked)
        self.assertIn('One \\<b> & two', marked)
        self.assertIn('| Chair | 1 916,34 zł |', marked)
        page, _ = as_html(self.document(), self.store)
        self.assertIn('<h1>Report</h1><p>One &lt;b&gt; &amp; two</p><ol start="3"><li>third</li><li>fourth</li></ol><table><tr><th colspan="2">Costs</th></tr>', page)

    def test_spreadsheet(self):
        path = self.folder / 'made.xlsx'
        self.assertEqual(write_xlsx(self.document(), path), 1)
        sheet = openpyxl.load_workbook(path).worksheets[0]
        self.assertEqual((sheet['A1'].value, sheet['B2'].value, sheet['B3'].value, sheet['B3'].number_format), ('Costs', 1916.34, 0.23, '0%'))
        self.assertEqual([str(found) for found in sheet.merged_cells.ranges], ['A1:B1'])
        self.assertEqual(write_xlsx(Document([Page(1, 595, 842)]), path), 0)

    def test_only_certain_amounts_become_numbers(self):
        for text, value in (('12', 12), ('4,1', 4.1), ('£1,171.20', 1171.2), ('1.163,76 €', 1163.76), ('-3', -3), ('007', None), ('1.234', None), ('725-018-44-93', None), ('12.11.2026', None), ('=1+1', None), ('3 h', None)):
            with self.subTest(text):
                found = amount(text)
                self.assertEqual(found and found[0], value)


class ConversionTests(PageCase):
    def convert(self, target, items, regions=None, cells=(), source=None):
        if source is None:
            source = self.folder / 'page.png'
            cv2.imwrite(str(source), self.picture)
        made = self.folder / f'made.{target.split("-")[1]}'
        service = OCRService()
        ready = regions is not None
        with mock.patch.object(OCRService, 'engine_status', return_value=RAPID), mock.patch.object(OCRService, '_rapid_raw', return_value=items), mock.patch.object(OCRService, '_text_boxes', return_value=[]), \
                mock.patch.object(PageModels, 'ready', return_value=ready), mock.patch.object(PageModels, 'reads_tables', return_value=ready), mock.patch.object(PageModels, 'layout'), \
                mock.patch('app.services.ocr.layout.regions', return_value=regions), mock.patch('app.services.ocr.tables.read_table', return_value=list(cells)):
            service.convert(str(source), str(made), target, {})
        return made, service

    def test_without_the_models_the_text_is_still_written(self):
        items = [line('First line', 100, 300, 900), line('Second line', 100, 600, 900)]
        made, _ = self.convert('ocr-docx', items)
        self.assertEqual([p.text for p in WordDocument(made).paragraphs], ['First line', 'Second line'])

    def test_a_table_goes_to_a_spreadsheet(self):
        items = [line(text, 110 + column * 250, 810 + row * 50, 90) for row, texts in enumerate((('Name', 'Price'), ('Chair', '10,00'))) for column, text in enumerate(texts)]
        made, _ = self.convert('ocr-xlsx', items, [region('table', 90, 790, 610, 900)], grid(2, 2))
        self.assertEqual([[cell.value for cell in row] for row in openpyxl.load_workbook(made).worksheets[0]], [['Name', 'Price'], ['Chair', 10]])
        with self.assertRaises(OCRError) as caught:
            self.convert('ocr-xlsx', items, [region('text', 90, 790, 610, 900)])
        self.assertEqual(caught.exception.code, 'err_ocr_no_tables')
        with self.assertRaises(OCRError) as caught:
            self.convert('ocr-xlsx', items)
        self.assertEqual(caught.exception.code, 'err_ocr_tables_missing')

    def test_left_out_pictures_are_reported(self):
        made, service = self.convert('ocr-md', [line('Text of the page', 100, 900, 900)], [region('image', 200, 200, 800, 600), region('text', 90, 890, 1010, 940)])
        self.assertEqual((made.read_text(encoding='utf-8'), service.notes), ('Text of the page', [{'code': 'note_images', 'count': 1}]))

    def test_every_page_of_a_pdf_keeps_its_size(self):
        source = self.folder / 'scan.pdf'
        with pymupdf.open() as document:
            document.new_page(width=842, height=595)
            document.new_page(width=842, height=595)
            document.save(source)
        made, service = self.convert('ocr-docx', [line('Wide page', 100, 300, 900)], source=source)
        section = WordDocument(made).sections[0]
        self.assertEqual((round(section.page_width.pt), round(section.page_height.pt), service.info['pages']), (842, 595, 2))

    def test_the_text_layer_follows_a_leaning_page(self):
        sheet = self.picture.copy()
        for row in range(12):
            cv2.putText(sheet, 'Straight words of a page', (120, 300 + row * 90), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 0, 0), 4)
        turn = cv2.getRotationMatrix2D((WIDTH / 2, HEIGHT / 2), 3, 1)
        source = self.folder / 'page.png'
        cv2.imwrite(str(source), cv2.warpAffine(sheet, turn, (WIDTH, HEIGHT), borderValue=(255, 255, 255)))
        made, _ = self.convert('ocr-pdf', [line('Straight words of a page', 120, 260, 800, 50)], source=source)
        with pymupdf.open(made) as document:
            words = document[0].get_text('words')
        first, last = words[0], words[-1]
        self.assertGreater((first[1] + first[3]) / 2 - (last[1] + last[3]) / 2, 10)
        spot = turn @ numpy.array([120, 300, 1]) * 595 / WIDTH
        self.assertLess(abs(first[0] - spot[0]), 6)
        self.assertLess(abs(first[3] - spot[1]), 12)


    def test_a_page_lying_upside_down_is_turned(self):
        items = [line('Last words of the page', 200, 300, 900), line('Words in the middle', 300, 700, 800), line('First words of the page', 200, 1400, 900)]
        with mock.patch.object(OCRService, '_upside_down', return_value=True):
            made, _ = self.convert('ocr-txt', items)
            layer, _ = self.convert('ocr-pdf', items)
        self.assertEqual(made.read_text(encoding='utf-8').split('\n\n'), ['First words of the page', 'Words in the middle', 'Last words of the page'])
        with pymupdf.open(layer) as document:
            directions = [found['dir'] for block in document[0].get_text('dict')['blocks'] for found in block.get('lines', [])]
        self.assertTrue(directions and all(direction[0] < -0.99 for direction in directions))


class ModelTests(unittest.TestCase):
    def test_all_files_are_downloaded_and_a_stop_ends_it(self):
        with tempfile.TemporaryDirectory() as folder:
            models, seen, wanted = PageModels(), [], []
            models.init_app(SimpleNamespace(config={'DATA_FOLDER': folder}))

            def fetch(address, target, part, on_bytes, stopped, error):
                wanted.append((address, part['sha256']))
                on_bytes(part['size'])
                Path(target).write_bytes(b'x')
                return not stopped()

            with mock.patch('app.services.ocr.models.model_files.fetch', fetch):
                self.assertFalse(models.ready())
                self.assertFalse(models.download(seen.append, lambda: True))
                self.assertEqual(len(wanted), 1)
                self.assertTrue(models.download(seen.append, lambda: False))
            self.assertTrue(models.ready())
            self.assertEqual(round(seen[-1]), 100)
            self.assertEqual({sha for _, sha in wanted}, {part['sha256'] for part in FILES.values()})

    def test_the_models_are_freed_after_a_document(self):
        with mock.patch.dict(page_models.loaded, {'layout': io.BytesIO()}):
            page_models.release()
            self.assertEqual(page_models.loaded, {})


if __name__ == '__main__':
    unittest.main()
