import unittest
from datetime import date
from decimal import Decimal

import pymupdf

from app.services.invoices import checks, labels
from app.services.invoices.ksef import ksef_number, read_invoice
from app.services.invoices.render import invoice_html
from app.services.story_pdf import write_pdf
from app.utils.exceptions import CodedError
from tests import invoice_files as files
from tests.test_steps import StepsCase

TODAY = date(2026, 12, 25)
KSEF = '5265877635-20250826-0100001AF629-AF'


def read(data, name='faktura.xml'):
    return read_invoice(data, name)


def found(invoice, today=TODAY):
    return [problem['code'] for problem in checks.problems(invoice, today)]


class KsefReadingTest(unittest.TestCase):
    def test_both_forms_are_read_and_amounts_are_exact(self):
        for schema in ('FA (2)', 'FA (3)'):
            invoice = read(files.invoice_xml(schema=schema, sums={'P_13_1': '0.10', 'P_14_1': '0.20'}, total='0.30', lines=''))
            self.assertEqual((invoice.schema, invoice.known, invoice.kind, invoice.number), (schema, True, 'VAT', 'FV/1/2026'))
            self.assertEqual((invoice.issued, invoice.due, invoice.seller.nip, invoice.buyer.nip), (date(2026, 12, 1), [date(2026, 12, 31)], files.SELLER_NIP, files.BUYER_NIP))
            self.assertEqual(invoice.net_total() + invoice.vat_total(), Decimal('0.30'))
            self.assertIsInstance(invoice.total, Decimal)
            self.assertEqual(invoice.accounts[0].number, files.ACCOUNT)

    def test_a_correction_shows_what_was_before_and_what_is_after(self):
        invoice = read(files.correction_xml())
        self.assertEqual([(line.before, line.net) for line in invoice.lines], [(True, Decimal('100.00')), (False, Decimal('80.00'))])
        self.assertEqual((invoice.reason, invoice.corrected), ('zły rabat', [('FV/7/2026', date(2026, 11, 2), '')]))
        self.assertEqual((invoice.total, found(invoice)), (Decimal('-24.60'), []))

    def test_an_advance_invoice_has_the_order_and_nothing_left_to_pay(self):
        invoice = read(files.advance_xml())
        self.assertEqual((invoice.order[0].name, invoice.order[0].net, invoice.order_total), ('Szafa na wymiar', Decimal('1000.00'), Decimal('1230.00')))
        self.assertEqual((invoice.paid, invoice.left(), found(invoice)), (date(2026, 12, 1), 0, []))

    def test_a_foreign_currency_keeps_the_tax_in_zloty_apart(self):
        invoice = read(files.foreign_xml())
        self.assertEqual((invoice.currency, invoice.vat_total(), invoice.parts[0].vat_pln), ('EUR', Decimal('230.00'), Decimal('989.00')))
        self.assertEqual(found(invoice), [])

    def test_part_payments_and_settlement_change_what_is_left(self):
        settled = '<Rozliczenie><Odliczenia><Kwota>23.00</Kwota><Powod>kaucja</Powod></Odliczenia><DoZaplaty>100.00</DoZaplaty></Rozliczenie>'
        part = '<ZnacznikZaplatyCzesciowej>1</ZnacznikZaplatyCzesciowej><ZaplataCzesciowa><KwotaZaplatyCzesciowej>40.00</KwotaZaplatyCzesciowej><DataZaplatyCzesciowej>2026-12-02</DataZaplatyCzesciowej></ZaplataCzesciowa>'
        invoice = read(files.invoice_xml(pay=settled + files.payment(inside=part)))
        self.assertEqual((invoice.left(), invoice.settlement), (Decimal('60.00'), [('kaucja', Decimal('-23.00'))]))

    def test_dangerous_and_foreign_files_are_refused(self):
        bomb = '<?xml version="1.0"?><!DOCTYPE Faktura [<!ENTITY a "1"><!ENTITY b SYSTEM "file:///C:/Windows/win.ini">]>'
        cases = {
            'err_invoice_doctype': [files.invoice_xml(head=bomb), files.invoice_xml(head='<!DOCTYPE Faktura>'), files.invoice_xml(head=bomb).replace(b'FV/1/2026', b'&b;')],
            'err_invoice_xml': [b'', b'<Faktura', b'%PDF-1.7', files.invoice_xml().replace(b'FV/1/2026', b'&unknown;')],
            'err_invoice_kind': [b'<Potwierdzenie/>', b'<Faktura/>', b'<Faktura><Fa/></Faktura>'],
        }
        for code, samples in cases.items():
            for data in samples:
                with self.subTest(code=code, data=data[:80]), self.assertRaises(CodedError) as caught:
                    read(data)
                self.assertEqual(caught.exception.code, code)

    def test_a_doctype_is_refused_in_another_encoding(self):
        text = files.invoice_xml(head='').decode()
        data = f'<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE Faktura [<!ENTITY a "1">]>{text}'.encode('utf-16')
        with self.assertRaises(CodedError) as caught:
            read(data)
        self.assertEqual(caught.exception.code, 'err_invoice_doctype')

    def test_a_comment_does_not_cut_a_number(self):
        data = files.invoice_xml().replace(files.ACCOUNT.encode(), f'{files.ACCOUNT[:10]}<!-- x -->{files.ACCOUNT[10:]}'.encode())
        self.assertEqual(read(data).accounts[0].number, files.ACCOUNT)

    def test_an_unknown_form_shows_what_is_sure_and_names_the_rest(self):
        invoice = read(files.invoice_xml(schema='FA (9)', after='<NowePole>coś nowego</NowePole>'))
        self.assertEqual((invoice.known, invoice.number, invoice.total), (False, 'FV/1/2026', Decimal('123.00')))
        self.assertIn(('Fa › NowePole', 'coś nowego'), invoice.extra)
        self.assertIn('schema_unknown', found(invoice))
        self.assertIn('FA (9)', labels.problem_text(checks.problems(invoice, TODAY)[0], 'pl'))

    def test_a_value_that_cannot_be_read_is_told(self):
        invoice = read(files.invoice_xml(issued='2026-02-31', total='12,3'))
        self.assertEqual((invoice.issued, invoice.total), (None, None))
        self.assertEqual({name for name, _text in invoice.unread}, {'P_1', 'P_6', 'P_15'})
        self.assertIn('value_unread', found(invoice))

    def test_the_ksef_number_comes_from_the_name_of_the_file_only_when_its_sum_is_right(self):
        self.assertEqual(ksef_number(f'{KSEF}.xml'), KSEF)
        self.assertEqual(ksef_number(f'pobrane_{KSEF.lower()} (1).xml'), KSEF)
        self.assertEqual(ksef_number(KSEF.replace('629-AF', '628-AF')), '')
        self.assertEqual(ksef_number('5265877635-20251326-0100001AF629-AF'), '')
        self.assertEqual(read(files.invoice_xml(), f'{KSEF}.xml').ksef, KSEF)


