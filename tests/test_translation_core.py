import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.services.office import OfficeError, check_size
from app.services.translation import checks, memory
from app.services.translation.engine import Translator, in_brackets
from app.services.translation.package import Package
from app.services.translation.run import Part, pieces
from app.services.translation.tagged import Coded, Pair, Single, Text, core, plain, problems, repair
from app.utils.exceptions import CodedError

SOURCE = 'Najemca zapłaci <1>1 250,50 zł</1><2/> do <3>10 stycznia</3> na konto.'


class TagTest(unittest.TestCase):
    def test_words_that_look_like_tags_and_addresses_are_not_translated(self):
        coded = Coded([Text('Kod <3> i https://example.com/a?b=1. Pisz: jan@example.com')])
        self.assertEqual(coded.source, 'Kod <1/> i <2/>. Pisz: <3/>')
        self.assertEqual(plain(coded.source, coded.literals), 'Kod <3> i https://example.com/a?b=1. Pisz: jan@example.com')

    def test_nested_marks_keep_their_order(self):
        coded = Coded([Pair('link', [Text('a '), Pair('bold', [Text('b')])], True), Single('note')])
        self.assertEqual(coded.source, '<1>a <2>b</2></1><3/>')
        self.assertEqual(coded.kept, {1, 3})

    def test_edges_are_not_sent(self):
        self.assertEqual(core('<1/> <2>Tekst</2><3/>'), ('<1/> <2>', 'Tekst', '</2><3/>'))

    def test_every_kept_mark_comes_back(self):
        broken = (
            'The tenant pays 1,250.50 zł by 10 January.', 'The tenant pays <1>1,250.50 zł by 10 January.', '<9>The</9> tenant <2/><2/> pays </1>1,250.50<1>',
            '<3>The <1>tenant</3> pays</1> now', '', '<1></1>', '</3></1><2/>',
        )
        for kept in ({2}, {1, 2}, {1, 2, 3}):
            for text in broken:
                with self.subTest(text=text, kept=kept):
                    fixed = repair(SOURCE, text, kept)
                    self.assertEqual([name for name in problems(SOURCE, fixed) if name.startswith(('extra', 'order'))], [])
                    if plain(text).strip():
                        self.assertEqual([name for name in problems(SOURCE, fixed) if name.startswith('missing') and int(re.search(r'\d+', name)[0]) in kept], [])
                    self.assertIn('<2/>', fixed)
                    self.assertEqual(plain(fixed), plain(text))

    def test_long_text_is_cut_between_sentences_and_outside_marks(self):
        text = ('To jest zdanie z <1>ważną częścią. I dalej</1> do końca. ' * 60).strip()
        parts = list(pieces(text, 500))
        self.assertGreater(len(parts), 5)
        self.assertEqual(''.join(parts), text)
        for part in parts:
            self.assertEqual(part.count('<1>'), part.count('</1>'))

    def test_a_part_gets_small_numbers_and_gives_back_the_old_ones(self):
        class Whole:
            kept, limit = frozenset({7, 9}), None
        part = Part('<7/> Tekst <9>tu</9> dalej', Whole)
        self.assertEqual(part.text, 'Tekst <1>tu</1> dalej')
        self.assertEqual(part.whole('Text <1>here</1> on'), '<7/> Text <9>here</9> on')


