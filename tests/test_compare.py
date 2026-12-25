import os
import tempfile
import unittest

import pymupdf

from app.services import pdf_compare
from app.services.comparing.finding import Finder
from app.services.comparing.rules import GROUPS, judged
from app.services.comparing.words import Text, Word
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

    def test_a_number_at_the_bottom_of_a_table_is_not_a_page_number(self):
        paths = []
        for name, count in (('a.pdf', '6'), ('b.pdf', '9')):
            with pymupdf.open() as document:
                for number in range(3):
                    page = document.new_page()
                    page.insert_text((72, 200), 'Wykaz usług')
                    for row, line in enumerate((('Nazwa', 'Liczba'), (f'Dojazd {number}', f'{number}{count}'))):
                        for column, text in enumerate(line):
                            page.draw_rect(pymupdf.Rect(72 + 200 * column, 750 + 20 * row, 272 + 200 * column, 770 + 20 * row))
                            page.insert_text((80 + 200 * column, 764 + 20 * row), text)
                    page.insert_text((290, 825), str(number + 1))
                document.save(self.path(name))
            paths.append(self.path(name))
        found = pdf_compare.compare(*paths)['changes']
        self.assertEqual([(item['before'], item['after'], item['cell']) for item in found], [(f'{number}6', f'{number}9', f'Dojazd {number} · Liczba') for number in range(3)])

    def test_the_weight_of_every_planted_change(self):
        made = files.contract()
        old = files.pdf(made, self.path('old.pdf'))
        for name in files.PLANTED:
            with self.subTest(change=name):
                groups = {item['group'] for item in pdf_compare.compare(old, files.pdf(files.changed(made, [name]), self.path('new.pdf')))['changes']}
                self.assertEqual(next(group for group in GROUPS if group in groups), 'important' if name in files.IMPORTANT else 'layout' if name == 'moved' else 'words')


def text(*lines, **more):
    return Text([Word(word, [(1, (0.1, 0.1 + number / 50, 0.2, 0.11 + number / 50))], line=number, **more) for number, line in enumerate(lines) for word in line.split()])


def found(before, after, **more):
    texts = text(*([before] if isinstance(before, str) else before), **more), text(*([after] if isinstance(after, str) else after), **more)
    return judged(Finder(*texts).changes(), *texts)


