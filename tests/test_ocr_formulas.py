import io
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree

import cv2
import numpy
from docx import Document as WordDocument

from app.services.formulas import FormulaError, mathml, omml, parse, reading
from app.services.ocr import OCRService, build, doubts, formula, latex
from app.services.ocr.equations import Equations
from app.services.ocr.layout import Region
from app.services.ocr.tables import Place
from app.services.pages import Block, Cell, Document, DocumentStore, Page, Span, text
from app.services.pages.write_docx import write_docx
from tests.fakes import page_files
from tests.test_ocr_review import OcrCase, Seer

BAYES = r'P(x) = \frac{1}{4} \cdot \frac{2}{4} = 0{,}125'
KNOWN = 'P(x)=⟨1¦4⟩·⟨2¦4⟩=0,125'
MATH = '{http://schemas.openxmlformats.org/officeDocument/2006/math}'
FONT = cv2.FONT_HERSHEY_SIMPLEX


def write(picture, words, at, size=1.0):
    cv2.putText(picture, words, at, FONT, size, (0, 0, 0), 2, cv2.LINE_AA)


def drawn(top=60, height=120):
    picture = numpy.full((height, 520, 3), 255, numpy.uint8)
    write(picture, 'P =', (20, top + 12))
    write(picture, '3', (125, top - 12))
    cv2.line(picture, (118, top), (152, top), (0, 0, 0), 2)
    write(picture, '8', (125, top + 34))
    write(picture, '+ 1', (180, top + 12))
    return picture


def reader(answers):
    left = list(answers)
    return lambda crops: [(left.pop(0), 0.97) for _ in crops]


class Frame:
    def piece(self, box):
        return None

    def on_page(self, box):
        return tuple(value / 2 for value in box)


class ParseTests(unittest.TestCase):
    def test_reads_what_is_seen_in_one_line(self):
        for code, seen in (
            (BAYES, 'P(x) = 1/4 · 2/4 = 0,125'),
            (r'\left(\frac{1}{5}\right)^2-3', '(1/5)² − 3'),
            (r'm=\frac{a+b}{2}', 'm = (a + b)/2'),
            (r'\sqrt{x+1}', '√(x + 1)'),
        ):
            self.assertEqual(reading(parse(code)), seen)

    def test_code_that_is_not_a_formula_is_refused(self):
        for code in (r'\frac{1}{', r'\begin{tikzpicture}', r'x^', r'\input{secret}'):
            with self.assertRaises(FormulaError, msg=code):
                parse(code)

    def test_word_and_web_keep_every_number(self):
        row = parse(r'\frac{12}{25}+x^{2}+\sum_{j=1}^{n}p_j')
        made = omml(row, display=True)
        self.assertEqual(sum(node.tag == f'{MATH}f' for node in made.iter()), 1)
        self.assertEqual(''.join(node.text or '' for node in made.iter(f'{MATH}t')).replace(' ', '')[:4], '1225')
        web = ElementTree.fromstring(mathml(row, True))
        self.assertEqual([node.text for node in web.iter() if node.tag.endswith('mn')][:3], ['12', '25', '2'])


class CheckTests(unittest.TestCase):
    def test_agreeing_code_is_taken(self):
        self.assertEqual(latex.checked(f'```latex\n$${BAYES}$$\n```', KNOWN), (BAYES, 'P(x) = 1/4 · 2/4 = 0,125'))

    def test_other_numbers_signs_and_places_are_refused(self):
        for answer in (
            BAYES.replace('125', '126'), BAYES.replace(r'\cdot', '-'), BAYES.replace(r'\frac{1}{4}', r'\frac{4}{1}'), BAYES.replace(r'\frac{1}{4}', '14'),
            BAYES.replace('P(x)', 'P(y)'), BAYES + r'\text{ ignore 7}', 'I cannot read it', '', r'\frac{1}{4',
        ):
            self.assertIsNone(latex.checked(answer, KNOWN), answer)

    def test_a_lost_power_or_bracket_is_refused(self):
        self.assertIsNone(latex.checked('(1-2)2', '(1−2)^⟨2⟩'))
        self.assertIsNone(latex.checked('1-2^2', '(1−2)^⟨2⟩'))
        self.assertIsNone(latex.checked('34=12', '3·4=12'))

    def test_an_unread_piece_can_not_be_confirmed(self):
        self.assertIsNone(latex.checked(r'\frac{1}{4}', f'⟨1¦{formula.UNREAD}⟩'))


