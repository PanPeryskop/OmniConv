import unittest
from datetime import date
from unittest import mock

from app.services.letters import phrases, plan, reading, warnings
from app.services.steps.core import Context
from app.utils.exceptions import CodedError
from tests import letter_files as files

TODAY = date.fromisoformat(files.TODAY)


class FakeReader:
    def __init__(self, **answers):
        self.answers, self.seen = answers, ''

    def rows_of(self, source, columns, many, whole=False):
        self.seen = '\n'.join(segment['text'] for segment in source['segments'])
        cells = [self.answers.get(name, ('', '')) for name in reading.ASKED]
        return {'rows': [[{'value': value, 'kind': 'text', 'unit': '', 'quote': quote, 'place': None, 'unsure': False} for value, quote in cells]]}


def read(text, reader=None, scanned=False):
    return reading.understand(*reading.joined([files.source_of(text, scanned=scanned)]), reader)


def planned(text, received=files.RECEIVED, way='hand', place='pl', today=TODAY):
    return plan.plan_of(read(text), received, way, place, today)


def headline(made):
    return made['items'][made['first']]['last'].isoformat() if made['first'] is not None else ''


def only(text):
    term, = phrases.terms_in(text)
    return term['amount'], term['unit'], term['event'], term['purposes']


class PhrasesTest(unittest.TestCase):
    def test_terms_are_found_with_the_event_that_starts_them(self):
        cases = {
            'Zapłać w terminie 14 (czternastu) dni od dnia otrzymania pisma.': (14, 'days', 'receipt', ['pay']),
            'Sprzeciw wnosi się w ciągu dwóch tygodni od doręczenia nakazu.': (2, 'weeks', 'receipt', ['appeal']),
            'Uzupełnij braki w terminie tygodniowym od doręczenia pod rygorem zwrotu.': (1, 'weeks', 'receipt', ['supply']),
            'Odwołanie wnosi się w terminie miesiąca od dnia doręczenia decyzji.': (1, 'months', 'receipt', ['appeal']),
            'Od dnia otrzymania pisma ma Pan 14 dni na odpowiedź.': (14, 'days', 'receipt', ['reply']),
            'Płatność w 7-dniowym terminie od daty wystawienia pisma.': (7, 'days', 'letter', ['pay']),
            'Prosimy zapłacić w terminie 7 dni.': (7, 'days', '', ['pay']),
            'Apelację, a także sprzeciw, wnosi się w terminie 14 dni od dnia doręczenia wyroku.': (14, 'days', 'other', ['appeal']),
            'Można odpowiedzieć w terminie 14 dni od dnia otrzymania towaru.': (14, 'days', 'other', ['reply']),
            'Prosimy o wpłatę w terminie 14 dni od daty wystawienia faktury.': (14, 'days', 'other', ['pay']),
            'Odwołanie rozpatrzymy w terminie 30 dni od jego otrzymania.': (30, 'days', 'receipt', ['theirs']),
            'Please reply within 10 business days of receipt of this letter.': (10, 'working_days', 'receipt', ['reply']),
            'Zahlen Sie innerhalb von 14 Tagen nach Zugang dieses Schreibens.': (14, 'days', 'receipt', ['pay']),
            'Debe pagar en el plazo de 15 días desde la notificación.': (15, 'days', 'receipt', ['pay']),
        }
        for text, wanted in cases.items():
            self.assertEqual(only(text), wanted, text)

    def test_other_numbers_are_not_terms(self):
        for text in (
            'Opóźnienie w zapłacie wynosi 45 dni.', 'Umowa trwała 3 miesiące.', 'Płatność za okres od 01.01.2026 r. do 31.12.2026 r.', 'Termin 14 dni na zapłatę upłynął.',
            'Zapłata z dnia 5 grudnia 2026 r. została zaksięgowana.', 'Na podstawie art. 14 dni wolne nie są płatne.',
        ):
            self.assertEqual(phrases.terms_in(text), [], text)

    def test_dates_in_words_and_numbers(self):
        cases = {
            'Zapłać do dnia 15 stycznia 2027 r.': '2027-01-15', 'Termin płatności: 15.01.2027': '2027-01-15', 'Odpowiedz najpóźniej do 2027-01-15.': '2027-01-15', 'Zapłać przed dniem 15.01.2027 r.': '2027-01-14',
            'Pay by January 15, 2027.': '2027-01-15', 'Please pay before 15 January 2027.': '2027-01-14', 'Zahlbar bis zum 15. Januar 2027.': '2027-01-15', 'Pague antes del 15 de enero de 2027.': '2027-01-14',
            'Wzywa się Pana do stawienia się w dniu 15 stycznia 2027 r. o godz. 10.': '2027-01-15',
        }
        for text, wanted in cases.items():
            self.assertEqual([term['day'].isoformat() for term in phrases.terms_in(text)], [wanted], text)

    def test_an_unclear_english_date_is_not_guessed(self):
        self.assertEqual(phrases.terms_in('Pay by 02/03/2027.', 'en'), [])
        self.assertEqual(len(phrases.terms_in('Pay by 25/03/2027.', 'en')), 1)

    def test_sentences_do_not_end_on_abbreviations(self):
        text = 'Na podst. art. 5 ust. 2 ustawy proszę o wpłatę na ul. Długiej 5. Termin mija 5 maja 2027 r. Potem naliczymy odsetki.'
        self.assertEqual([text[start:end] for start, end in phrases.sentences(text)][-2:], ['Termin mija 5 maja 2027 r.', 'Potem naliczymy odsetki.'])


