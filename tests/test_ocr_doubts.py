import unittest

from app.services.ocr import doubts
from app.services.pages import Block, Cell, Page, Span

GOOD_NIP, BAD_NIP = '525-000-91-57', '525-000-91-56'
ACCOUNT = 'PL61 1090 1014 0000 0712 1981 2874'


def page_of(*lines, table=(), header=False):
    blocks = [Block(f'b{number}', spans=[Span(text, box=(50, 50 + number * 20, 300, 62 + number * 20), score=score)]) for number, (text, score) in enumerate(lines)]
    if table:
        cells = [
            Cell(row, column, header=header and not row, blocks=[Block(f't-{row}-{column}', spans=[Span(text, box=(50 + column * 90, 400 + row * 20, 130 + column * 90, 412 + row * 20), score=score)])])
            for row, values in enumerate(table) for column, (text, score) in enumerate(value if isinstance(value, tuple) else (value, 0.99) for value in values)
        ]
        blocks.append(Block('t', 'table', box=(50, 400, 500, 600), cells=cells))
    return Page(1, 595, 842, blocks=blocks)


def found_in(*lines, table=(), header=False):
    page = page_of(*((line, 0.99) if isinstance(line, str) else line for line in lines), table=table, header=header)
    doubts.mended(page)
    found = doubts.find_doubts(page)
    return page, [(doubt.reason, doubt.choices[0].text if doubt.choices else '', [choice.text for choice in doubt.choices[1:]]) for doubt in found]


class NumberTests(unittest.TestCase):
    def reasons(self, *lines, **more):
        return [reason for reason, _, _ in found_in(*lines, **more)[1]]

    def test_a_clear_page_has_nothing_to_check(self):
        lines = (f'NIP: {GOOD_NIP}', f'Konto: {ACCOUNT}', 'Umowa z dnia 05.03.2026 r.', 'Kwota 1 250,00 zł', 'Do 10 l wody', 'Sala 5B, numer A10', 'H2O i CO2')
        self.assertEqual(self.reasons(*lines), [])

    def test_wrong_check_digits_are_shown_even_when_the_reading_is_sure(self):
        for line in (f'NIP: {BAD_NIP}', 'PESEL 44051401358', 'REGON: 123456786', f'Nr konta: {ACCOUNT[:-1]}5', 'IBAN: DE12 5001 0517 0648 4898 91'):
            with self.subTest(line=line):
                self.assertEqual(self.reasons(line), ['checksum'])

    def test_a_right_check_digit_settles_a_weak_reading(self):
        self.assertEqual(self.reasons((f'NIP: {GOOD_NIP}', 0.8), ('PESEL 44051401359', 0.8), (f'Nr konta: {ACCOUNT}', 0.8)), [])

    def test_a_weak_reading_of_digits_is_shown(self):
        self.assertEqual(self.reasons(('Kwota 1 250,00 zł', 0.9), ('Zwykły tekst', 0.92), ('Słaby tekst', 0.7)), ['digits', 'low_score'])

    def test_a_day_that_does_not_exist_is_shown(self):
        self.assertEqual(self.reasons('Termin: 31.02.2026', 'Termin: 2026-13-41', 'Due 12/31/2026', 'Wersja 1.2.3'), ['no_such_date', 'no_such_date'])

    def test_a_letter_inside_a_number_gets_a_proposal(self):
        _, found = found_in('Razem 1O5,00 zł', 'Kwota l25,50')
        self.assertEqual(found, [('digits', 'Razem 1O5,00 zł', ['Razem 105,00 zł']), ('digits', 'Kwota l25,50', ['Kwota 125,50'])])


class TableTests(unittest.TestCase):
    ROWS = (('Krzesło', '4', '120,00 zł', '480,00 zł'), ('Stół', '2', '350,00 zł', '700,00 zł'), ('Lampa', '3', '89,50 zł', '268,50 zł'))

    def test_a_table_that_adds_up_settles_weak_digits(self):
        rows = [[*row[:3], (row[3], 0.85)] for row in self.ROWS]
        self.assertEqual(found_in(table=[*rows, ('Razem', '', '', ('1 448,50 zł', 0.8))])[1], [])

    def test_a_wrong_product_is_shown_with_the_computed_one(self):
        rows = [*self.ROWS[:2], ('Lampa', '3', '89,50 zł', '263,50 zł'), ('Biurko', '1', '500,00 zł', '500,00 zł')]
        self.assertEqual(found_in(table=rows)[1], [('sum', '263,50 zł', ['268,50 zł'])])

    def test_a_table_without_any_relation_is_left_alone(self):
        rows = (('Maj', '4,1', '3,8', '7,7'), ('Czerwiec', '5,2', '6,1', '8,3'), ('Lipiec', '5,9', '0,3', '9,7'))
        self.assertEqual(found_in(table=rows)[1], [])

    def test_points_read_in_place_of_commas_are_mended_only_in_the_same_column(self):
        rows = (('3.1', '1,5'), ('3.2', '2.5'), ('3.3', '7,5'), ('4.1', '8,5'))
        page, _ = found_in('Średnia żółć', table=rows)
        self.assertEqual([[cell.text for cell in row] for row in page.blocks[-1].rows()], [['3.1', '1,5'], ['3.2', '2,5'], ['3.3', '7,5'], ['4.1', '8,5']])


class LetterTests(unittest.TestCase):
    def test_letters_that_cannot_be_polish_are_mended(self):
        page, _ = found_in('Cena 640 zl', 'llość', 'Żródło wody', 'Będzie dobrze')
        self.assertEqual([block.text for block in page.blocks], ['Cena 640 zł', 'Ilość', 'Źródło wody', 'Będzie dobrze'])

    def test_spanish_words_stay_in_a_document_with_polish_letters(self):
        lines = ('Zażółć gęślą jaźń', 'llamar, llave, Llegada, lluvia', 'lleno y llorar, la llanura', 'llość: 4, lloczyn, llustracja', 'w ilości 5')
        page, _ = found_in(*lines)
        self.assertEqual([block.text for block in page.blocks], [*lines[:3], 'Ilość: 4, Iloczyn, Ilustracja', lines[4]])

    def test_other_languages_are_left_alone(self):
        page, _ = found_in('llama llega a la calle', '640 zl')
        self.assertEqual([block.text for block in page.blocks], ['llama llega a la calle', '640 zl'])


if __name__ == '__main__':
    unittest.main()