class CheckTest(unittest.TestCase):
    def test_a_correct_invoice_has_no_remarks(self):
        self.assertEqual(found(read(files.invoice_xml())), [])

    def test_every_mistake_is_named(self):
        wrong_account = files.ACCOUNT[:-1] + ('0' if files.ACCOUNT[-1] != '0' else '1')
        cases = {
            'seller_nip_wrong': files.invoice_xml(nip='1111111112'),
            'buyer_nip_wrong': files.invoice_xml(buyer=files.party('Podmiot2', '2222222223', 'X')),
            'account_wrong': files.invoice_xml(pay=files.payment(wrong_account)),
            'line_value': files.invoice_xml(lines=files.line(1, quantity='2')),
            'rate_unknown': files.invoice_xml(lines=files.line(1, rate='19')),
            'lines_sum': files.invoice_xml(lines=files.line(1) + files.line(2)),
            'vat_value': files.invoice_xml(sums={'P_13_1': '100.00', 'P_14_1': '24.00'}, total='124.00'),
            'total_sum': files.invoice_xml(total='132.00'),
            'due_early': files.invoice_xml(pay=files.payment(due='2026-11-30')),
            'issued_later': files.invoice_xml(issued='2026-12-27'),
        }
        for code, data in cases.items():
            with self.subTest(code=code):
                problems = checks.problems(read(data), TODAY)
                self.assertEqual([problem['code'] for problem in problems], [code])
                for language in labels.LANGUAGES:
                    self.assertNotIn('{', labels.problem_text(problems[0], language))

    def test_rounding_and_a_short_price_are_not_mistakes(self):
        lines = ''.join(files.line(number, quantity='3', price='3.33', net='10.00') for number in range(1, 11))
        self.assertEqual(found(read(files.invoice_xml(lines=lines, sums={'P_13_1': '100.01', 'P_14_1': '23.00'}, total='123.01'))), [])

    def test_gross_prices_and_rates_of_both_forms_add_up(self):
        gross = files.line(1, price='', net='', P_9B='123.00', P_11A='123.00')
        self.assertEqual(found(read(files.invoice_xml(lines=gross))), [])
        for schema, rate in (('FA (2)', '0'), ('FA (3)', '0 WDT')):
            self.assertEqual(found(read(files.invoice_xml(schema=schema, lines=files.line(1, rate=rate), sums={'P_13_6_2': '100.00'}, total='100.00'))), [])

    def test_the_same_invoice_is_found_again_by_company_and_number(self):
        again = [read(files.invoice_xml('A/1')), read(files.invoice_xml('A/2')), read(files.invoice_xml('a / 1', issued='2026-12-02')), read(files.invoice_xml('A/1', nip=files.FACTOR_NIP))]
        self.assertEqual(checks.repeated(again), {2: 0})

    def test_texts_have_every_language(self):
        for texts in (labels.TEXTS, labels.PROBLEMS):
            for language in labels.LANGUAGES:
                self.assertTrue(all(texts[language].values()), language)


class PreviewTest(StepsCase):
    def test_the_pdf_shows_the_invoice_and_nothing_from_the_file_becomes_a_tag(self):
        evil = '<img src=x onerror=alert(1)>'
        invoice = read(files.invoice_xml('FV/7/2026', name=evil, lines=files.line(1, name=evil), pay=files.payment(inside='', LinkDoPlatnosci='http://x.test'), foot=f'<Stopka><Informacje>{files.tags(StopkaFaktury=evil)}</Informacje></Stopka>'))
        body = invoice_html(invoice, 'pl')
        self.assertNotIn('<img', body)
        self.assertNotIn('<a', body)
        path = str(self.folder / 'faktura.pdf')
        write_pdf(body, path)
        with pymupdf.open(path) as doc:
            text = ' '.join(''.join(page.get_text() for page in doc).split())
        for wanted in ('Faktura FV/7/2026', '01.12.2026', '123,00 PLN', 'Kupujący Testowy S.A.', 'Nie potwierdza, że faktura jest w KSeF', files.ACCOUNT[-4:]):
            self.assertIn(wanted, text)

    def test_the_preview_speaks_four_languages(self):
        invoice = read(files.correction_xml())
        titles = [invoice_html(invoice, language).split('</h1>')[0] for language in labels.LANGUAGES]
        self.assertEqual(len(set(titles)), 4)


if __name__ == '__main__':
    unittest.main()