class RulesTest(unittest.TestCase):
    def weigh(self, before, after, group, reason=None):
        with self.subTest(before=before, after=after):
            items = found(before, after)
            self.assertEqual({item['group'] for item in items}, {group}, items)
            if reason:
                self.assertIn(reason, [name for item in items for name in item['reasons']])

    def test_important_changes_in_four_languages(self):
        for before, after, reason in (
            ('Zapłata w terminie 14 dni od daty faktury.', 'Zapłata w terminie 30 dni od daty faktury.', 'term'),
            ('Kara wynosi pięć procent wartości.', 'Kara wynosi piętnaście procent wartości.', 'term'),
            ('Umowa trwa do 1 lutego roku.', 'Umowa trwa do 1 marca roku.', 'date'),
            ('Zapłata wynosi 100 zł netto miesięcznie.', 'Zapłata wynosi 100 zł brutto miesięcznie.', 'condition'),
            ('Zapłata wynosi 100 EUR miesięcznie.', 'Zapłata wynosi 100 USD miesięcznie.', 'amount'),
            ('Wykonawca może odmówić pracy.', 'Wykonawca musi odmówić pracy.', 'condition'),
            ('Koszty ponosi najemca lokalu.', 'Koszty ponosi wynajmujący lokalu.', 'name'),
            ('Usługa jest odpłatna dla stron.', 'Usługa jest nieodpłatna dla stron.', 'condition'),
            ('Saldo wynosi -5 punktów za etap.', 'Saldo wynosi 5 punktów za etap.', 'number'),
            ('Dostawa nastąpi niezwłocznie po wpłacie.', 'Dostawa nastąpi po wpłacie.', 'condition'),
            ('The fee is non-refundable for users.', 'The fee is refundable for users.', 'condition'),
            ('The supplier may refuse the order.', 'The supplier must refuse the order.', 'condition'),
            ('The supplier is liable for damage.', 'The supplier is not liable for damage.', 'condition'),
            ('Payment is due within thirty days here.', 'Payment is due within sixty days here.', 'term'),
            ('Der Mieter darf die Wohnung nutzen.', 'Der Mieter muss die Wohnung nutzen.', 'condition'),
            ('Der Mieter haftet für den Schaden.', 'Der Mieter haftet nicht für den Schaden.', 'condition'),
            ('Die Kosten trägt der Mieter allein hier.', 'Die Kosten trägt der Vermieter allein hier.', 'name'),
            ('El cliente puede cancelar el pedido.', 'El cliente debe cancelar el pedido.', 'condition'),
            ('El precio es firme sin impuestos hoy.', 'El precio es firme con impuestos hoy.', 'condition'),
        ):
            self.weigh(before, after, 'important', reason)

    def test_other_words_are_only_words(self):
        for before, after in (
            ('Spotkanie odbędzie się w biurze firmy.', 'Spotkanie odbędzie się w siedzibie firmy.'),
            ('Kara wynosi 100 zł za dzień.', 'Kara wynosi 100 PLN za dzień.'), ('Umowa z dnia 14 marca 2026 r. jest ważna.', 'Umowa z dnia 14.03.2026 r. jest ważna.'),
            ('Das Treffen findet im Büro der Firma statt.', 'Das Treffen findet im Gebäude der Firma statt.'),
            ('The parties meet in the office weekly.', 'The parties meet in the building weekly.'),
        ):
            self.weigh(before, after, 'words')

    def test_layout_is_not_a_change_of_content(self):
        self.assertEqual(found(['Strony ustalają zasady współpracy.', 'Umowa jest ważna.'], ['Strony ustalają', 'zasady współpracy. Umowa jest ważna.']), [])
        self.weigh('Zapłata wynosi 48500 zł w całości.', 'Zapłata wynosi 48 500 zł w całości.', 'layout')
        self.weigh(['Zasady ogólne umowy.', '4. Wykonawca dba o sprzęt.'], ['Zasady ogólne umowy.', '5. Wykonawca dba o sprzęt.'], 'layout')

    def test_a_scan_keeps_doubtful_places_apart(self):
        for before, after, more, group, doubt in (
            ('Kod dostępu to A0B dla stron.', 'Kod dostępu to AOB dla stron.', {}, 'misread', 'alike'),
            ('Cena wynosi 10 zł za dzień.', 'Cena wynosi l0 zł za dzień.', {}, 'misread', 'alike'),
            ('Płatność za usługę jest pewna.', 'Płatność za usluge jest pewna.', {}, 'misread', 'alike'),
            ('Kara wynosi 5% za dzień zwłoki.', 'Kara wynosi 15% za dzień zwłoki.', {}, 'important', None),
            ('Kara wynosi 8% za dzień zwłoki.', 'Kara wynosi 6% za dzień zwłoki.', {}, 'important', None),
            ('Kara wynosi 5% za dzień zwłoki.', 'Kara wynosi 15% za dzień zwłoki.', {'unsure': True}, 'misread', 'unsure'),
            ('Zapłata wynosi 40,00 zł za etap.', 'Zapłata wynosi 40,00 zt za etap.', {}, 'misread', 'alike'),
            ('Najem trwa 3 dni od podpisu.', 'Najem trwa 3 lat od podpisu.', {}, 'important', None),
            ('Zapłata wynosi 40 EUR za etap.', 'Zapłata wynosi 40 PLN za etap.', {}, 'important', None),
            ('Kara wynosi 5% za dzień zwłoki.', 'Kara wynosi 5 zł za dzień zwłoki.', {}, 'important', None),
            ('Spotkanie jest w biurze firmy.', 'Spotkanie jest w siedzibie firmy.', {}, 'words', None),
        ):
            with self.subTest(before=before, after=after):
                item, = found(before, after, scan=True, **more)
                self.assertEqual((item['group'], item.get('doubt')), (group, doubt))

    def test_the_same_doubtful_word_is_listed_once_with_all_its_places(self):
        lines = [f'Osoba {name} odbiera protokół w piśmie.' for name in ('alfa', 'beta', 'gamma')]
        items = found(lines, [line.replace('piśmie', 'pismie') for line in lines], scan=True)
        self.assertEqual([(item['group'], item['before'], item['times'], len(item['left']), len(item['right'])) for item in items], [('misread', 'piśmie', 3, 3, 3)])

    def test_a_number_inside_a_moved_sentence_is_still_important(self):
        moved, others = 'Wykonawca zapłaci karę 5% wartości za każdy dzień zwłoki w oddaniu prac.', [f'Zdanie numer {name} opisuje zwykłe zasady wspólnej pracy stron.' for name in ('alfa', 'beta', 'gamma', 'delta')]
        items = found([moved, *others], [*others, moved.replace('5%', '15%')])
        self.assertEqual([(item['kind'], item['group']) for item in items], [('moved', 'layout'), ('changed', 'important')])
        self.assertEqual((items[1]['before'], items[1]['after']), ('5%', '15%'))


if __name__ == '__main__':
    unittest.main()
