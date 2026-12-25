import os
import shutil
import tempfile
import unittest

import pymupdf

from app.services import pdf_ai
from app.services import pdf_editor as pe

FIRST = (
    'Umowa zostaje zawarta na czas nieokreślony i wchodzi w życie z dniem podpisania przez obie strony. Wynajmujący oświadcza, '
    'że jest właścicielem lokalu mieszkalnego położonego w Warszawie, a Najemca zobowiązuje się do płacenia czynszu.'
)
SECOND = (
    'Czynsz najmu płatny jest z góry do dziesiątego dnia każdego miesiąca kalendarzowego na rachunek bankowy Wynajmującego. '
    'W razie opóźnienia Wynajmujący może naliczyć odsetki ustawowe za każdy dzień zwłoki.'
)
SIZE = 11
STEP = 15
FONT = pymupdf.Font('helv')


def length(text):
    return FONT.text_length(text, fontsize=SIZE)


def put(writer, x, y, text):
    writer.append((x, y), text, font=FONT, fontsize=SIZE)


def justified(writer, x, y, width, text, column=None):
    lines = [[]]
    for word in text.split():
        if lines[-1] and length(' '.join([*lines[-1], word])) > width:
            lines.append([])
        lines[-1].append(word)
    top = y
    for number, words in enumerate(lines):
        if column and number == column[0]:
            x, y = x + column[1], top
        last = number == len(lines) - 1
        gap = length(' ') if last or len(words) < 2 else (width - sum(map(length, words))) / (len(words) - 1)
        at = x
        for word in words:
            put(writer, at, y, word)
            at += length(word) + gap
        y += STEP
    return y


def table(writer, x, y, rows, widths, align='left'):
    for row in rows:
        at = x
        for cell, width in zip(row, widths):
            put(writer, at if align == 'left' else at + width - length(cell), y, cell)
            at += width + 12
        y += STEP
    return y


class ParagraphTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def texts(self, draw):
        path = os.path.join(self.folder, 'page.pdf')
        with pymupdf.open() as doc:
            page = doc.new_page(width=595, height=842)
            writer = pymupdf.TextWriter(page.rect)
            draw(page, writer)
            writer.write_text(page)
            doc.save(path)
        self.blocks = pe.render_preview(path, 0, [], 200)['blocks']
        return [pdf_ai.block_text(block) for block in self.blocks]

    def test_justified_text_stays_in_paragraphs_at_every_width(self):
        for width in (120, 180, 230, 300, 480):
            def draw(_page, writer, width=width):
                justified(writer, 50, justified(writer, 50, 60, width, FIRST) + 12, width, SECOND)
            with self.subTest(width=width):
                self.assertEqual(self.texts(draw), [FIRST, SECOND])
                self.assertEqual([block['align'] for block in self.blocks], ['justify', 'justify'])

    def test_two_justified_columns_are_not_mixed(self):
        def draw(_page, writer):
            justified(writer, 50, 60, 230, FIRST)
            justified(writer, 294, 60, 230, SECOND)
        self.assertEqual(self.texts(draw), [FIRST, SECOND])

    def test_paragraph_broken_between_columns_keeps_its_last_line(self):
        for rows in range(3, 8):
            def draw(_page, writer, rows=rows):
                justified(writer, 50, 60, 180, FIRST, column=(rows, 200))
            with self.subTest(rows=rows):
                found = self.texts(draw)
                self.assertEqual((len(found), ' '.join(found)), (2, FIRST))

    def test_justified_table_cells_are_not_mixed(self):
        def draw(page, writer):
            for number, text in enumerate((FIRST, SECOND)):
                justified(writer, 54 + number * 200, 60, 190, text)
                page.draw_rect((50 + number * 200, 45, 250 + number * 200, 250))
        self.assertEqual(self.texts(draw), [FIRST, SECOND])

    def test_table_cells_stay_apart(self):
        rows = [['Lp.', 'Nazwa', 'Cena'], ['1', 'Krzesło', '250,00'], ['2', 'Biurko', '1899,00'], ['3', 'Szafa', '75,50']]
        for align in ('left', 'right'):
            for lines in (False, True):
                def draw(page, writer, align=align, lines=lines):
                    table(writer, 60, 60, rows, (40, 90, 80), align)
                    for x in (55, 106, 208, 300) if lines else ():
                        page.draw_line((x, 45), (x, 120))
                with self.subTest(align=align, lines=lines):
                    self.assertEqual(sorted(self.texts(draw)), sorted(cell for row in rows for cell in row))

    def test_table_as_wide_as_the_text_above_stays_apart(self):
        rows = [['Netto', '5205,00'], ['VAT', '1197,15'], ['Brutto', '6402,15']]

        def draw(_page, writer):
            y = justified(writer, 50, 60, 180, FIRST)
            table(writer, 50, y, rows, (80, 88), 'right')
        cells = {cell for row in rows for cell in row}
        self.assertLessEqual(cells, set(self.texts(draw)))

    def test_labels_tabs_and_contents_stay_apart(self):
        rows = [['Imię:', 'Jan'], ['Nazwisko:', 'Kowalski'], ['Adres:', 'Długa 5']]
        contents = [['Wstęp', '3'], ['Metoda', '12'], ['Wyniki', '27']]

        def draw(_page, writer):
            table(writer, 60, 60, rows, (80, 90))
            table(writer, 60, 200, [[name, page] for name, page in contents], (60, 400), 'right')
        found = self.texts(draw)
        self.assertEqual(sorted(found), sorted(cell for row in [*rows, *contents] for cell in row))

    def test_turned_text_is_reported_as_text_that_cannot_be_changed(self):
        path = os.path.join(self.folder, 'turned.pdf')
        with pymupdf.open() as doc:
            page = doc.new_page(width=400, height=400)
            page.insert_text((60, 60), 'Zwykły tekst', fontname='helv')
            page.insert_text((60, 300), 'PIONOWY NAPIS', rotate=90)
            page.insert_text((200, 200), 'SZKIC', morph=(pymupdf.Point(200, 200), pymupdf.Matrix(45)))
            doc.save(path)
        layout = pe.render_preview(path, 0, [], 200)
        self.assertEqual(len(layout['blocks']), 1)
        self.assertEqual([(item['text'], item['angle']) for item in layout['fixed_text']], [('PIONOWY NAPIS', 90), ('SZKIC', 45)])
        x0, y0, x1, y1 = layout['fixed_text'][0]['bbox']
        self.assertTrue(x0 < 60 and y1 <= 301 and y1 - y0 > x1 - x0)

    def test_rule_between_words_keeps_them_apart(self):
        def draw(page, writer):
            justified(writer, 50, 60, 120, FIRST)
            page.draw_line((110, 45), (110, 300))
        self.assertGreater(len(self.texts(draw)), 1)


if __name__ == '__main__':
    unittest.main()
