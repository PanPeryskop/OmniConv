import os
import shutil
import tempfile
import unittest

import pymupdf

from app.services import pdf_ai
from app.services import pdf_editor as pe
from tests.fixtures.build_fixtures import png_bytes

FONT = pymupdf.Font('helv')
LONG = 'Krzesło biurowe z regulowanym oparciem i podłokietnikami'
SENTENCE = 'Ten akapit jest dłuższy niż poprzedni i potrzebuje więcej miejsca. '


class CollisionTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, 'page.pdf')

    def build(self, texts, draw=lambda page: None):
        with pymupdf.open() as doc:
            page = doc.new_page(width=500, height=400)
            draw(page)
            writer = pymupdf.TextWriter(page.rect)
            for point, text in texts:
                writer.append(point, text, font=FONT, fontsize=11)
            writer.write_text(page)
            doc.save(self.path)

    def change(self, old, new, **extra):
        block = next(b for b in pe.render_preview(self.path, 0, [], 200)['blocks'] if pdf_ai.block_text(b).startswith(old))
        return self.after([{**pdf_ai.block_op(0, block, new), 'fit': False, **extra}])

    def after(self, ops):
        return pe.render_preview(self.path, 0, ops, 200)

    def new_text(self, x, y, text, **extra):
        run = {'t': text, 's': 11, 'c': '#000000', 'k': 'sans', 'f': 0}
        return self.after([{'type': 'text', 'page': 0, 'remove': [], 'rect': [x, y - 10, x + 66, y + 3], 'baseline': y, 'lh': 1.2, 'align': 'left', 'family': 'sans', 'grow': True, 'runs': [run], **extra}])

    def kinds(self, layout, index=0):
        return {hit['kind'] for hit in layout['collisions'].get(str(index), [])}

    def grid(self, height):
        def draw(page):
            for x in (50, 200, 260, 330):
                page.draw_line((x, 40), (x, 40 + 2 * height))
            for row in range(3):
                page.draw_line((50, 40 + row * height), (330, 40 + row * height))
        return draw

    def row(self, y, *cells):
        return [((x, y), cell) for x, cell in zip((55, 205, 265), cells)]

    def test_letters_stay_readable_when_there_is_free_room_below(self):
        self.build([((50, 60), 'Krótki wiersz'), ((50, 300), 'Stopka strony')])
        free = self.change('Krótki', SENTENCE * 3, fit=0.9)
        self.assertEqual((free['shrunk'], free['collisions']), ({'0': 0.9}, {}))
        self.assertLess(self.change('Krótki', SENTENCE * 3, fit=True)['shrunk']['0'], 0.6)
        self.assertEqual(self.change('Krótki', 'Inny wiersz', fit=0.9)['shrunk'], {})

    def test_letters_shrink_as_before_when_text_is_right_below(self):
        self.build([((50, 60), 'Krótki wiersz'), ((50, 74), 'Dwa'), ((50, 100), 'Następny akapit, który zaczyna się zaraz pod spodem')])
        crowded = self.change('Krótki', SENTENCE * 2, fit=0.9)
        self.assertEqual(crowded['shrunk'], self.change('Krótki', SENTENCE * 2, fit=True)['shrunk'])
        self.assertLess(crowded['shrunk']['0'], 0.9)

    def test_long_cell_wraps_inside_its_cell(self):
        for height, expected in ((60, set()), (18, {'line', 'text'})):
            self.build([*self.row(53, 'Krzesło', '4', '250,00'), *self.row(53 + height, 'Biurko', '1', '899,00')], self.grid(height))
            layout = self.change('Krzesło', LONG)
            words = [w for w in layout['words'] if w[0] < 200]
            with self.subTest(height=height):
                self.assertTrue(all(w[2] < 199 for w in words))
                self.assertEqual(self.kinds(layout), expected)
                self.assertEqual(bool(layout['overflow']), bool(expected))

    def test_cells_changed_together_wrap_inside_their_cells(self):
        self.build([*self.row(53, 'Krzesło', '4', '250,00'), *self.row(113, 'Biurko', '1', '899,00')], self.grid(60))
        blocks = pe.render_preview(self.path, 0, [], 200)['blocks']
        layout = self.after([{**pdf_ai.block_op(0, block, LONG if index == 0 else 'xx'), 'fit': False, 'g': 5} for index, block in enumerate(blocks)])
        self.assertTrue(all(w[2] < 199 for w in layout['words'] if w[0] < 200))
        self.assertEqual(layout['collisions'], {})

    def test_cell_without_lines_stops_before_its_neighbour(self):
        self.build([*self.row(53, 'Krzesło', '4', '250,00'), *self.row(113, 'Biurko', '1', '899,00')])
        layout = self.change('Krzesło', LONG)
        self.assertTrue(all(w[2] < 205 for w in layout['words'] if w[0] < 204))
        self.assertEqual(layout['collisions'], {})

    def test_text_grows_to_the_margin_when_nothing_is_beside_it(self):
        self.build([((50, 60), 'Tytuł'), ((50, 100), 'Niżej')])
        layout = self.change('Tytuł', LONG)
        self.assertEqual(len([b for b in layout['blocks'] if len(b['lines']) == 1]), 2)

    def test_empty_space_raises_no_alarm(self):
        self.build([((50, 60), 'Tytuł')])
        layout = self.new_text(50, 150, SENTENCE * 3)
        self.assertGreater(len(layout['blocks'][-1]['lines']), 2)
        self.assertEqual((layout['overflow'], layout['collisions']), ({}, {}))

    def test_text_below_is_named(self):
        self.build([((50, 60), 'Pierwszy akapit'), ((50, 88), 'Drugi akapit umowy')])
        layout = self.change('Pierwszy', SENTENCE * 3)
        self.assertIn('0', layout['overflow'])
        self.assertEqual([(hit['kind'], hit['text']) for hit in layout['collisions']['0']], [('text', 'Drugi akapit umowy')])

    def test_image_line_and_page_edge_are_named(self):
        def draw(page):
            page.insert_image((50, 80, 150, 140), stream=png_bytes())
            page.draw_line((50, 230), (400, 230))
        self.build([((50, 60), 'Pierwszy'), ((50, 220), 'Drugi'), ((50, 385), 'Trzeci')], draw)
        for old, kind in (('Pierwszy', 'image'), ('Drugi', 'line'), ('Trzeci', 'page')):
            with self.subTest(old=old):
                self.assertEqual(self.kinds(self.change(old, SENTENCE * 3)), {kind})

    def test_text_put_on_an_image_on_purpose_is_fine(self):
        self.build([((50, 380), 'Podpis')], lambda page: page.insert_image((40, 40, 460, 300), stream=png_bytes()))
        layout = self.new_text(60, 80, SENTENCE * 3)
        self.assertEqual((layout['overflow'], layout['collisions']), ({}, {}))

    def test_underline_of_the_changed_text_is_not_an_obstacle(self):
        end = 50 + FONT.text_length('Tytuł', fontsize=11)
        self.build([((50, 60), 'Tytuł')], lambda page: page.draw_line((50, 61.5), (end, 61.5)))
        layout = self.change('Tytuł', 'Tytuł ' + SENTENCE * 3)
        self.assertEqual(layout['collisions'], {})

    def test_replaced_text_no_longer_collides(self):
        self.build([((50, 60), 'Pierwszy akapit'), ((50, 88), 'Drugi akapit umowy')])
        block = pe.render_preview(self.path, 0, [], 200)['blocks'][0]
        first = {**pdf_ai.block_op(0, block, SENTENCE * 3), 'fit': False}
        grown = next(b for b in self.after([first])['blocks'] if 'dłuższy' in pdf_ai.block_text(b))
        layout = self.after([first, {**pdf_ai.block_op(0, grown, 'Krótko'), 'fit': False}])
        self.assertEqual(layout['collisions'], {})


if __name__ == '__main__':
    unittest.main()
