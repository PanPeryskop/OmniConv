import contextlib
import io
import json
import sqlite3
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pymupdf

from app.services import anki_bold, anki_cards, anki_gaps, anki_visual, anki_words
from app.services.anki_card import make_card
from app.services.anki_cards import CardGenerator, fair_shares
from app.services.anki_text import locate, restore_math, wrap_math
from app.services.anki_source import extract
from app.utils.exceptions import CodedError
from app.services.card_text import card_html, safe_gaps
from tests import other_browser
from tests.test_anki import FACTS, AppCase, basic, paged_source

TEXT = 'Water is a chemical compound. It boils at 100 degrees. Nothing else happens in here today.'


def passage(text, **extra):
    return {'file': 'a.pdf', 'file_id': None, 'page': 1, 'unit': 1, 'chapter': '', 'text': text, **extra}


def run(replies, sources, count=None, **options):
    generator, seen = CardGenerator(), []

    def request(output, system, user, *_args):
        name = output['json_schema']['name']
        seen.append((name, system, user))
        reply = replies(name, user) if callable(replies) else None
        return json.dumps(reply if reply is not None else {'cards': [], 'fixes': [], 'best': []})

    with mock.patch.object(generator, 'request', request), mock.patch.object(generator, 'parallel', lambda: 1):
        return generator.generate(sources, 'basic', 'auto', count, **options), seen


class BoldTest(unittest.TestCase):
    def marked(self, lines, text):
        return anki_bold.mark(text, anki_bold.spans(text, anki_bold.phrases(lines)))

    def test_the_right_occurrence_is_marked(self):
        lines = [[('A cell is small. The ', False), ('cell', True), (' divides.', False)]]
        text = 'A cell is small. The cell divides. ' + 'x' * 40
        self.assertEqual(self.marked(lines, text), text.replace('The cell', 'The **cell**'))

    def test_headings_and_fully_bold_pages_are_not_marked(self):
        self.assertEqual(anki_bold.phrases([[('Chapter 1', True)], [('', False), ('Title', True), (' ', False)]]), [])
        text = 'So everything here is bold'
        self.assertEqual(self.marked([[('So ', False), ('everything here is bold', True)]], text), text)

    def test_only_markers_are_removed(self):
        self.assertEqual(anki_bold.unmark('**ATP** is a **b c**, d'), 'ATP is a b c, d')
        for code in ('2**3**4', 'f(**kw, **other)', '{**a,**b}', '2 ** 3 ** 4'):
            self.assertEqual(anki_bold.unmark(code), code)

    def test_the_model_sees_bold_text_and_cards_stay_clean(self):
        source = paged_source([FACTS[0] + ' ' + 'x' * 60])
        source['segments'][0]['bold'] = [{'text': 'alpha', 'before': 'Fact number'}]
        item = basic('What is **alpha**?', 'The **first** element', 'Fact number **alpha** describes the alpha')
        result, seen = run(lambda name, user: {'cards': [item]} if name == 'flashcards' and 'already exist' not in user else None, [source])
        self.assertIn('Fact number **alpha** describes the alpha element', seen[0][2])
        self.assertIn('only a hint', seen[0][1])
        card = result['cards'][0]
        self.assertEqual((card['front'], card['back'], card['quote']), ('What is alpha?', 'The first element', 'Fact number alpha describes the alpha'))


