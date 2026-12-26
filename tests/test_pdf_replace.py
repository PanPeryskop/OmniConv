import io
import os
import shutil
import tempfile
import unittest

import pymupdf

from app import create_app
from app.services import pdf_ai, pdf_replace
from app.services import pdf_editor as pe
from tests.fixtures.build_fixtures import build

HTML = """
<p>Umowę podpisał Jan <b>Kowalski</b> dnia 3 maja. Pan KOWALSKI zapłaci z góry, a Kowalskiemu nic nie grozi.</p>
<p>Drugi raz <i>Kowalski</i> oraz Kowalski.</p>
"""


class ReplaceTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'page.pdf')

    def build(self, draw):
        with pymupdf.open() as doc:
            page = doc.new_page(width=500, height=400)
            draw(page)
            doc.save(self.path)

    def contract(self):
        self.build(lambda page: page.insert_htmlbox((40, 40, 460, 200), HTML, css='body{font-family:sans-serif;font-size:12pt} p{margin:14pt 0}'))

    def replace(self, query, replacement, skip=(), whole_word=True, match_case=False, ops=()):
        return pdf_replace.replace_document(self.path, list(ops), {'query': query, 'whole_word': whole_word, 'match_case': match_case}, replacement, skip)

    def blocks(self, ops):
        return pe.render_preview(self.path, 0, [{**op, 'g': 1} for op in ops], 200)['blocks']

    def text(self, ops):
        return ' | '.join(pdf_ai.block_text(block) for block in self.blocks(ops))

    def test_every_match_changes_and_keeps_its_style(self):
        self.contract()
        result = self.replace('kowalski', 'Nowak')
        self.assertEqual((result['count'], result['missed'], result['notes']), (4, 0, []))
        text = self.text(result['ops'])
        self.assertIn('Jan Nowak dnia', text)
        self.assertIn('Pan NOWAK zapłaci', text)
        self.assertIn('Kowalskiemu', text)
        spans = [span for block in self.blocks(result['ops']) for line in block['lines'] for span in line['spans'] if span['t'].strip() == 'Nowak']
        self.assertEqual([(span['b'], span['i']) for span in spans], [(True, False), (False, True)])

    def test_unticked_matches_stay(self):
        self.contract()
        result = self.replace('Kowalski', 'Nowak', skip=[0, 2], match_case=True)
        self.assertEqual(result['count'], 1)
        self.assertIn('Jan Kowalski dnia', self.text(result['ops']))
        self.assertIn('Drugi raz Nowak oraz Kowalski.', self.text(result['ops']))

    def test_part_of_a_word_and_removal(self):
        self.contract()
        self.assertEqual(self.replace('Kowalski', 'Nowak', whole_word=False, match_case=True)['count'], 4)
        self.assertIn('Drugi raz oraz.', self.text(self.replace('Kowalski', '', match_case=True)['ops']).replace(' .', '.'))

    def test_a_word_broken_between_lines_is_found(self):
        self.build(lambda page: [page.insert_text((40, 60 + 14 * n), line, fontsize=11) for n, line in enumerate(('Strony zgodnie ustalily, ze pan Kowal-', 'ski zaplaci w terminie i bez zwloki, a'))])
        result = self.replace('Kowalski', 'Nowak')
        self.assertEqual((result['count'], result['missed']), (1, 0))
        self.assertIn('pan Nowak zaplaci', self.text(result['ops']))

    def test_turned_text_is_reported_not_changed(self):
        self.build(lambda page: (page.insert_text((100, 200), 'Kowalski', rotate=90), page.insert_text((200, 60), 'Kowalski')))
        result = self.replace('Kowalski', 'Nowak')
        self.assertEqual((result['count'], result['missed'], len(result['ops'])), (1, 1, 1))

    def test_longer_words_that_cover_something_are_reported(self):
        self.build(lambda page: (page.insert_text((40, 60), 'Kupujacy: Kowalski', fontsize=11), page.insert_text((40, 74), 'Adres: Dluga 5', fontsize=11), page.insert_text((180, 60), 'Kwota 100', fontsize=11), page.insert_text((180, 74), 'Razem 200', fontsize=11)))
        result = self.replace('Kowalski', 'Brzeczyszczykiewicz-Nowakowski ' * 4)
        self.assertEqual(len(result['notes']), 1)
        self.assertEqual(result['notes'][0]['page'], 0)
        self.assertTrue(result['notes'][0].get('size') or result['notes'][0].get('hits'))

    def test_earlier_changes_are_respected(self):
        self.contract()
        first = [{**op, 'g': 1} for op in self.replace('Kowalski', 'Nowak')['ops']]
        second = self.replace('Nowak', 'Zieliński', ops=first)
        self.assertEqual(second['count'], 4)
        layout = pe.render_preview(self.path, 0, [*first, *({**op, 'g': 2} for op in second['ops'])], 200)
        self.assertIn('Jan Zieliński dnia', ' '.join(pdf_ai.block_text(block) for block in layout['blocks']))


class RouteTest(unittest.TestCase):
    def test_route_finds_and_replaces(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        client = create_app().test_client()
        with open(build(os.path.join(folder, 'pe_test.pdf')), 'rb') as handle:
            file_id = client.post('/api/upload', data={'file': (io.BytesIO(handle.read()), 'pe_test.pdf')}).get_json()['data']['file_id']
        search = {'file_id': file_id, 'query': 'punkt listy', 'whole_word': True, 'match_case': True}
        found = client.post('/api/pdf/edit/search', json={**search, 'broken': True}).get_json()['data']['matches']
        self.assertEqual(len(found), 3)
        data = client.post('/api/pdf/edit/replace', json={**search, 'replacement': 'element', 'skip': [1]}).get_json()['data']
        self.assertEqual((data['count'], [pdf_ai.op_text(op) for op in data['ops']]), (2, ['Pierwszy element', 'Trzeci element']))
        self.assertEqual(client.post('/api/pdf/edit/replace', json={**search, 'query': ' '}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