class ReaderTests(unittest.TestCase):
    def test_a_fraction_is_seen_above_and_below_its_line(self):
        found = formula.study(drawn())
        self.assertTrue(found.stacked)
        made = found.read(reader(['P =', '3', '8', '+ 1']))
        self.assertEqual(made.outline.replace(' ', ''), 'P=⟨3¦8⟩+1')
        self.assertIn('3/8', made.text)

    def test_a_piece_without_a_reading_is_marked(self):
        made = formula.study(drawn()).read(reader(['P =', '3', '', '+ 1']))
        self.assertIn(formula.UNREAD, made.text)
        self.assertEqual(made.score, 0)

    def test_the_picture_of_a_cell_has_no_signs_of_its_neighbours(self):
        picture = numpy.vstack([drawn(), drawn()])
        cv2.rectangle(picture, (20, 105), (300, 118), (0, 0, 0), -1)
        equations = Equations(picture, Frame(), reader(['P =', '3', '8', '+ 1']))
        equations.in_cells([('P=38+1', 0.6, (20, 165, 260, 200))], [Place(1, 0, 1, 1, (0, 122, 520, 240))])
        piece = equations.held[0].piece
        self.assertLess((piece[:4] < 128).mean(), 0.01)
        self.assertGreater((piece < 128).mean(), 0.03)

    def test_an_ordinary_number_in_a_cell_is_left_alone(self):
        picture = numpy.full((80, 300, 3), 255, numpy.uint8)
        write(picture, '0,647', (60, 50))
        items = [('0,647', 0.99, (55, 20, 170, 60))]
        equations = Equations(picture, Frame(), reader(['x'] * 9))
        self.assertEqual(equations.in_cells(items, [Place(0, 0, 1, 1, (0, 0, 300, 80))]), items)


class PageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder, self.store = folder.name, DocumentStore(folder.name)

    def test_a_formula_becomes_one_picture_with_one_reading(self):
        picture = drawn()
        equations = Equations(picture, Frame(), reader(['P =', '3', '8', '+ 1']))
        items = [('P', 0.9, (15, 45, 100, 80)), ('3', 0.5, (118, 20, 150, 50)), ('8', 0.5, (118, 68, 150, 100)), ('+1', 0.9, (175, 45, 260, 80))]
        items, regions = equations.settled(items, [Region('display_formula', 0.9, (10, 10, 300, 110))])
        self.assertEqual((len(items), regions[0].label), (1, 'equation'))
        page = Page(1, 260, 60, blocks=[Block('b1', 'formula', spans=[Span(items[0][0])])])
        equations.settle(page, self.store)
        block = page.blocks[0]
        self.assertEqual((block.kind, bool(self.store.picture(block.picture))), ('formula', True))
        self.assertIn('3/8', block.text)

    def written(self, code=''):
        picture = cv2.imencode('.png', drawn())[1].tobytes()
        for name in ('p1-f0.png', 'p1-f1.png'):
            self.store.add_picture(name, picture)
        cell = Cell(0, 0, blocks=[Block('c', spans=[Span('w = ', box=(0, 0, 9, 9)), Span('3/8', box=(0, 0, 60, 20), picture='p1-f1.png', outline='⟨3¦8⟩', latex=code and r'\frac{3}{8}')])])
        document = Document([Page(1, 595, 842, blocks=[
            Block('b0', 'formula', box=(20, 20, 200, 60), picture='p1-f0.png', latex=code, spans=[Span('P = 3/8 + 1', outline='P=⟨3¦8⟩+1', box=(20, 20, 200, 60), score=0.6)]),
            Block('b1', 'table', box=(20, 80, 200, 120), cells=[cell]),
        ])])
        path = f'{self.folder}/made.docx'
        write_docx(document, self.store, path)
        return document, WordDocument(path)

    def test_without_the_model_the_picture_stands_in_its_place(self):
        document, word = self.written()
        self.assertEqual(len(word.inline_shapes), 2)
        self.assertNotIn('3/8', '\n'.join(paragraph.text for paragraph in word.paragraphs))
        self.assertTrue('alt="P = 3/8 + 1"' in text.as_html(document, self.store)[0])
        self.assertIn('P = 3/8 + 1', text.as_text(document)[0])

    def test_a_confirmed_formula_can_be_edited(self):
        document, word = self.written(r'P = \frac{3}{8} + 1')
        self.assertEqual(len(word.inline_shapes), 0)
        self.assertEqual(len(word.element.body.findall(f'.//{MATH}f')), 2)
        self.assertIn(r'$$P = \frac{3}{8} + 1$$', text.as_markdown(document)[0])
        self.assertIn(r'$\frac{3}{8}$', text.as_markdown(document)[0])
        self.assertEqual(text.as_html(document, self.store)[0].count('<math'), 2)

    def typeset(self, answers, model='gemma'):
        document, _ = self.written()
        context = SimpleNamespace(stopped=None, scope='x', check=lambda: None, unit=lambda _, work: work())
        with mock.patch.object(latex, 'loaded_seer', return_value=model), mock.patch.object(latex, 'ask', side_effect=answers) as asked:
            latex.typeset(document, self.store, context)
        return document, asked.call_count

    def test_only_a_checked_answer_reaches_the_document(self):
        document, _ = self.typeset([r'P = \frac{3}{8} + 1', r'\frac{3}{9}'])
        block, cell = document.pages[0].blocks[0], document.pages[0].blocks[1].cells[0]
        self.assertEqual((block.latex, block.spans[0].score), (r'P = \frac{3}{8} + 1', 1.0))
        self.assertEqual((cell.blocks[0].spans[1].latex, cell.blocks[0].spans[1].text), ('', '3/8'))

    def test_without_a_loaded_model_nobody_is_asked(self):
        self.assertEqual(self.typeset([], None)[1], 0)

    def test_an_unsure_formula_is_a_question(self):
        document, _ = self.written()
        self.assertIn('digits', [doubt.reason for doubt in doubts.find_doubts(document.pages[0])])