class MathTest(unittest.TestCase):
    def test_formulas_survive_json_and_get_delimiters(self):
        broken = json.loads('"\\\\( I = \\frac{Q}{t} \\\\)"')
        self.assertEqual(restore_math(broken), '\\( I = \\frac{Q}{t} \\)')
        self.assertEqual(wrap_math('1,6·10^{-19} C'), '\\(1,6·10^{-19}\\) C')
        self.assertEqual(wrap_math('plain text'), 'plain text')

    def test_dollar_formulas_become_anki_formulas(self):
        self.assertEqual(restore_math('Energia $E = mc^2$ i $$a_{b_{c}}$$'), r'Energia \(E = mc^2\) i \[a_{b_{c} }\]')
        card = make_card('cloze', {'text': r'Wynik to $\frac{a}{b_{c}}$ zawsze.', 'hidden': [r'$\frac{a}{b_{c}}$'], 'quote': 'Wynik to a przez b zawsze.', 'passage': 1}, [{'file': 'a', 'file_id': None, 'page': 1, 'unit': 1, 'chapter': '', 'text': 'Wynik to a przez b zawsze.'}])
        self.assertEqual(card['text'], r'Wynik to {{c1::\(\frac{a}{b_{c} }\)}} zawsze.')

    def test_card_text_is_ready_for_anki(self):
        folder = Path(__file__).parent / 'fixtures'
        for text, expected in json.loads((folder / 'card_text.json').read_text(encoding='utf-8')):
            with self.subTest(text):
                self.assertEqual(card_html(text), expected)
        for text, expected, _count in json.loads((folder / 'card_gaps.json').read_text(encoding='utf-8')):
            with self.subTest(text):
                self.assertEqual(safe_gaps(text), expected)
                self.assertEqual(safe_gaps(expected), expected)

    def test_a_latex_quote_is_found_in_plain_text(self):
        self.assertIsNotNone(locate('$ I = U/R $', [{'text': 'Prawo Ohma: $I = U/R$ dla opornika.'}]))
        passages = [passage('Resistance follows R = U/I in metals.')]
        self.assertIsNotNone(locate('\\( R = \\frac{U}{I} \\)', passages))
        self.assertIsNone(locate('\\( E = m c^2 \\)', passages))


class GapTest(unittest.TestCase):
    def test_uncovered_facts_are_listed(self):
        group = anki_gaps.find_gaps([[passage(TEXT)]], [{'quote': 'Water is a chemical compound', 'source': {'file': 'a.pdf', 'unit': 1}}])[0]
        self.assertEqual((group['total'], group['covered']), (2, 1))
        self.assertEqual([gap['text'] for gap in group['gaps']], ['It boils at 100 degrees.'])

    def test_bold_text_counts_as_a_fact(self):
        at = TEXT.index('happens')
        group = anki_gaps.find_gaps([[passage(TEXT, bold=[(at, at + 7)])]], [])[0]
        self.assertEqual(group['total'], 3)


class PlainMathTest(unittest.TestCase):
    def test_ordinary_words_are_not_formulas(self):
        self.assertEqual(restore_math(r'Zweiwertige \(\text{Eisenionen}\) und \( \text{H}_2\text{O} \)'), r'Zweiwertige Eisenionen und \( \text{H}_2\text{O} \)')


class WordTest(unittest.TestCase):
    SOURCE = 'Prawo Ohma obowiązuje w stałej temperaturze przewodnika.'

    def test_only_unknown_words_are_suspicious(self):
        found = anki_words.suspicious_words(['W jakim warbie obowiązuje prawo Ohma?', 'Jaka jest temperatura przewodników?'], self.SOURCE)
        self.assertEqual(found, [['jakim', 'warbie'], []])

    def test_a_fix_changes_only_the_reported_word(self):
        items = [('W jakim warbie?', ['warbie'])]
        self.assertTrue(anki_words.usable_fix({'card': 1, 'word': 'warbie', 'replacement': 'zakresie'}, items))
        for bad in ({'card': 2, 'word': 'warbie', 'replacement': 'x'}, {'card': 1, 'word': 'jakim', 'replacement': 'innym'}, {'card': 1, 'word': 'warbie', 'replacement': ' '}):
            self.assertFalse(anki_words.usable_fix(bad, items))
        self.assertEqual(anki_words.replace_word('Warbie i warbienie', 'warbie', 'zakresie'), 'Zakresie i warbienie')

    def test_a_similar_source_word_is_suggested(self):
        prompt = anki_words.fix_prompt([('Die anoygene Photosynthese', ['anoygene', 'warbie'])], 'Die anoxygene Photosynthese')
        self.assertIn('check: anoygene [anoxygene], warbie', prompt)

    def test_fixes_are_applied_once(self):
        def reply(name, user):
            if name == 'flashcards':
                return {'cards': [basic('W jakim warbie?', 'W stałej', self.SOURCE)]} if 'already exist' not in user else None
            return {'fixes': [{'card': 1, 'word': 'warbie', 'replacement': 'zakresie'}]} if name == 'fixes' else None

        result, seen = run(reply, [paged_source([self.SOURCE])])
        self.assertEqual(result['cards'][0]['front'], 'W jakim zakresie?')
        self.assertEqual([name for name, *_ in seen].count('fixes'), 1)