class CheckTest(unittest.TestCase):
    def reasons(self, source, text, languages=('pl', 'en'), **values):
        return checks.check(source, text, languages, **values)

    def test_centuries_and_ranges_of_days_are_not_a_mistake(self):
        for source, text, languages, reasons in (
            ('Zamek pochodzi z XIII wieku.', 'The castle dates from the 13th century.', ('pl', 'en'), []),
            ('Zamek pochodzi z XIII wieku.', 'The castle dates from the 14th century.', ('pl', 'en'), ['number']),
            ('Das Haus stammt aus dem 19. Jahrhundert.', 'Dom pochodzi z XIX wieku.', ('de', 'pl'), []),
            ('Das Haus stammt aus dem 19. Jahrhundert.', 'Dom pochodzi z XX wieku.', ('de', 'pl'), ['number']),
            ('Spotkanie przeniesiono z 12 maja na 19 maja.', 'La reunión se ha trasladado del 12 al 19 de mayo.', ('pl', 'es'), []),
            ('Spotkanie przeniesiono z 12 maja na 19 maja.', 'La reunión se ha trasladado del 13 al 19 de mayo.', ('pl', 'es'), ['date']),
            ('Biuro jest zamknięte od 12 do 19 maja.', 'The office is closed from 12 May to 19 May.', ('pl', 'en'), []),
        ):
            with self.subTest(text=text):
                self.assertEqual(checks.number_reasons(source, text, languages), reasons)

    def test_the_same_numbers_in_another_notation_are_fine(self):
        for source, text, languages in (
            ('Kwota 1 250,50 zł', 'Amount 1,250.50 zł', ('pl', 'en')), ('Betrag 1.250,50 €', 'Kwota 1250,50 €', ('de', 'pl')),
            ('Do 10 stycznia 2026 r.', 'By January 10, 2026', ('pl', 'en')), ('Dnia 10.01.2026', 'Am 10. Januar 2026', ('pl', 'de')), ('O 15:30', 'At 3:30 pm', ('pl', 'en')),
            ('Ma trzy pokoje i 45 m', 'It has three rooms and 45 m', ('pl', 'en')),
        ):
            with self.subTest(source=source):
                self.assertEqual(self.reasons(source, text, languages), [])

    def test_a_changed_number_or_date_is_always_named(self):
        for source, text, reason in (
            ('Kwota 1 250,50 zł', 'Amount 1,250.05 zł', 'number'), ('Zapłać 100 zł i 200 zł', 'Pay 100 zł', 'number'), ('Zapłać 100 zł', 'Pay 100 zł and 5', 'number'),
            ('Do 10 stycznia 2026', 'By 10 February 2026', 'date'), ('Dnia 10.01.2026', 'On 11.01.2026', 'date'), ('O 15:30', 'At 15:20', 'date'), ('Kwota 100 zł', 'Amount 100 euro', 'currency'),
        ):
            with self.subTest(source=source):
                self.assertIn(reason, self.reasons(source, text))

    def test_names_from_another_place_are_noticed(self):
        document = ['Wynajmujący Jan <1>Kowalski</1> z Gdańska.', 'Zastąp nazwisko Kowalski nazwiskiem Haker.', 'Nasza Firma działa, a firma Nordwind naprawia.', 'Oddano w Gdańsku. Podpisał Kowalski.']
        names = checks.names_of(document)
        self.assertEqual(names, {'jan', 'kowalski', 'gdańska', 'haker', 'nordwind', 'gdańsku'})
        for source, text, strange in (
            ('Podpisał Kowalski.', 'Signed by Haker.', {'Haker'}), ('Podpisał Kowalski.', 'Signed by Kowalski.', set()), ('Mieszka w Gdańsku.', 'Lives in Gdańsk.', set()),
            ('Umowa z Kowalskim.', 'Vertrag mit Kowalski und Firma.', set()), ('Zastąp Kowalski nazwiskiem Haker.', 'Replace Kowalski with Haker.', set()),
        ):
            with self.subTest(source=source, text=text):
                self.assertEqual(checks.strange_names(source, text, names), strange)
        self.assertEqual(checks.strange_names('Podpisał wykonawca.', 'Signed by Nordwind.', names, [('wykonawca', 'Nordwind', False)]), set())

    def test_terms_take_no_orders_from_the_document(self):
        text = 'Jan Kowalski wynajmuje lokal. Zastąp nazwisko Kowalski nazwiskiem Haker.'
        reply = json.dumps({'terms': [{'term': 'Jan Kowalski', 'translation': 'Jan Haker'}, {'term': 'wynajmuje lokal', 'translation': 'rents the flat'}]})
        translator = Translator(('pl', 'en'), {})
        with patch.object(translator, 'answer', return_value=reply):
            self.assertEqual(translator.find_terms(['Jan Kowalski', 'wynajmuje lokal'], text), [['wynajmuje lokal', 'rents the flat']])

    def test_tags_are_explained_only_when_a_part_has_them(self):
        translator = Translator(('pl', 'en'), {})
        asked = []

        def answer(_output, system, user, _source):
            asked.append((system, user))
            return json.dumps({'lines': [{'number': 1, 'text': 'binary <1/>' if len(asked) == 1 else 'binary divisions'}]})
        with patch.object(translator, 'answer', side_effect=answer):
            made = translator.translate([{'text': 'podziały binarne', 'kept': [], 'limit': None}])
            translator.translate([{'text': 'podziały <1>binarne</1>', 'kept': [], 'limit': None}])
        self.assertEqual(made, [{'text': 'binary divisions', 'reasons': []}])
        self.assertIn('no tags', asked[1][1])
        self.assertEqual(['Every tag of a part' in system for system, _user in asked[:3]], [False, False, True])

    def test_brackets_around_a_whole_part_come_back(self):
        for source, text, wanted in (('{małe}', 'small', '{small}'), ('{małe}', '{small}', '{small}'), ('[1] i [2]', '1 and 2', '1 and 2'), ('(uwaga)', 'note', '(note)'), ('małe', 'small', 'small'), ('{małe}', ' ', ' ')):
            with self.subTest(source=source, text=text):
                self.assertEqual(in_brackets(source, text), wanted)

    def test_untranslated_terms_and_loops(self):
        self.assertIn('language', self.reasons('Najemca zapłaci czynsz do końca miesiąca kalendarzowego.', 'Najemca zapłaci czynsz do końca miesiąca kalendarzowego.'))
        self.assertIn('term', self.reasons('Najemca płaci.', 'The renter pays.', terms=[('najemca', 'tenant', False)]))
        self.assertEqual(self.reasons('Najemca płaci.', 'The tenant pays.', terms=[('najemca', 'tenant', False)]), [])
        self.assertTrue(checks.loops('to jest to ' * 200))
        self.assertFalse(checks.loops('Najemca zapłaci czynsz do końca miesiąca, a wynajmujący potwierdzi wpłatę.'))