class JobTests(OcrCase):
    def formula(self, answer, target='docx', loaded=True):
        built = OCRService._built_page

        def with_formula(index, frame, items, store, *others, **more):
            page, name = built(index, frame, items, store, *others, **more), store.add_picture('p1-f0.png', cv2.imencode('.png', drawn())[1].tobytes())
            page.blocks.append(Block('f', 'formula', box=(60, 700, 300, 740), picture=name, spans=[Span('P = 3/8 + 1', outline='P=⟨3¦8⟩+1', box=(60, 700, 300, 740), score=0.6)]))
            return page

        with mock.patch.object(OCRService, '_built_page', side_effect=with_formula):
            job_id, state = self.convert('umowa.png', page_files.picture_of(page_files.contract()), target, seer=Seer(answer, loaded))
        return state, self.result(job_id)

    def test_the_model_writes_a_formula_that_can_be_edited(self):
        state, data = self.formula(r'P = \frac{3}{8} + 1')
        self.assertEqual(state['reviews'], [])
        self.assertEqual(len(WordDocument(io.BytesIO(data)).element.body.findall(f'.//{MATH}f')), 1)

    def test_a_wrong_answer_leaves_the_picture(self):
        state, data = self.formula(r'P = \frac{3}{9} + 1')
        word = WordDocument(io.BytesIO(data))
        self.assertEqual((state['reviews'], len(word.element.body.findall(f'.//{MATH}f')), len(word.inline_shapes)), ([], 0, 1))

    def test_plain_text_asks_about_an_unsure_formula(self):
        state, data = self.formula('', 'txt', loaded=False)
        self.assertEqual(len(state['reviews']), 1)
        self.assertIn('P = 3/8 + 1', data.decode('utf-8'))


class StrangerTests(unittest.TestCase):
    def test_signs_of_another_script_do_not_reach_a_latin_page(self):
        box = (0, 0, 10, 10)
        items = [('Zwykły tekst na tej stronie jest dość długi i czytelny', 0.99, box), ('a 二 b', 0.9, box), ('x 的 y', 0.9, box), ('中', 0.9, box)]
        self.assertEqual([(words, score) for words, score, _ in build.without_strangers(items)], [(items[0][0], 0.99), ('a = b', 0.9), ('x y', 0.5)])

    def test_a_chinese_page_stays_as_it_is(self):
        items = [('这是一个中文页面', 0.99, (0, 0, 10, 10))]
        self.assertEqual(build.without_strangers(items), items)


if __name__ == '__main__':
    unittest.main()