class AutoTest(unittest.TestCase):
    PAGES = [f'{fact} ' + 'filler words ' * 170 for fact in FACTS[:3]]

    def reply(self, name, user):
        if name != 'flashcards':
            return None
        return {'cards': [basic(f'What is {n}?', f'{n} thing', fact) for n, fact in zip(('alpha', 'beta', 'gamma'), FACTS, strict=False) if fact in user.split('<material>')[1]]}

    def test_auto_reads_everything_and_can_be_resumed(self):
        first, _seen = run(self.reply, [paged_source(self.PAGES)], mode='fast')
        self.assertEqual([card['source']['page'] for card in first['cards']], [1, 2, 3])
        self.assertEqual(len(first['parts_done']), 3)
        rest, seen = run(self.reply, [paged_source(self.PAGES)], mode='fast', done=first['parts_done'][:2], existing=first['cards'][:2])
        self.assertEqual([card['front'] for card in rest['cards']], ['What is gamma?'])
        self.assertEqual([name for name, *_ in seen].count('flashcards'), 1)

    def test_uids_are_stable(self):
        first, second = (run(self.reply, [paged_source(self.PAGES)], mode='fast')[0]['cards'] for _ in range(2))
        self.assertEqual([card['uid'] for card in first], [card['uid'] for card in second])
        self.assertEqual(len({card['uid'] for card in first}), 3)

    def test_values_from_a_worked_example_are_dropped_in_auto_mode(self):
        marked = [2, 9]

        def reply(name, _user):
            return {'cards': [basic(), basic(front='How many rows are in the second part?', back='4')]} if name == 'flashcards' else {'example': marked} if name == 'review' else None

        count = lambda **options: len(run(reply, [paged_source([FACTS[0]])], mode='fast', **options)[0]['cards'])
        self.assertEqual((count(), count(count=2)), (1, 2))
        marked = [1, 2]
        self.assertEqual(count(), 2)

    def test_the_gap_search_adds_only_a_share_unless_asked(self):
        limits = []

        def reply(name, _user):
            return {'cards': [basic(quote='The value of item 7 is 7.')]} if name == 'flashcards' else None

        def note(card_type, language, count, *rest, **options):
            limits.append((count, rest[-1]))
            return ''

        source = [paged_source([' '.join(f'The value of item {n} is {n}.' for n in range(40))])]
        with mock.patch.object(anki_cards, 'system_prompt', note):
            run(reply, source)
            run(reply, source, only_gaps=True)
        (first, missing), (gaps, only_missing), (asked, all_missing) = limits
        self.assertEqual((missing, only_missing, all_missing), (False, True, False))
        self.assertLess(gaps, first)
        self.assertEqual(asked, 41)

    def test_fast_mode_skips_the_gap_search(self):
        source = [paged_source([FACTS[0] + ' ' + TEXT])]
        counts = [[name for name, *_ in run(self.reply, source, mode=mode)[1]].count('flashcards') for mode in ('fast', 'thorough')]
        self.assertEqual(counts, [1, 2])

    def test_an_interrupted_choice_never_returns_too_many_cards(self):
        generator = CardGenerator()

        def request(output, _system, user, *_args):
            if output['json_schema']['name'] == 'choice':
                raise CodedError('err_anki_llm_offline')
            return json.dumps(self.reply(output['json_schema']['name'], user) or {'cards': []})

        with mock.patch.object(generator, 'request', request), mock.patch.object(generator, 'parallel', lambda: 1), self.long_material():
            result = generator.generate([paged_source(self.PAGES)], 'basic', 'auto', 2)
        self.assertEqual((len(result['cards']), result['warning']), (2, 'err_anki_llm_offline'))

    @staticmethod
    def long_material():
        return mock.patch.multiple(anki_cards, LONG_MATERIAL=0, MAX_CANDIDATE_CHARS=10)

    def test_best_cards_are_chosen_only_from_long_material(self):
        kinds = lambda **options: [name for name, *_ in run(self.reply, [paged_source(self.PAGES)], count=2, **options)[1]]
        self.assertNotIn('choice', kinds())
        with self.long_material():
            self.assertIn('choice', kinds())
            self.assertNotIn('choice', kinds(existing=[{'front': 'Own', 'back': 'Card', 'source': {}}]))

    def test_the_limit_is_shared_by_all_parts(self):
        self.assertEqual(fair_shares([100, 100, 200], 8), [2, 2, 4])
        self.assertEqual(sum(fair_shares([1000] * 37, 100)), 100)
        with mock.patch.multiple(anki_cards, MAX_AUTO=3, LONG_CHUNK_CHARS=10, AUTO_CHARS_PER_CARD=1):
            result, _seen = run(self.reply, [paged_source(self.PAGES)])
        self.assertEqual(([card['source']['page'] for card in result['cards']], result['limit']), ([1, 2, 3], 3))


