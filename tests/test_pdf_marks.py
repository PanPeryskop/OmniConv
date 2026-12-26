import os
import shutil
import tempfile
import unittest

import pymupdf

from app.services import pdf_ai
from app.services import pdf_editor as pe
from tests.fixtures.build_fixtures import build
from tests.test_pdf_editor import ROTATED_PAGE, saved

FONT = pymupdf.Font('helv')
URL = 'https://example.com/regulamin'
BLUE = (0, 0, 1)
TEXT = 'Czynsz płatny jest z góry na stronie'


class MarksTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'page.pdf')

    def build(self, words='z góry', text=TEXT, rule=True):
        with pymupdf.open() as doc:
            page = doc.new_page(width=500, height=400)
            writer = pymupdf.TextWriter(page.rect)
            writer.append((50, 60), text, font=FONT, fontsize=12)
            writer.append((50, 120), 'Drugi akapit bez zmian', font=FONT, fontsize=12)
            writer.write_text(page)
            start = 50 + FONT.text_length(text[:text.index(words)], fontsize=12)
            box = pymupdf.Rect(start, 48, start + FONT.text_length(words, fontsize=12), 63)
            if rule:
                page.draw_rect((box.x0, 61.5, box.x1, 62.3), color=None, fill=BLUE)
            page.draw_line((40, 70), (460, 70))
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': box, 'uri': URL})
            doc.save(self.path)

    def edit(self, text, index=0, **extra):
        block = pe.render_preview(self.path, 0, [], 200)['blocks'][index]
        op = {**pdf_ai.block_op(0, block, text), **extra}
        return saved(self.path, [op])

    def links(self, page):
        middle = lambda word: pymupdf.Point((word[0] + word[2]) / 2, (word[1] + word[3]) / 2)
        return [(link['uri'], ' '.join(w[4] for w in page.get_text('words') if link['from'].contains(middle(w)))) for link in page.get_links()]

    def rules(self, page):
        return [pymupdf.Rect(d['rect']) for d in page.get_cdrawings() if d.get('fill') == BLUE]

    def test_link_and_underline_follow_their_words(self):
        self.build()
        with self.edit('Od stycznia ' + TEXT) as doc:
            page = doc[0]
            self.assertEqual(self.links(page), [(URL, 'z góry')])
            found = page.search_for('z góry')[0]
            rules = self.rules(page)
            self.assertEqual(len(rules), 1)
            self.assertAlmostEqual(rules[0].x0, found.x0, delta=1)
            self.assertAlmostEqual(rules[0].x1, found.x1, delta=1)

    def test_link_on_a_rotated_page_follows_its_words(self):
        path = build(os.path.join(self.folder, 'rotated.pdf'))
        block = pe.render_preview(path, ROTATED_PAGE, [], 200)['blocks'][0]
        text = pdf_ai.block_text(block)
        with pymupdf.open(path) as doc:
            page = doc[ROTATED_PAGE]
            word = next(w for w in page.get_text('words') if w[4] == text.split()[1])
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': pymupdf.Rect(word[:4]), 'uri': URL})
            self.path = os.path.join(self.folder, 'linked.pdf')
            doc.save(self.path)
        block = pe.render_preview(self.path, ROTATED_PAGE, [], 200)['blocks'][0]
        with saved(self.path, [pdf_ai.block_op(ROTATED_PAGE, block, 'Od ' + pdf_ai.block_text(block))]) as doc:
            self.assertEqual(self.links(doc[ROTATED_PAGE]), [(URL, word[4])])

    def test_other_lines_of_the_page_stay(self):
        self.build()
        with self.edit('Od stycznia ' + TEXT) as doc:
            lines = [d for d in doc[0].get_cdrawings() if d['rect'][2] - d['rect'][0] > 400]
        self.assertEqual(len(lines), 1)

    def test_link_disappears_with_its_words(self):
        self.build()
        with self.edit('Czynsz płatny jest na stronie') as doc:
            self.assertEqual((self.links(doc[0]), self.rules(doc[0])), ([], []))
        with self.edit('', runs=[]) as doc:
            self.assertEqual((self.links(doc[0]), self.rules(doc[0])), ([], []))

    def test_small_correction_inside_a_link_keeps_it(self):
        self.build(words='płatny jest')
        with self.edit(TEXT.replace('płatny', 'płatne')) as doc:
            self.assertEqual(self.links(doc[0]), [(URL, 'płatne jest')])

    def test_link_is_split_when_its_words_wrap(self):
        self.build(words='z góry na stronie')
        with self.edit('Bardzo długi początek zdania ' + TEXT, rect=[50, 48, 210, 110], grow=False, align='left') as doc:
            found = self.links(doc[0])
            self.assertEqual({uri for uri, _text in found}, {URL})
            self.assertEqual(' '.join(text for _uri, text in found), 'z góry na stronie')
            self.assertGreater(len(found), 1)

    def test_link_over_other_text_stays_in_place(self):
        self.build()
        with pymupdf.open(self.path) as doc:
            doc[0].insert_link({'kind': pymupdf.LINK_URI, 'from': pymupdf.Rect(40, 40, 460, 130), 'uri': 'https://example.com/karta'})
            doc.saveIncr()
        with self.edit('Nowy ' + TEXT) as doc:
            card = next(link for link in doc[0].get_links() if link['uri'].endswith('karta'))
            self.assertEqual([round(v) for v in card['from']], [40, 40, 460, 130])
            self.assertEqual(len(doc[0].get_links()), 2)

    def test_editing_another_paragraph_changes_nothing(self):
        self.build()
        with self.edit('Drugi akapit po zmianie', index=1) as doc:
            self.assertEqual(self.links(doc[0]), [(URL, 'z góry')])
            self.assertEqual(len(self.rules(doc[0])), 1)

    def test_second_edit_still_knows_the_link(self):
        self.build()
        first = pdf_ai.block_op(0, pe.render_preview(self.path, 0, [], 200)['blocks'][0], 'Zawsze ' + TEXT)
        blocks = pe.render_preview(self.path, 0, [first], 200)['blocks']
        block = next(b for b in blocks if 'Zawsze' in pdf_ai.block_text(b))
        with saved(self.path, [first, pdf_ai.block_op(0, block, 'Prawie zawsze ' + TEXT)]) as doc:
            self.assertEqual(self.links(doc[0]), [(URL, 'z góry')])
            self.assertEqual(len(self.rules(doc[0])), 1)

    def test_paragraphs_changed_together_keep_links(self):
        self.build()
        blocks = pe.render_preview(self.path, 0, [], 200)['blocks']
        ops = [{**pdf_ai.block_op(0, block, 'Nowe ' + pdf_ai.block_text(block)), 'g': 7} for block in blocks]
        with saved(self.path, ops) as doc:
            self.assertEqual(self.links(doc[0]), [(URL, 'z góry')])

    def test_redaction_and_eraser_remove_links(self):
        self.build()
        for op in ({'type': 'redact', 'rect': [45, 45, 400, 65]}, {'type': 'whiteout', 'erase': True, 'rect': [45, 45, 400, 65]}):
            with saved(self.path, [{**op, 'page': 0}]) as doc:
                self.assertEqual(doc[0].get_links(), [])
                objects = ' '.join(doc.xref_object(xref) for xref in range(1, doc.xref_length()))
                self.assertNotIn(URL, objects)

    def test_redaction_after_an_edit_removes_the_moved_link(self):
        self.build()
        block = pe.render_preview(self.path, 0, [], 200)['blocks'][0]
        ops = [pdf_ai.block_op(0, block, 'Od stycznia ' + TEXT), {'type': 'redact', 'page': 0, 'rect': [45, 45, 450, 65]}]
        with saved(self.path, ops) as doc:
            self.assertEqual(doc[0].get_links(), [])
            objects = ' '.join(doc.xref_object(xref) for xref in range(1, doc.xref_length()))
            self.assertNotIn(URL, objects)


if __name__ == '__main__':
    unittest.main()
