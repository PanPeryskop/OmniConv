import json
import unittest
from unittest.mock import patch

from app.services.anki_text import restore_math
from app.services.broken_math import mended
from app.services.library import LibraryStore, library

OPEN = r'$\text{RSI} \text{ od } 70 \text{ wzwyż: instrument wykupiony (możliwe osłabienie ruchu).'
CUT = r'$\(\text{RSI} \text{ od\) } \(70 \text{\) wzwyż: instrument wykupiony (możliwe osłabienie ruchu).'
WHOLE = 'RSI od 70 wzwyż: instrument wykupiony (możliwe osłabienie ruchu).'
FINE = [
    r'\(RSI = 100 - (100/(1 + RS))\)', r'\(\frac{\text{wzrosty} }{\text{spadki} }\) i dalej', r'\[\sum_{i=1}^{n} x_i\]', 'Cena to $5 i $10.',
    r'\(x_{\text{max} }\) rośnie', r'Zbiór \(\{1, 2\}\)', 'Zwykły tekst {z klamrą} i dolarem $',
]


class BrokenMathTests(unittest.TestCase):
    def test_a_formula_that_was_not_closed_is_read_as_words(self):
        self.assertEqual(restore_math(OPEN), WHOLE)
        self.assertEqual(restore_math(r'$\text{RSI} \text{ wokół } 50: brak trendu.'), 'RSI wokół 50: brak trendu.')

    def test_a_formula_stays_in_its_line(self):
        text = '- Poziomy:\n  - $\\text{RSI} \\text{ od } 70\n  - $\\text{RSI} \\text{ od } 30\n  - \\alpha\n  - \\beta'
        self.assertEqual(restore_math(text), '- Poziomy:\n  - RSI od 70\n  - RSI od 30\n  - \\(\\alpha\\)\n  - \\(\\beta\\)')

    def test_a_formula_with_words_only_is_text(self):
        self.assertEqual(restore_math(r'- $\text{RSI} \text{ od } 30 \text{ w dół}$: wyprzedany'), '- RSI od 30 w dół: wyprzedany')

    def test_words_inside_a_fraction_stay_in_the_formula(self):
        self.assertEqual(restore_math(r'RS = \frac{\text{avg gain}}{\text{avg loss}} i dalej'), r'\(RS = \frac{\text{avg gain}}{\text{avg loss}}\) i dalej')

    def test_good_text_does_not_change(self):
        for text in FINE:
            with self.subTest(text):
                self.assertEqual(restore_math(text), text)
                self.assertEqual(mended(text), text)

    def test_every_moment_of_writing_gives_whole_formulas(self):
        text = '- ' + OPEN + '\n- ' + r'\(RS = \frac{\text{a b}}{c}\) oraz $x^{2}$ i $\text{RSI} \text{ od } 5$.'
        for end in range(len(text) + 1):
            shown = restore_math(text[:end])
            self.assertEqual(shown.count(r'\text{ od\)'), 0)
            self.assertEqual(mended(shown), shown)

    def test_a_saved_note_is_shown_whole(self):
        note = {'sections': [{'text': f'- {CUT}\n- drugi', 'places': [{'page': 1}]}]}
        self.assertEqual(mended(note), {'sections': [{'text': f'- {WHOLE}\n- drugi', 'places': [{'page': 1}]}]})

    def test_a_saved_answer_is_shown_whole(self):
        rows = {'id': '1', 'library_id': 'a', 'turns': json.dumps([{'id': '1', 'question': 'RSI?', 'answer': CUT}, {'id': '2', 'question': 'Dalej?'}])}
        with patch.object(LibraryStore, 'child', return_value=rows):
            turns = library.talk('1', 'ktos')['turns']
        self.assertEqual([turn.get('answer', '') for turn in turns], [WHOLE, ''])


if __name__ == '__main__':
    unittest.main()