class EchoTest(unittest.TestCase):
    def test_a_card_that_answers_itself_is_dropped(self):
        make = lambda front, back: make_card('basic', basic(front=front, back=back), [passage(FACTS[0])])
        self.assertIsNone(make('Jak nazywają się sieci neuronowe?', 'Sieci neuronowe'))
        self.assertIsNotNone(make('Is the gap before alpha longer or shorter than after it?', 'Shorter'))
        self.assertIsNotNone(make('What is alpha?', 'The first element'))


class ReverseTest(unittest.TestCase):
    def card(self, term, back='The first element'):
        return make_card('basic', basic(back=back, term=term), [passage(FACTS[0])], reverse=True)

    def test_a_term_is_kept_only_when_it_is_not_given_away(self):
        self.assertEqual(self.card('Alpha')['term'], 'Alpha')
        self.assertNotIn('term', self.card(''))
        self.assertNotIn('term', self.card('Alpha', 'Alpha is the first element'))
        self.assertNotIn('term', make_card('basic', basic(), [passage(FACTS[0])]))


class ReverseDeckTest(unittest.TestCase):
    def test_reversed_cards_are_optional(self):
        def reply(name, _user):
            return {'cards': [basic(**({'term': 'Alpha'} if reverse else {}))]} if name == 'flashcards' else None

        reverse = False
        plain, _seen = run(reply, [paged_source([FACTS[0]])], mode='fast')
        self.assertEqual(len(plain['cards']), 1)
        reverse = True
        both, _seen = run(reply, [paged_source([FACTS[0]])], mode='fast', reverse=True)
        self.assertEqual([(card['front'], card['back'], card.get('reversed')) for card in both['cards']],
                         [('What is alpha?', 'The first element', None), ('The first element', 'Alpha', True)])
        self.assertEqual(len({card['uid'] for card in both['cards']}), 2)


class ReviseTest(unittest.TestCase):
    CARD = {'type': 'basic', 'front': 'What is alpha?', 'back': 'The first element', 'source': {}}

    def revise(self, action, cards):
        generator = CardGenerator()
        with mock.patch.object(generator, 'request', lambda *_args: json.dumps({'cards': cards})):
            return generator.revise(self.CARD, action, 'auto', [passage(' '.join(FACTS))])

    def test_actions(self):
        self.assertEqual(len(self.revise('improve', [basic('Which element is alpha?')])), 1)
        self.assertEqual(len(self.revise('split', [basic('Which element is alpha?'), basic('What is beta?', 'b', FACTS[1])])), 2)
        for action, cards in (('split', [basic('Which element is alpha?')]), ('similar', [basic()]), ('improve', [basic(quote='This is nowhere in the text')])):
            with self.assertRaises(CodedError, msg=action):
                self.revise(action, cards)