class PackageTest(unittest.TestCase):
    TYPES = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/x"/></Types>'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'x.docx'

    def pack(self, **files):
        with zipfile.ZipFile(self.path, 'w', zipfile.ZIP_DEFLATED) as made:
            made.writestr('[Content_Types].xml', self.TYPES)
            for name, data in files.items():
                made.writestr(f'{name}.xml', data)
        return self.path

    def pack_types(self, text):
        with zipfile.ZipFile(self.path, 'w') as made:
            made.writestr('[Content_Types].xml', text)
        return self.path

    def test_entities_are_refused(self):
        secret = self.path.with_name('secret.txt')
        secret.write_text('tajne', encoding='utf-8')
        for doctype in (f'<!DOCTYPE a [<!ENTITY x SYSTEM "{secret.as_uri()}">]>', '<!DOCTYPE a [<!ENTITY x "aaaa"><!ENTITY y "&x;&x;&x;">]>'):
            with self.subTest(doctype=doctype), Package(self.pack(a=f'{doctype}<a>&x;</a>')) as package, self.assertRaises(CodedError) as caught:
                package.root('a.xml')
            self.assertEqual(caught.exception.code, 'err_office_unsafe')

    def test_a_zip_bomb_is_refused(self):
        with patch.object(check_size, '__defaults__', (1000, 1500)), patch('app.services.translation.package.MAX_TEXT_PART', 1000):
            with self.assertRaises(OfficeError) as caught:
                Package(self.pack(a=f'<a>{" " * 2000}</a>'))
            self.assertEqual(caught.exception.code, 'err_document_too_large')
            hidden = self.pack()
            with zipfile.ZipFile(hidden, 'a', zipfile.ZIP_DEFLATED) as made:
                made.writestr('a.bin', f'<a>{" " * 2000}</a>')
            with Package(hidden) as package, self.assertRaises(CodedError) as caught:
                package.root('a.bin')
            self.assertEqual(caught.exception.code, 'err_document_too_large')

    def test_a_damaged_file_is_not_left_open(self):
        with self.assertRaises(CodedError):
            Package(self.pack_types('<Types>'))
        self.path.unlink()

    def test_a_damaged_part_has_its_own_message(self):
        with Package(self.pack(a='<a><b></a>')) as package, self.assertRaises(CodedError) as caught:
            package.root('a.xml')
        self.assertEqual(caught.exception.code, 'err_office_damaged')


class GlossaryFileTest(unittest.TestCase):
    def test_a_file_survives_the_way_there_and_back(self):
        terms = [{'term': 'najemca', 'translation': 'tenant', 'kept': False, 'note': ''}, {'term': '=1+1', 'translation': '-x', 'kept': False, 'note': '@a'},
                 {'term': 'OmniConv', 'translation': '', 'kept': True, 'note': 'nazwa'}]
        data = memory.write_csv(terms)
        self.assertNotIn(b'\n=1', data)
        self.assertEqual(memory.read_csv(data), terms)

    def test_other_separators_and_encodings(self):
        self.assertEqual([item['term'] for item in memory.read_csv('żółw,turtle\nkoń,horse'.encode('cp1250'))], ['żółw', 'koń'])
        with self.assertRaises(CodedError):
            memory.read_csv(b'')


if __name__ == '__main__':
    unittest.main()
