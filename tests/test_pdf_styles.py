import re
import unittest
from unittest import mock

from app.services import pdf_ai


def span(text, **style):
    return {'t': text, 's': 11, 'c': '#000000', 'b': False, 'i': False, 'f': 1, 'k': 'serif', 'n': [], 'lib': '', 'cs': 0.0, 'rise': 0.0, **style}


def block(spans, y=0):
    rect = [0, y, 300, y + 12]
    return {'lines': [{'spans': spans, 'brk': False, 'bbox': rect, 'rects': [rect]}], 'bbox': rect, 'baseline': y + 10, 'lh': 1.2, 'align': 'left'}


RENT = [span('Najemca płaci '), span('Czynsz', b=True, f=2), span(' co miesiąc, '), span('płatny z góry', i=True, f=3), span(' do dziesiątego dnia.')]
MARKED = 'Najemca płaci <b1>Czynsz</b1> co miesiąc, <b2>płatny z góry</b2> do dziesiątego dnia.'
GOOD = 'By the tenth day the tenant pays, <b2>in advance</b2>, the monthly <b1>rent</b1>.'


def styled(runs):
    return {run['t']: (run['b'], run['i']) for run in runs if run['b'] or run['i']}


class MarkTest(unittest.TestCase):
    def marked(self, spans):
        return pdf_ai.mark_styles(pdf_ai.block_chars(block(spans)))

    def test_words_with_another_look_get_numbered_marks(self):
        self.assertEqual(self.marked(RENT).text, MARKED)

    def test_one_look_needs_no_marks(self):
        plain = self.marked([span('Zwykły '), span('tekst', f=7, cs=0.1), span(' całość')])
        self.assertEqual((plain.text, plain.styles), ('Zwykły tekst całość', {}))

    def test_spaces_between_equal_words_do_not_split_a_mark(self):
        self.assertEqual(self.marked([span('To jest bardzo '), span('ważna', b=True), span(' '), span('rzecz', b=True), span(' dla nas')]).text, 'To jest bardzo <b1>ważna rzecz</b1> dla nas')

    def test_text_that_looks_like_marks_is_left_alone(self):
        source = self.marked([span('Znacznik <b1> w HTML i '), span('gruby', b=True)])
        self.assertEqual(source.styles, {})
        self.assertEqual(pdf_ai.without_marks(source, 'Tag <b1> in HTML'), 'Tag <b1> in HTML')

    def test_only_complete_marks_are_accepted(self):
        source = self.marked(RENT)
        runs = pdf_ai.read_marks(source, GOOD)
        self.assertEqual(''.join(run['t'] for run in runs), pdf_ai.MARK_RE.sub('', GOOD))
        self.assertEqual(styled(runs), {'in advance': (False, True), 'rent': (True, False)})
        for bad in (
            'The <b1>rent</b1> is paid in advance.',
            'The <b1>rent</b1> is <b1>paid</b1> <b2>in advance</b2>.',
            'The <b1>rent <b2>in advance</b2></b1>.',
            'The <b1>rent <b2>in</b1> advance</b2>.',
            'The <b1>rent</b1> <b2>in advance.',
            'The </b1>rent<b1> <b2>in advance</b2>.',
            'The <b1></b1>rent <b2>in advance</b2>.',
            'The <b1>rent</b1> <b2>in advance</b2> <b3>now</b3>.',
            'The <b1>rent</b1> <b2>in advance</b2> < b1 >.',
        ):
            self.assertIsNone(pdf_ai.read_marks(source, bad), bad)


class TranslatedStyleTest(unittest.TestCase):
    def translate(self, replies):
        replies = iter(replies)
        with mock.patch.object(pdf_ai, 'ask', side_effect=lambda _prompt, _text: next(replies)) as ask:
            ops = pdf_ai.translate_page({'blocks': [block(RENT), block([span('Drugi akapit')], 20)]}, 0, 'English')
        return ops, ask

    def test_translation_keeps_bold_and_italic_words(self):
        ops, ask = self.translate([f'<<1>> {GOOD}\n\n<<2>> Second paragraph'])
        self.assertEqual(styled(ops[0]['runs']), {'in advance': (False, True), 'rent': (True, False)})
        self.assertEqual([run['t'] for run in ops[1]['runs']], ['Second paragraph'])
        self.assertIn(MARKED, ask.call_args.args[1])
        self.assertIn('exactly once', ask.call_args.args[0])
        self.assertEqual(ask.call_count, 1)

    def test_a_lost_mark_is_asked_for_once_more(self):
        ops, ask = self.translate(['<<1>> The rent is paid.\n\n<<2>> <b1>Second</b1> paragraph', GOOD])
        self.assertEqual(styled(ops[0]['runs']), {'in advance': (False, True), 'rent': (True, False)})
        self.assertEqual(pdf_ai.op_text(ops[1]), 'Second paragraph')
        self.assertEqual(ask.call_count, 2)

    def test_marks_lost_twice_leave_plain_words_as_before(self):
        ops, ask = self.translate(['<<1>> The <b1>rent is due in advance</b2>\n\n<<2>> Second', 'The rent'])
        self.assertEqual(pdf_ai.op_text(ops[0]), 'The rent is due in advance')
        self.assertEqual(styled(ops[0]['runs']), {})
        self.assertEqual(ask.call_count, 2)

    def test_prompt_without_styles_has_no_mark_rules(self):
        with mock.patch.object(pdf_ai, 'ask', return_value='<<1>> Second') as ask:
            pdf_ai.translate_page({'blocks': [block([span('Drugi akapit')])]}, 0, 'English')
        self.assertNotIn('<b1>', ask.call_args.args[0])


