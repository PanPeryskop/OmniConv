import time
import unittest

from app.services.personal_data import WrittenForms

LEASE = 'Umowa pomiędzy Bronisławem Zmyślonym, a Żanetą\nŁącką-Próbną. Markowi Kowalskiemu wydano klucze. Podpis: Marek Kowalski. Panu Zenonowi dziękujemy, Agnieszce też. Rozmowa z Pawłem. Dla Magdy Próbnej. Pani Magdzie Próbnej i Robercie Fikcyjnym. ul. Udawanej 7a, 00-998 Wymyślin'


class WrittenFormsTest(unittest.TestCase):
    def test_a_name_is_found_in_the_forms_used_in_the_text(self):
        written = WrittenForms(LEASE)
        for phrase, forms in {
            'Bronisław Zmyślony': ['Bronisławem Zmyślonym'], 'Żaneta Łącka-Próbna': ['Żanetą Łącką-Próbną'], 'Marek Kowalski': ['Marek Kowalski', 'Markowi Kowalskiemu'],
            'Zenon': ['Zenonowi'], 'Paweł': ['Pawłem'], 'Magda Próbna': ['Magdy Próbnej', 'Magdzie Próbnej'], 'Robert Fikcyjny': ['Robercie Fikcyjnym'], 'ul. Udawana 7a': ['ul. Udawanej 7a'],
        }.items():
            with self.subTest(phrase):
                self.assertEqual(sorted(written.of(phrase)), sorted(forms))

    def test_a_different_name_is_not_taken_for_a_form(self):
        written = WrittenForms('Jan Nowakowski, Janusz Nowak, Anna Kowal, ul. Udawanej 17, panna Marta')
        for phrase in ('Jan Nowak', 'Anna Kowalska', 'ul. Udawana 7', 'Marek', 'Peter Notinhere', '...'):
            with self.subTest(phrase):
                self.assertEqual(written.of(phrase), [])

    def test_a_long_text_is_quick(self):
        text = 'Bronisławem Zmyślonym i Bronisławą Zmyśloną. ' * 20000
        started = time.perf_counter()
        self.assertEqual(len(WrittenForms(text).of('Bronisław Zmyślony')), 2)
        self.assertLess(time.perf_counter() - started, 5)


if __name__ == '__main__':
    unittest.main()
