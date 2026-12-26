import os
import shutil
import tempfile
import unittest
from unittest import mock

import pymupdf

from app.services import pdf_ai, pdf_order
from app.services import pdf_editor as pe
from tests.fixtures.build_fixtures import build_tagged
from tests.test_pdf_editor import saved

LINES = ('Pierwszy akapit', 'Drugi akapit', 'Trzeci akapit', 'Czwarty akapit')
FONT = pymupdf.Font('helv')


class ReadingOrderTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'page.pdf')

    def build(self, one_object=False, prefix=b''):
        with pymupdf.open() as doc:
            page = doc.new_page(width=400, height=400)
            if one_object:
                page.insert_text((50, 60), LINES, fontsize=12, lineheight=4)
            else:
                for number, line in enumerate(LINES):
                    writer = pymupdf.TextWriter(page.rect)
                    writer.append((50, 60 + number * 50), line, font=FONT, fontsize=12)
                    writer.write_text(page)
            if prefix:
                xrefs = page.get_contents()
                data = b'\n'.join(doc.xref_stream(xref) for xref in xrefs)
                doc.update_stream(xrefs[0], prefix + data + b'\nQ')
                doc.xref_set_key(page.xref, 'Contents', f'{xrefs[0]} 0 R')
            doc.save(self.path)

    def blocks(self, ops=()):
        return pe.render_preview(self.path, 0, list(ops), 200)['blocks']

    def change(self, index, text, ops=(), **extra):
        return {**pdf_ai.block_op(0, self.blocks(ops)[index], text), 'fit': False, **extra}

    def lines(self, page):
        return [line.strip() for line in page.get_text().splitlines() if line.strip()]

    def test_changed_paragraph_keeps_its_place_in_the_text(self):
        for one_object in (False, True):
            self.build(one_object)
            for index in range(4):
                op = self.change(index, 'Nowa treść')
                expected = [*LINES[:index], 'Nowa treść', *LINES[index + 1:]]
                with self.subTest(one_object=one_object, index=index):
                    self.assertEqual([pdf_ai.block_text(b) for b in self.blocks([op])], expected)
                    with saved(self.path, [op]) as doc:
                        self.assertEqual(self.lines(doc[0]), expected)

    def test_words_for_marking_follow_the_same_order(self):
        self.build()
        layout = pe.render_preview(self.path, 0, [self.change(0, 'Nowa treść')], 200)
        self.assertEqual([word[1] for word in layout['words']], sorted(word[1] for word in layout['words']))

    def test_next_changes_and_changes_made_together_keep_the_order(self):
        self.build()
        first = self.change(1, 'Zmiana druga')
        second = self.change(0, 'Zmiana pierwsza', [first])
        third = self.change(1, 'Zmiana druga jeszcze raz', [first, second])
        expected = ['Zmiana pierwsza', 'Zmiana druga jeszcze raz', *LINES[2:]]
        self.assertEqual([pdf_ai.block_text(b) for b in self.blocks([first, second, third])], expected)
        with saved(self.path, [first, second, third]) as doc:
            self.assertEqual(self.lines(doc[0]), expected)
        together = [self.change(index, f'Tekst {index}', g=3) for index in (2, 0, 3, 1)]
        expected = [f'Tekst {index}' for index in range(4)]
        self.assertEqual([pdf_ai.block_text(b) for b in self.blocks(together)], expected)
        with saved(self.path, together) as doc:
            self.assertEqual(self.lines(doc[0]), expected)

    def test_scaled_page_content_keeps_text_where_it_was_written(self):
        self.build(prefix=b'q 0.5 0 0 0.5 20 150 cm\n')
        op = self.change(1, 'Nowa')
        with saved(self.path, [op]) as doc:
            self.assertEqual(self.lines(doc[0]), [LINES[0], 'Nowa', *LINES[2:]])
            self.assertAlmostEqual(doc[0].search_for('Nowa')[0].x0, op['rect'][0], delta=0.5)

    def test_moved_text_that_would_change_the_picture_stays_on_top(self):
        self.build()
        with pymupdf.open(self.path) as doc:
            page = doc[0]
            page.draw_rect((200, 40, 380, 300), color=None, fill=(0.8, 0.8, 0.8))
            doc.saveIncr()
        op = self.change(0, 'Nowa treść')
        op.update(rect=[220, 100, 330, 116], baseline=112)
        with saved(self.path, [op]) as doc:
            pixels = doc[0].get_pixmap(clip=(215, 95, 335, 120), colorspace=pymupdf.csGRAY).samples
        self.assertLess(min(pixels), 90)

    def test_failure_leaves_the_page_as_it_was(self):
        self.build()
        with mock.patch.object(pdf_order, 'cut_points', side_effect=ValueError), saved(self.path, [self.change(0, 'Nowa treść')]) as doc:
            self.assertEqual(sorted(self.lines(doc[0])), sorted(['Nowa treść', *LINES[1:]]))

    def test_tagged_page_keeps_tags_and_order(self):
        path = build_tagged(os.path.join(self.folder, 'tagged.pdf'))
        block = pe.render_preview(path, 0, [], 200)['blocks'][0]
        with saved(path, [pdf_ai.block_op(0, block, 'Zmieniony akapit.')]) as doc:
            self.assertEqual(self.lines(doc[0])[0], 'Zmieniony akapit.')

    def test_text_redacted_after_a_change_is_not_left_in_the_file(self):
        self.build()
        ops = [self.change(0, 'Nowa treść'), {'type': 'redact', 'page': 0, 'rect': [40, 90, 300, 170]}]
        with saved(self.path, ops) as doc:
            self.assertEqual(self.lines(doc[0]), ['Nowa treść', LINES[3]])
            streams = [doc.xref_stream(x) for x in range(1, doc.xref_length()) if doc.xref_is_stream(x)]
        self.assertFalse(any(b'Drugi' in s or b'Trzeci' in s for s in streams if s))


if __name__ == '__main__':
    unittest.main()
