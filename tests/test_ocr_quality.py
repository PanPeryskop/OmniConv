import tempfile
import unittest
from pathlib import Path

from tests.ocr_samples import hard, measure, pages, pictures, readers
from tests.ocr_samples.measure import Found


class SampleTests(unittest.TestCase):
    def test_every_page_has_all_its_text_drawn(self):
        self.assertGreaterEqual(len(pages.names()), 24)
        for name in pages.names():
            sample = pages.sample(name)
            drawn = measure.words(measure.tidy(sample.document[0].get_text()))
            wanted = measure.words(measure.whole_text(sample.blocks))
            self.assertEqual(measure.missing(wanted, drawn), 0, name)
            self.assertEqual(sample.document.page_count, 1)
            lowest = max(block[3] for block in sample.document[0].get_text('blocks'))
            self.assertLess(lowest, pages.HEIGHT, name)

    def test_every_hard_page_has_all_its_text_drawn(self):
        for name in hard.names():
            sample = hard.sample(name)
            if name.startswith('formulas'):
                continue
            drawn = measure.words(measure.tidy(sample.document[0].get_text()))
            self.assertEqual(measure.missing(measure.words(measure.whole_text(sample.blocks)), drawn), 0, name)

    def test_three_versions_of_the_picture_are_repeatable(self):
        page = pages.sample('report-pl').document[0]
        with tempfile.TemporaryDirectory() as folder:
            for variant in pictures.VARIANTS:
                files = [Path(folder, f'{variant}-{number}.jpg') for number in range(2)]
                for file in files:
                    pictures.write(page, variant, file, 5)
                self.assertEqual(files[0].read_bytes(), files[1].read_bytes(), variant)


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self.truth = pages.sample('report-en').blocks

    def found(self):
        return [Found(block.kind, block.text, block.level, block.cells) for block in self.truth]

    def test_a_perfect_result_has_no_mistakes(self):
        values = measure.summary([{**measure.compare(self.truth, self.found()), 'lost_lines': 0, 'seconds': 1}])
        self.assertEqual((values['character_error'], values['lost_words'], values['wrong_numbers_per_1000']), (0, 0, 0))
        self.assertEqual({values[name] for name in ('order', 'headings', 'list_items', 'table_shapes', 'exact_cells')}, {100})

    def test_mixed_columns_lower_the_order(self):
        found = self.found()
        found[2:9] = reversed(found[2:9])
        result = measure.compare(self.truth, found)
        self.assertEqual(result['lost_words'], 0)
        self.assertLess(result['pairs_in_order'], result['pairs'])

    def test_a_wrong_digit_and_a_wrong_cell_are_counted(self):
        found = self.found()
        table = next(block for block in found if block.kind == 'table')
        table.cells = [(*cell[:4], '4.7') if cell[4] == '4.1' else cell for cell in table.cells]
        result = measure.compare(self.truth, found)
        self.assertEqual((result['lost_numbers'], result['cells'] - result['exact_cells'], result['table_shapes']), (1, 1, 1))

    def test_a_table_without_merged_cells_has_a_wrong_shape(self):
        found = self.found()
        table = next(block for block in found if block.kind == 'table')
        table.cells = [(row, column, 1, 1, text) for row, column, _, _, text in table.cells]
        self.assertEqual(measure.compare(self.truth, found)['table_shapes'], 0)

    def test_plain_paragraphs_are_not_headings(self):
        found = [Found('paragraph', measure.whole_text([block])) for block in self.truth]
        values = measure.summary([measure.compare(self.truth, found)])
        self.assertEqual((values['headings'], values['table_shapes'], values['character_error']), (0, 0, 0))

    def test_a_line_that_disappeared_is_reported(self):
        self.assertEqual(measure.lost_lines(['Old mill 7.6', 'Nowhere to be seen'], self.found()), ['Nowhere to be seen'])

    def test_a_drop_is_reported_as_worse(self):
        before = {'clean': {'character_error': 1.0, 'order': 99.0}}
        self.assertEqual(measure.worse(before, {'clean': {'character_error': 1.4, 'order': 98.6}}), [])
        self.assertEqual([item[1] for item in measure.worse(before, {'clean': {'character_error': 1.6, 'order': 98.0}})], ['character_error', 'order'])


class ReaderTests(unittest.TestCase):
    def test_word_file_is_read_with_headings_lists_tables_and_footer(self):
        from docx import Document
        document = Document()
        document.add_heading('Results', 2)
        document.add_paragraph('First', style='List Number')
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = 'Wide'
        table.cell(1, 0).text, table.cell(1, 1).text = 'a', 'b'
        document.sections[0].footer.paragraphs[0].text = '27'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'made.docx')
            document.save(path)
            found = readers.read_docx(path)
        self.assertEqual([block.kind for block in found], ['heading', 'list_item', 'table', 'paragraph'])
        self.assertEqual([(cell[:4], cell[4]) for cell in found[2].cells], [((0, 0, 1, 2), 'Wide'), ((1, 0, 1, 1), 'a'), ((1, 1, 1, 1), 'b')])
        self.assertEqual((found[0].level, found[3].text), (2, '27'))


if __name__ == '__main__':
    unittest.main()
