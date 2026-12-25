import unittest

from app.services.translation.checks import check, detect
from app.utils.language import guess_language

FORMULAS = 'Podział 1\nGini(S1)= 1-(2/2)^2-(0/2)^2=0\nGini_SPLIT(S|S1,S2)=2/8*0+6/8*0,44=0,33\nEntropia(S)=1\nOszczędności\nWykształcenie\nGain(Oszczędności)=E(S)-E(Oszczędności)=0,5'
TEXTS = {
    'pl': 'Umowa o dzieło z dnia 3 marca. Wykonawca odda pracę w terminie i bez wad.',
    'en': 'The contract of 3 March. The contractor will deliver the work on time and without defects.',
    'de': 'Der Vertrag vom 3. März. Der Auftragnehmer liefert die Arbeit pünktlich und ohne Mängel.',
    'es': 'El contrato del 3 de marzo. El contratista entregará los trabajos a tiempo y sin defectos, según el plan.',
    'cs': 'Smlouva o dílo ze dne 3. března. Zhotovitel odevzdá práci včas a bez vad, jak je v ní uvedeno, nebo podle dohody.',
}


class LanguageTest(unittest.TestCase):
    def test_ordinary_texts_are_recognised(self):
        for language, text in TEXTS.items():
            with self.subTest(language=language):
                self.assertEqual(detect(text), language)
                if language != 'cs':
                    self.assertEqual(guess_language(text), language)

    def test_letters_in_formulas_are_not_words(self):
        self.assertEqual(detect(FORMULAS), 'pl')
        for text in ('S = v * t\ns = 5\nv = 3\nS(v) = a', 'y = 2x + 3\ny = z\nz = y\ny = 1'):
            with self.subTest(text=text):
                self.assertEqual((detect(text), guess_language(text)), ('und', 'und'))

    def test_a_few_words_with_own_letters_are_enough(self):
        self.assertEqual(detect('Wykształcenie\nOszczędności\nDochód'), 'pl')
        self.assertEqual(detect('Größe\nGewicht\nHöhe'), 'de')

    def test_foreign_names_do_not_change_the_language(self):
        self.assertEqual(detect('The parties are Łukasz Żółć and Zażółć Gęślą, living in the city of Łódź, and the seller is Świętosława.'), 'en')
        self.assertEqual(check('Łukasz Żółć mieszka w mieście Łódź przy ulicy Świętej', 'Łukasz Żółć lives in Łódź at Święta Street', ('pl', 'en')), [])

    def test_a_formula_does_not_wait_for_a_translation(self):
        for text in ('Gini(S1)= 1-(2/2)^2-(0/2)^2=0', 'Twoing(S|S1,S2)=(2/8*6/8)/4', 'Gini(S2)=1/2'):
            with self.subTest(text=text):
                self.assertEqual(check(text, text, ('pl', 'en')), [])
        self.assertEqual(check('Oszczędności', 'Oszczędności', ('pl', 'en')), ['language'])
        self.assertEqual(check('Wynik = zysk podzielony przez koszt', 'Wynik = zysk podzielony przez koszt', ('pl', 'en')), ['language'])


if __name__ == '__main__':
    unittest.main()