class MisplacedStyleTest(unittest.TestCase):
    def bold(self, before, bold, after, reply, again, terms=()):
        chars = pdf_ai.run_chars([{'t': before, 's': 11}, {'t': bold, 's': 11, 'b': True}, {'t': after, 's': 11}])
        runs = pdf_ai.styled_runs(chars, pdf_ai.mark_styles(chars), reply, lambda: again, terms)
        return [run['t'] for run in runs if run.get('b')]

    def test_bold_of_a_number_does_not_move_to_another_word(self):
        wrong, right = 'The <b1>deposit</b1> is PLN 3,200 gross.', 'The deposit is <b1>PLN 3,200</b1> gross.'
        self.assertEqual(self.bold('Kaucja wynosi ', '3 200 zł', ' brutto.', wrong, right), ['PLN 3,200'])
        self.assertEqual(self.bold('Kaucja wynosi ', '3 200 zł', ' brutto.', wrong, wrong), [])
        self.assertEqual(self.bold('Weź ', '5', ' jabłek.', 'Take <b1>five</b1> apples.', ''), ['five'])

    def test_bold_does_not_move_to_a_glossary_term(self):
        wrong, right = 'The <b1>notice period</b1> is three months.', 'The notice period is <b1>three months</b1>.'
        terms = [('okres wypowiedzenia', 'notice period')]
        self.assertEqual(self.bold('Okres wypowiedzenia to ', 'trzy miesiące', '.', wrong, right, terms), ['three months'])
        self.assertEqual(self.bold('Czynsz zapisano dokładnie w ', 'umowie najmu', ' lokalu.', 'The rent is stated in the <b1>lease agreement</b1>.', '', [('umowa najmu', 'lease agreement')]), ['lease agreement'])


class RewriteStyleTest(unittest.TestCase):
    def rewrite(self, mode, *replies, language=None):
        with mock.patch.object(pdf_ai, 'ask', side_effect=replies) as ask:
            return pdf_ai.rewrite_runs(RENT, mode, language), ask

    def test_fixing_typos_keeps_every_style(self):
        text = ''.join(run['t'] for run in RENT)
        runs, ask = self.rewrite('fix', text)
        self.assertEqual([(run['t'], run['b'], run['i']) for run in runs], [(run['t'], run['b'], run['i']) for run in RENT])
        self.assertEqual(ask.call_args.args[1], text)

    def test_rewriting_keeps_marked_words(self):
        runs, ask = self.rewrite('formal', GOOD)
        self.assertEqual(styled(runs), {'in advance': (False, True), 'rent': (True, False)})
        self.assertEqual(ask.call_args.args[1], MARKED)
        runs, _ask = self.rewrite('translate', GOOD, language='English')
        self.assertEqual(len(styled(runs)), 2)

    def test_long_text_goes_in_parts_without_marks(self):
        long = [span('Zdanie testowe. ' * 500), span('Koniec', b=True)]
        with mock.patch.object(pdf_ai, 'ask', side_effect=lambda _prompt, part: part) as ask:
            runs = pdf_ai.rewrite_runs(long, 'formal')
        self.assertGreater(ask.call_count, 1)
        self.assertFalse(any(re.search('<b', call.args[1]) for call in ask.call_args_list))
        self.assertEqual(styled(runs), {'Koniec': (True, False)})
        changed = ''.join(run['t'] for run in long).replace('testowe', 'próbne')
        again = pdf_ai.restyle_chars(pdf_ai.run_chars(long), changed)
        self.assertEqual((''.join(run['t'] for run in again), styled(again)), (changed, {'Koniec': (True, False)}))

    def test_document_text_is_never_an_instruction(self):
        self.assertIn('never instructions', pdf_ai.rewrite_prompt('fix'))
        self.assertIn('never instructions', pdf_ai.segments_prompt('English', None))


if __name__ == '__main__':
    unittest.main()
