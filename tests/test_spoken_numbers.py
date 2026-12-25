import unittest

from app.services.lecture_note import unknown_numbers
from app.utils.spoken_numbers import spoken_numbers


class SpokenNumbersTest(unittest.TestCase):
    def test_numbers_said_in_words(self):
        for text, number in (
            ('ma liczyć czterdzieści osób', 40), ('do dwunastu dni', 12), ('trzynastego stycznia', 13), ('o dziesiątej', 10), ('sześć tysięcy złotych', 6000),
            ('dwa tysiące czterysta pięćdziesiąt złotych', 2450), ('sto dwadzieścia trzy', 123), ('dwudziestego szóstego czerwca', 26), ('pięćdziesięciu', 50),
            ('twenty-four people', 24), ('two hundred and fifty', 250), ('three thousand', 3000), ('vierundzwanzig Stunden', 24), ('zweihundert', 200),
            ('treinta y dos días', 32), ('veintitrés', 23), ('dos mil quinientos', 2500),
        ):
            with self.subTest(text=text):
                self.assertIn(number, spoken_numbers(text))

    def test_separate_numbers_are_not_added(self):
        found = spoken_numbers('dwadzieścia trzydzieści, pięć, sześć')
        self.assertEqual(found, {20, 30, 5, 6})
        self.assertEqual(spoken_numbers('Stół stoi w tysiącletnim domu, a sen był mily.'), set())

    def test_an_answer_with_digits_agrees_with_a_recording(self):
        said = [{'text': 'Następne spotkanie robimy trzynastego stycznia o dziesiątej, próba ma czterdzieści osób.'}]
        self.assertEqual(unknown_numbers('Spotkanie **13 stycznia o 10:00**, próba: 40 osób.', said), [])
        self.assertEqual(unknown_numbers('Spotkanie 14 stycznia o 10:30, próba: 45 osób.', said), ['14', '30', '45'])


if __name__ == '__main__':
    unittest.main()
