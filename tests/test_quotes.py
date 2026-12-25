import unittest

from app.services.anki_text import locate
from app.services.quote_facts import nearly_stated

PROFIT = 'Zysk netto spółki w roku obrotowym 2025 wyniósł 150 mln zł, a przychody ze sprzedaży wzrosły do 1 250 mln zł. Cel sprzedażowy na rok 2025 został osiągnięty przed czasem.'
DRUG = 'Dawka dobowa paracetamolu u osoby dorosłej nie powinna przekraczać 4 g. Leku nie wolno podawać dzieciom poniżej 3 roku życia bez zgody lekarza. Pojedyncza tabletka zawiera 500 mg substancji czynnej.'
CONTRACT = 'Umowa została zawarta w dniu 5 marca 2026 roku w Katowicach. Termin płatności faktury upływa 05.04.2026. Kara umowna wynosi 1.500,00 zł za każdy dzień zwłoki.'
GERMAN = 'Der Vertrag beginnt am 1. März 2026 und endet am 31. Dezember 2027. Das Medikament ist für Kinder nicht geeignet. Die Kosten betragen 12.500 Euro pro Jahr.'
SPANISH = 'La reunión se celebró el 15 de abril de 2026 en Madrid. El tratamiento no es necesario para los pacientes menores de 12 años. El presupuesto asciende a 3.400 euros.'
ENGLISH = "The treaty was signed on July 4, 2019 by twelve countries. The committee did not approve the budget of 2,500 dollars. Water boils at 100 degrees at sea level."
PHYSICS = 'Prędkość światła w próżni wynosi około 3·10^8 m/s i jest stała. Napięcie w obwodzie wynosi U = 5 V. Temperatura krzepnięcia roztworu spadła do -5 stopni Celsjusza w ciągu doby.'
BROKEN = 'Głównym celem tera-\npii jest zmniej-\nszenie stanu zapalnego u 1000\npacjentów w ciągu trzech tygodni leczenia szpitalnego.'
TABLE = 'Zysk netto w roku 2024 wyniósł 140 mln zł według sprawozdania. Zysk netto w roku 2025 wyniósł 150 mln zł według sprawozdania.'
CELLS = 'Mitoza jest podziałem komórki, w którym powstają dwie komórki potomne [12] o takiej samej liczbie chromosomów. Komórka nieobecna w preparacie jest pomijana.'
SCANNED = 'Rezystancja przewodu miedzianego o dtugości 15O metrów wynosi około l2 omów w temperaturze pokojowej.'

