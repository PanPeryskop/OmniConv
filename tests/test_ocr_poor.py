import unittest

from app.services.ocr import doubts
from app.services.pages import Block, Cell, Document, Page, Span
from tests.fakes import page_files
from tests.test_ocr_review import OcrCase

WORDS = 'Najemca płaci czynsz do dnia dziesiątego'


def page(*scores, kind='paragraph'):
    return Page(1, 595, 842, blocks=[Block(f'b{number}', kind, spans=[Span(WORDS, score=score)]) for number, score in enumerate(scores)])


class PoorPageTests(unittest.TestCase):
    def test_a_page_read_mostly_badly_is_counted(self):
        self.assertEqual(doubts.poor_pages(Document([page(0.55, 0.6, 0.97), page(0.99, 0.98, 0.6), page(0.7, 0.75)])), 2)

    def test_cells_count_like_the_rest(self):
        cells = [Cell(0, number, blocks=[Block(f'c{number}', spans=[Span(WORDS, score=0.5)])]) for number in range(3)]
        self.assertEqual(doubts.poor_pages(Document([Page(1, 595, 842, blocks=[Block('t', 'table', cells=cells)])])), 1)

    def test_formulas_drawings_and_a_few_words_do_not_count(self):
        self.assertEqual(doubts.poor_pages(Document([page(0.1, 0.2, kind='formula'), page(0.1, 0.2, kind='picture'), Page(3, 595, 842, blocks=[Block('b', spans=[Span('Ala', score=0.3)])])])), 0)


class PoorFileTests(OcrCase):
    def notes(self, target, scores):
        _, state = self.convert('umowa.png', page_files.picture_of(page_files.contract()), target, scores)
        return {note['code']: note['count'] for note in state.get('notes') or []}

    def test_the_user_is_told_in_every_kind_of_file(self):
        class Weak(dict):
            def get(self, _key, _default=None):
                return 0.6
        for target in ('docx', 'txt', 'pdf'):
            with self.subTest(target=target):
                self.assertEqual(self.notes(target, Weak(x=1)).get('note_ocr_poor'), 1)

    def test_a_clear_page_has_no_such_note(self):
        self.assertNotIn('note_ocr_poor', self.notes('docx', None))