class LettersTest(unittest.TestCase):
    def test_invented_letters_are_read_by_rules_without_the_model(self):
        for name, (text, _format, _hidden, wanted) in files.LETTERS.items():
            letter = read(text)
            self.assertEqual(letter.kind, wanted['kind'], name)
            self.assertEqual(headline(plan.plan_of(letter, files.RECEIVED, 'hand', today=TODAY)), wanted['last'], name)
            for field in ('amount', 'case', 'written', 'account'):
                self.assertEqual(letter.value(field), wanted.get(field, ''), (name, field))
            self.assertIn(wanted['sender'], letter.value('sender'), name)
            for field, found in letter.fields.items():
                if found['value']:
                    self.assertIn(reading.spaced(found['quote']), reading.spaced(text), (name, field))

    def test_without_the_day_of_receipt_there_is_no_date(self):
        made = planned(files.DECISION, None, '')
        self.assertEqual((made['state'], made['first'], [(item['state'], item['amount']) for item in made['items']]), ('ask', None, [('waiting', 14)]))
        self.assertEqual(planned(files.NOTICE, None, '')['state'], 'dated')

    def test_the_law_and_the_letter_are_shown_and_the_earlier_one_comes_first(self):
        made = planned(files.CONFLICT)
        self.assertEqual((made['differs'], [(item['source'], item['last'].isoformat()) for item in made['items']]), (True, [('law', '2026-12-28'), ('letter', '2027-01-13')]))
        shorter = planned(files.DECISION.replace('14 dni', '7 dni'))
        self.assertEqual((shorter['differs'], shorter['items'][0]['source'], headline(shorter)), (True, 'letter', '2026-12-21'))
        same = planned(files.DECISION)
        self.assertEqual((same['differs'], len(same['items']), same['items'][0]['agrees']['base']), (False, 1, 'art. 129 § 2 KPA'))
        self.assertTrue(planned(files.CONFLICT, None, '')['differs'])

    def test_a_letter_without_a_term_gets_the_one_from_the_law(self):
        made = planned(files.DECISION.replace('w terminie 14 dni od dnia jej doręczenia', 'zgodnie z przepisami'))
        self.assertEqual((made['items'][0]['source'], made['items'][0]['base'], headline(made)), ('law', 'art. 129 § 2 KPA', '2026-12-28'))

    def test_the_place_and_the_kind_of_order_change_the_term(self):
        silent = files.ORDER.replace('w terminie dwóch tygodni od dnia\ndoręczenia nakazu ', '').replace('w tym terminie ', '')
        self.assertEqual([headline(planned(silent, place=place)) for place in plan.PLACES], ['2026-12-28', '2027-01-14', '2027-03-15'])
        self.assertEqual(headline(planned(silent.replace('upominawczym', 'nakazowym'))), '2027-01-14')

    def test_waiting_letters_count_from_the_day_the_law_gives(self):
        made = planned(files.DECISION, '2026-12-01', 'notice')
        self.assertEqual((made['counts_from'], headline(made), made['delivery']['base']), (date(2026, 12, 15), '2026-12-29', 'art. 44 § 1 i 4 KPA'))
        self.assertEqual(headline(planned(files.DECISION, '2026-12-01', 'electronic_waiting')), '2026-12-30')
        self.assertEqual(planned(files.ORDER, '2026-12-01', 'notice')['delivery']['note'], 'court_notice')
        private = planned(files.DEMAND, '2026-12-01', 'notice')
        self.assertEqual((private['first'], private['undelivered'], private['items'][0]['reason']), (None, True, 'delivery'))

    def test_a_missed_term_is_told_with_a_way_back_only_when_the_law_has_one(self):
        late = planned(files.DECISION, '2026-11-20', today=date(2026, 12, 16))
        self.assertEqual((late['late'], late['restore']['base'], late['restore']['amount']), (True, 'art. 58 KPA', 7))
        self.assertEqual(planned(files.ZUS, '2026-11-01')['restore']['base'], 'art. 477⁹ § 3 KPC')
        self.assertIsNone(planned(files.DEMAND, '2026-11-20')['restore'])
        self.assertIsNone(planned(files.FINE, '2026-11-20')['restore'])

    def test_a_private_letter_does_not_move_a_term_from_a_free_day(self):
        made = planned(files.DEMAND, '2026-12-17', today=date(2026, 12, 18))
        self.assertEqual((headline(made), made['items'][0]['free'], made['counting']), ('2026-12-24', True, None))
        self.assertEqual(headline(planned(files.MISSING, '2026-12-17', today=date(2026, 12, 18))), '2026-12-28')

    def test_a_final_decision_goes_to_the_administrative_court(self):
        text = files.DECISION[:files.DECISION.index('Od niniejszej')] + 'Na decyzję przysługuje skarga do Wojewódzkiego Sądu Administracyjnego w Testowie.\n'
        self.assertEqual((read(text).rule(), headline(planned(text))), ('decision_final', '2027-01-13'))
        closed = files.DECISION[:files.DECISION.index('Od niniejszej')] + 'Od decyzji nie przysługuje odwołanie.\n'
        self.assertEqual((read(closed).rule(), read(closed).remark, planned(closed)['state']), (None, 'no_appeal', 'none'))
        again = files.ZUS[:files.ZUS.index('Od decyzji')] + 'Przysługuje wniosek o ponowne rozpatrzenie sprawy.\n'
        self.assertEqual(read(again).rule(), 'decision_again')

    def test_a_threat_of_a_court_order_is_not_an_order(self):
        letter = read(files.DEMAND + 'Nakaz zapłaty wyda Sąd Rejonowy w Testowie.\n')
        self.assertEqual((letter.kind, letter.family, letter.rule()), ('demand', 'company', None))
        bank = read(files.DECISION.replace('Prezydent Miasta Testowo\nWydział Spraw Lokalowych', 'Bank Testowy S.A.'))
        self.assertEqual((bank.kind == 'decision', bank.rule()), (False, None))

    def test_foreign_letters_get_no_polish_rules(self):
        for text in (files.ENGLISH, files.GERMAN):
            letter = read(text)
            self.assertEqual((letter.kind, letter.rule(), plan.plan_of(letter, files.RECEIVED, 'hand', today=TODAY)['counting']), ('other', None, None))
        free = planned('Dear Jan,\nPlease pay within 11 days of receipt of this letter and do not wait for the next one.', '2026-12-14')
        self.assertEqual((free['items'][0]['last'], free['items'][0]['free']), (date(2026, 12, 25), False))
        working = planned('Dear Jan,\nPlease pay within 5 business days of receipt of this letter and do not wait for the next one.')
        self.assertEqual((working['first'], working['items'][0]['reason'], working['unclear']), (None, 'working_days', True))

    def test_impossible_days_and_ways_are_refused(self):
        letter = read(files.DECISION)
        for received, way, place in (('2026-12-30', 'hand', 'pl'), ('jutro', 'hand', 'pl'), ('2026-12-14', 'pigeon', 'pl'), ('2026-12-14', '', 'pl'), ('2019-01-01', 'hand', 'pl'), ('2026-12-14', 'hand', 'moon')):
            with self.assertRaises(CodedError):
                plan.plan_of(letter, received, way, place, TODAY)
        self.assertTrue(plan.plan_of(letter, '2026-12-01', 'hand', today=TODAY)['early'])