class GraphicTest(AppCase):
    def drawing(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 60), FACTS[0])
            for n in range(5):
                page.draw_rect(pymupdf.Rect(100 + n * 60, 400 - n * 40, 140 + n * 60, 500), color=(0, 0, 1), fill=(0, 0, 1))
            page.draw_line((90, 500), (420, 500))
            page.insert_text((110, 512), 'labels')
            doc.new_page().insert_text((50, 60), FACTS[1])
            return doc.tobytes()

    def test_vector_drawings_are_found(self):
        path = self.folder / 'draw.pdf'
        path.write_bytes(self.drawing())
        crops = anki_visual.graphics(str(path), 0)
        self.assertEqual(len(crops), 1)
        x0, y0, x1, y1 = crops[0]
        self.assertLess(x0, 100 / 595)
        self.assertGreater(y1, 500 / 842)
        self.assertEqual(anki_visual.graphics(str(path), 1), [])
        self.assertEqual(extract(str(path), 'pdf')['visual'], [1])

    def test_cards_from_graphics_are_marked_and_exported_with_the_picture(self):
        file_id = self.source('draw.pdf', self.drawing())['file_id']
        generator, seen = CardGenerator(), []
        path = self.folder / 'draw2.pdf'
        path.write_bytes(self.drawing())
        source = {**extract(str(path), 'pdf'), 'name': 'draw.pdf', 'id': file_id, 'path': str(path)}

        def request(output, _system, user, *_args):
            name = output['json_schema']['name']
            seen.append((name, user))
            return json.dumps({'cards': [{'weight': 3, 'front': 'Which bar is the tallest?', 'back': 'The last one'}] if name == 'graphic_cards' else [basic()]})

        with mock.patch.object(generator, 'request', request), mock.patch.object(generator, 'parallel', lambda: 1), \
                mock.patch('app.services.llm.LLMService.sees_images', return_value=True):
            cards = generator.generate([source], 'basic', 'auto', None, mode='fast', visuals=True)['cards']
        self.assertTrue(cards[-1]['visual'])
        self.assertEqual((cards[-1]['image']['page'], cards[-1]['image']['side'], cards[-1]['quote']), (1, 'back', ''))
        self.assertIn('What is alpha?', seen[-1][1][0]['text'])
        self.assertTrue(seen[-1][1][1]['image_url']['url'].startswith('data:image/png;base64,'))
        data = self.client.post('/api/anki/export', json={'cards': cards, 'deck_name': 'x', 'ui_language': 'pl'}).get_json()['data']
        with self.client.get(data['download_url']) as response, zipfile.ZipFile(io.BytesIO(response.get_data())) as package:
            media = json.loads(package.read('media'))
            self.assertEqual(len(media), 1)
            self.assertTrue(package.read('0').startswith(b'\x89PNG'))
            database = self.folder / 'visual.anki2'
            database.write_bytes(package.read('collection.anki2'))
        with contextlib.closing(sqlite3.connect(database)) as db:
            fields, tags = db.execute("SELECT flds, tags FROM notes WHERE flds LIKE 'Which bar%'").fetchone()
        self.assertNotIn('<img ', fields.split('\x1f')[0])
        self.assertIn(f'<img src="{media["0"]}">', fields.split('\x1f')[1])
        self.assertIn('z_obrazka', tags)

    def test_page_graphics_and_source_preview(self):
        file_id = self.source('draw.pdf', self.drawing())['file_id']
        crops = self.client.get(f'/api/anki/sources/{file_id}/graphics/1').get_json()['data']['crops']
        x0, y0, x1, y1 = crops[0]
        picture = self.client.get(f'/api/anki/sources/{file_id}/page/1?x0={x0}&y0={y0}&x1={x1}&y1={y1}&w=300')
        self.assertEqual((picture.status_code, picture.mimetype), (200, 'image/png'))
        plain = self.client.get(f'/api/anki/sources/{file_id}/page/1?w=400')
        marked = self.client.get(f'/api/anki/sources/{file_id}/page/1', query_string={'w': 400, 'quote': FACTS[0]})
        self.assertNotEqual(plain.get_data(), marked.get_data())
        self.assertEqual(self.client.get(f'/api/anki/sources/{file_id}/page/9').status_code, 404)
        place = self.client.get(f'/api/anki/sources/{file_id}/place', query_string={'unit': 1, 'quote': 'describes the alpha'}).get_json()['data']
        self.assertEqual((place['quote'], place['page'], place['visual']), ('describes the alpha', 1, True))
        self.assertEqual(other_browser(self.app).get(f'/api/anki/sources/{file_id}/page/1').status_code, 404)


if __name__ == '__main__':
    unittest.main()
