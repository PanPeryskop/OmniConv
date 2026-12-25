import os
import tempfile
import unittest

import pymupdf

from app.services import pdf_compare
from tests import contract_files as files


class PdfPairTest(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))

    def path(self, name):
        return os.path.join(self.folder, name)

    def compare(self, old, new, **looks):
        return pdf_compare.compare(files.pdf(old, self.path('a.pdf')), files.pdf(new, self.path('b.pdf'), **looks))

    def test_another_look_of_the_same_contract_has_no_changes(self):
        made = files.contract()
        for looks in ({}, {'size': 9}, {'margin': 100}, {'size': 12.5, 'margin': 60}):
            with self.subTest(**looks):
                self.assertEqual(self.compare(made, made, **looks)['changes'], [])

    def test_every_planted_change_is_found(self):
        made = files.contract()
        old = files.pdf(made, self.path('old.pdf'))
        for name in files.PLANTED:
            with self.subTest(change=name):
                result = pdf_compare.compare(old, files.pdf(files.changed(made, [name]), self.path('new.pdf'), size=10))
                self.assertLessEqual(1, result['total'])
                self.assertLessEqual(result['total'], 2, [(item['before'], item['after']) for item in result['changes']])
        self.assertEqual(self.compare(made, files.changed(made))['counts']['moved'], 1)

    def test_a_word_divided_between_lines_is_one_word(self):
        for name, lines in (('a.pdf', ['Strony ustalają warunki współpracy oraz', 'zasady rozliczeń.']), ('b.pdf', ['Strony ustalają warunki współ-', 'pracy oraz zasady rozliczeń.'])):
            made = files.Sheets('', 11, 72)
            for line in lines:
                made.text(line)
            made.save(self.path(name))
        self.assertEqual(pdf_compare.compare(self.path('a.pdf'), self.path('b.pdf'))['changes'], [])

    def test_a_turned_page_shows_the_change_in_the_right_place(self):
        with pymupdf.open(files.pdf(files.changed(files.contract(), ['percent']), self.path('c.pdf'), header=False)) as document:
            document[0].set_rotation(90)
            document.save(self.path('b.pdf'))
        files.pdf(files.contract(), self.path('a.pdf'), header=False)
        item, = pdf_compare.compare(self.path('a.pdf'), self.path('b.pdf'))['changes']
        self.assertEqual((item['before'], item['after']), ('5%', '15%'))
        left, right = item['left'][0]['box'], item['right'][0]['box']
        self.assertAlmostEqual(1 - left[1], right[2], delta=0.03)


if __name__ == '__main__':
    unittest.main()