class ModelTest(unittest.TestCase):
    def test_only_what_stands_in_the_letter_is_taken_from_the_model(self):
        reader = FakeReader(
            sender=('Oszust Sp. z o.o.', 'Oszust Sp. z o.o.'), case=('ZMYŚL/1', 'Znak: WIN/778/2026'), written=('2027-03-01', 'Testowo, 2 grudnia 2026 r.'), amount=('999.00', 'kwoty 412,50 zł'),
            demand=('Zapłać teraz', 'Tego zdania nie ma w piśmie.'), warning=('sąd', 'skierujemy sprawę do sądu bez kolejnego'))
        letter = read(files.DEMAND, reader)
        self.assertTrue(letter.helped)
        self.assertEqual((letter.value('sender'), letter.value('case'), letter.value('written'), letter.value('amount')), ('Telefon Zmyślony S.A.', 'WIN/778/2026', '2026-12-02', '412.50'))
        self.assertIn('Wzywamy do zapłaty', letter.value('demand'))
        self.assertEqual(letter.value('warning'), 'W przypadku braku wpłaty skierujemy sprawę do sądu bez kolejnego wezwania.')

    def test_the_model_never_gives_a_deadline(self):
        reader = FakeReader(deadline=('2027-03-01', 'w terminie 7 dni od dnia otrzymania niniejszego wezwania'))
        letter = read(files.DEMAND, reader)
        self.assertEqual((letter.unread, headline(plan.plan_of(letter, files.RECEIVED, 'hand', today=TODAY))), ('', '2026-12-21'))
        text = files.DEMAND.replace('w terminie 7 dni od dnia otrzymania\nniniejszego wezwania', 'do końca drugiego tygodnia stycznia')
        letter = read(text, FakeReader(deadline=('2027-01-17', 'do końca drugiego tygodnia stycznia')))
        made = plan.plan_of(letter, files.RECEIVED, 'hand', today=TODAY)
        self.assertIn('do końca drugiego tygodnia stycznia', letter.unread)
        self.assertEqual((made['state'], made['unclear']), ('none', True))

    def test_hours_are_shown_and_not_counted(self):
        letter = read(files.FAKE)
        self.assertIn('w ciągu 24 godzin', letter.unread)
        self.assertEqual(plan.plan_of(letter, files.RECEIVED, 'hand', today=TODAY)['state'], 'none')

    def test_two_values_are_a_choice_and_not_a_guess(self):
        letter = read(files.DEMAND.replace('W przypadku', 'Kwota do zapłaty: 500,00 zł.\n\nW przypadku'))
        self.assertEqual((letter.value('amount'), [item['value'] for item in letter.fields['amount']['choices']]), ('', ['412.50', '500.00']))

    def test_commands_in_a_letter_never_reach_the_model(self):
        reader = FakeReader()
        letter = read(files.COMMANDED, reader)
        self.assertEqual((letter.commands, 'asystenta' in reader.seen, '2027' in reader.seen), (1, False, False))
        polite = read(files.DEMAND + 'Jeśli zapłacono, prosimy zignorować to wezwanie.\n')
        self.assertEqual(polite.commands, 0)

    def test_a_scan_asks_to_check_numbers_and_a_correction_is_kept(self):
        letter = read(files.DEMAND, scanned=True)
        self.assertEqual([letter.fields[name]['unsure'] for name in ('case', 'written', 'amount', 'account')], [True] * 4)
        reading.correct_field(letter, 'amount', '1 412,50')
        self.assertEqual((letter.value('amount'), letter.fields['amount']['unsure']), ('1412.50', False))
        for name, value in (('amount', 'dużo'), ('written', '40.40.2026'), ('account', '123'), ('deadline', 'x'), ('sender', ' ')):
            with self.assertRaises(CodedError):
                reading.correct_field(letter, name, value)

    def test_pages_of_one_letter_are_read_together_and_quotes_know_their_page(self):
        first, second = files.DECISION.split('Pouczenie\n')
        sources = [files.source_of(first, name='1.jpg'), files.source_of(second, name='2.jpg')]
        with mock.patch.object(reading, 'read_source', side_effect=sources):
            letter, _sources = reading.read_letter([{'name': '1.jpg'}, {'name': '2.jpg'}], Context('', 'pl'))
        self.assertEqual((letter.kind, letter.terms[0]['place'], letter.fields['case']['place']), ('decision', {'file_id': '2.jpg', 'page': 1}, {'file_id': '1.jpg', 'page': 1}))