GOOD = [
    (PROFIT, 'Zysk netto spółki w roku obrotowym 2025 wyniósł 150 mln zł'),
    (PROFIT, 'przychody ze sprzedaży wzrosły do 1250 mln zł'),
    (PROFIT, 'przychody ze sprzedaży wzrosły do 1.250 mln zł'),
    (PROFIT, 'Zysk netto spółki ... wyniósł 150 mln zł'),
    (DRUG, 'Dawka dobowa paracetamolu u osoby dorosłej nie powinna przekraczać 4 g'),
    (DRUG, 'Pojedyncza tabletka zawiera 500mg substancji czynnej'),
    (CONTRACT, 'Umowa została zawarta w dniu 5 marca 2026 r. w Katowicach'),
    (CONTRACT, 'Termin płatności faktury upływa 5.04.2026'),
    (CONTRACT, 'Kara umowna wynosi 1 500,00 zł za każdy dzień zwłoki'),
    (GERMAN, 'Der Vertrag beginnt am 1. März 2026 und endet am 31. Dezember 2027'),
    (GERMAN, 'Das Medikament ist für Kinder nicht geeignet.'),
    (GERMAN, 'Die Kosten betragen 12 500 Euro pro Jahr'),
    (SPANISH, 'La reunión se celebró el 15 de abril del 2026 en Madrid'),
    (ENGLISH, "The committee didn't approve the budget of 2500 dollars"),
    (ENGLISH, 'The treaty was signed on July 4, 2019 by twelve countries'),
    (PHYSICS, 'Prędkość światła w próżni wynosi około \\(3 \\cdot 10^{8}\\) m/s'),
    (PHYSICS, 'U = 5 V'),
    (PHYSICS, 'Temperatura krzepnięcia roztworu spadła do \u22125 stopni Celsjusza'),
    (BROKEN, 'Głównym celem terapii jest zmniejszenie stanu zapalnego u 1000 pacjentów w ciągu 3 tygodni'),
    (BROKEN, 'zmniejszenie stanu zapalnego u 1 000 pacjentów w ciągu trzech tygodni'),
    (TABLE, 'Zysk netto w roku 2025 wyniósł 150 mln zł wg sprawozdania'),
    (CELLS, 'podziałem komórki, w którym powstają dwie komórki potomne o takiej samej liczbie chromosomów'),
    (CELLS, 'Komórka nie obecna w preparacie jest pomijana'),
]
CHANGED_IN_THE_MIDDLE = [
    (PROFIT, 'Zysk netto spółki w roku 2025 wyniósł 150 mln zł'),
    (PROFIT, 'zysk netto spółek w roku obrotowym 2025 wyniósł 150 milionów złotych'),
    (DRUG, 'Leku nie wolno podawać dziecku poniżej 3 roku życia bez zgody lekarza'),
    (CONTRACT, 'Umowa została zawarta w dniu 05.03.2026 roku w Katowicach'),
    (CONTRACT, 'Kara umowna wynosi 1500 zł za każdy dzień zwłoki'),
    (SPANISH, 'El tratamiento no es necesario para pacientes menores de 12 años'),
    (SCANNED, 'Rezystancja przewodu miedzianego o długości 150 metrów wynosi około 12 omów'),
]
BAD = [
    (PROFIT, 'Zysk netto spółki w roku obrotowym 2025 wyniósł 250 mln zł'),
    (PROFIT, 'Zysk netto spółki w roku obrotowym 2024 wyniósł 150 mln zł'),
    (PROFIT, 'Zysk netto spółki w roku obrotowym 2025 wyniósł 150 mld zł'),
    (PROFIT, 'Cel sprzedażowy na rok 2025 nie został osiągnięty przed czasem'),
    (PROFIT, 'Zysk netto spółki ... wyniósł 250 mln zł'),
    (PROFIT, 'Zysk netto spółki w roku obrotowym 2025 wyniósł 1 250 mln zł'),
    (PROFIT, '50 mln zł, a przychody ze sprzedaży wzrosły'),
    (DRUG, 'Dawka dobowa paracetamolu u osoby dorosłej powinna przekraczać 4 g'),
    (DRUG, 'wolno podawać dzieciom poniżej 3 roku życia bez zgody lekarza'),
    (DRUG, 'Pojedyncza tabletka zawiera 500 g substancji czynnej'),
    (DRUG, 'Leku nie wolno podawać dzieciom poniżej 13 roku życia bez zgody lekarza'),
    (CONTRACT, 'Umowa została zawarta w dniu 5 kwietnia 2026 roku w Katowicach'),
    (CONTRACT, 'Umowa została zawarta w dniu 05.04.2026 roku w Katowicach'),
    (CONTRACT, 'Termin płatności faktury upływa 05.03.2026'),
    (CONTRACT, 'Kara umowna wynosi 15.000,00 zł za każdy dzień zwłoki'),
    (GERMAN, 'Der Vertrag beginnt am 1. Mai 2026 und endet am 31. Dezember 2027'),
    (GERMAN, 'Das Medikament ist für Kinder geeignet.'),
    (SPANISH, 'La reunión se celebró el 15 de agosto de 2026 en Madrid'),
    (SPANISH, 'El tratamiento es necesario para los pacientes menores de 12 años'),
    (ENGLISH, 'The committee did approve the budget of 2,500 dollars'),
    (ENGLISH, 'The treaty was signed on June 4, 2019 by twelve countries'),
    (PHYSICS, 'Temperatura krzepnięcia roztworu spadła do 5 stopni Celsjusza'),
    (PHYSICS, 'U = 50 V'),
    (BROKEN, 'zmniejszenie stanu zapalnego u 1000 pacjentów w ciągu dwóch tygodni'),
    (TABLE, 'Zysk netto w roku 2024 wyniósł 150 mln zł według sprawozdania'),
    (TABLE, 'Zysk netto w roku 2025 wyniósł 140 mln zł według sprawozdania'),
    (CELLS, 'powstają cztery komórki potomne o takiej samej liczbie chromosomów'),
    (CELLS, 'Komórka obecna w preparacie jest pomijana'),
]


class QuoteTest(unittest.TestCase):
    def found(self, text, quote):
        return bool(locate(' '.join(quote.split()), [{'text': 'Rozdział pierwszy opisuje zupełnie inne zagadnienia.'}, {'text': text}], 2))

    def test_true_quotes_are_kept(self):
        for text, quote in GOOD:
            with self.subTest(quote=quote):
                self.assertTrue(self.found(text, quote))

    def test_other_words_and_notations_do_not_change_the_facts(self):
        for text, quote in GOOD + CHANGED_IN_THE_MIDDLE:
            if '...' in quote or '\\(' in quote:
                continue
            with self.subTest(quote=quote):
                self.assertTrue(nearly_stated(quote, text, 0.2))

    def test_quotes_with_a_changed_fact_are_refused(self):
        for text, quote in BAD:
            with self.subTest(quote=quote):
                self.assertFalse(self.found(text, quote))


if __name__ == '__main__':
    unittest.main()
