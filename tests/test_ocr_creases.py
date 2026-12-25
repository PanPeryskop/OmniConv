import cv2

from tests.test_ocr_document import PageCase, grid, line, region

BOX = (90, 790, 1110, 960)
WORDS = (('Payment', 'Amount', 'Due'), ('Rent', '$1,450', '1 March'), ('Deposit', '$2,900', '3 March'))
WHOLE, HAIR = (0, 0, 0), (170, 170, 170)


class CreaseTests(PageCase):
    def columns(self, lines, words=WORDS, places=(0, 1, 3)):
        for row in range(4):
            cv2.line(self.picture, (100, 800 + row * 50), (1100, 800 + row * 50), WHOLE, 2)
        for column, color in enumerate(lines):
            if color:
                cv2.line(self.picture, (100 + column * 250, 800), (100 + column * 250, 950), color, 2)
        items = [line(text, 115 + place * 250, 810 + row * 50, 110) for row, texts in enumerate(words) for place, text in zip(places, texts)]
        table = self.page(items, [region('table', *BOX)], grid(3, 4)).blocks[0]
        return [[cell.text for cell in row] for row in table.rows()]

    def fold(self, x, dark=25):
        self.picture[:, x:] = 240
        self.picture[:, x - 2:x + 2] = 240 - dark

    def test_a_fold_of_the_paper_does_not_make_a_column(self):
        self.fold(600)
        self.assertEqual(self.columns((WHOLE, WHOLE, None, WHOLE, WHOLE)), [list(row) for row in WORDS])

    def test_an_empty_column_between_real_lines_stays(self):
        self.assertEqual([row[2] for row in self.columns((WHOLE,) * 5)], ['', '', ''])

    def test_an_empty_column_between_real_lines_stays_on_folded_paper(self):
        self.fold(700)
        self.assertEqual([row[2] for row in self.columns((WHOLE,) * 5)], ['', '', ''])

    def test_an_empty_last_column_stays(self):
        self.assertEqual([len(row) for row in self.columns((WHOLE,) * 5, places=(0, 1, 2))], [4, 4, 4])

    def test_an_empty_column_between_thin_grey_lines_stays(self):
        self.assertEqual([len(row) for row in self.columns((WHOLE, HAIR, HAIR, HAIR, WHOLE))], [4, 4, 4])

    def test_a_table_without_vertical_lines_is_left_alone(self):
        self.fold(600)
        self.assertEqual([len(row) for row in self.columns((None,) * 5)], [4, 4, 4])

    def test_a_column_with_any_text_stays(self):
        self.fold(600)
        self.assertEqual(self.columns((WHOLE, WHOLE, None, WHOLE, WHOLE), (*WORDS[:2], ('Deposit', '$2,900', 'paid', '3 March')), (0, 1, 2, 3))[2], ['Deposit', '$2,900', 'paid', '3 March'])