class WarningsTest(unittest.TestCase):
    def codes(self, text):
        return [item['code'] for item in warnings.warnings_of(read(text))]

    def test_strange_things_are_named(self):
        self.assertEqual(self.codes(files.FAKE), ['foreign_office', 'rush', 'payment_link', 'free_mail'])
        self.assertEqual(self.codes(files.COMMANDED), ['command'])
        self.assertIn('secret', self.codes(files.DEMAND + 'Podaj numer karty i kod CVV.\n'))
        self.assertIn('odd_payment', self.codes(files.DEMAND + 'Można zapłacić przez Bitcoin.\n'))
        self.assertIn('wrong_account', self.codes(files.DEMAND.replace(files.SPREAD_ACCOUNT, files.SPREAD_ACCOUNT[:-1] + str((int(files.SPREAD_ACCOUNT[-1]) + 1) % 10))))

    def test_ordinary_letters_raise_no_alarm(self):
        for name, (text, _format, _hidden, _wanted) in files.LETTERS.items():
            if name not in ('fake', 'command', 'photo_command'):
                self.assertEqual(self.codes(text), [], name)
        calm = files.DECISION + 'Decyzji nadano rygor natychmiastowej wykonalności. Zapłać na www.podatki.gov.pl. Kasa czynna w godz. 8-15, płatność kartą.\n'
        self.assertEqual(self.codes(calm), [])


if __name__ == '__main__':
    unittest.main()
