import json
import tempfile
import unittest
from pathlib import Path

from app.services.pages import Block, Cell, Document, DocumentError, DocumentStore, Doubt, Page, Part, Reading, Span, as_dict, from_dict


def example():
    cell = Cell(0, 0, 1, 2, True, [Block('b2', spans=[Span('18 400,00 zł', box=(1, 2, 3, 4), score=0.91, doubt='d1', readings=[Reading('18 400,00 zl', 'ocr', 0.91), Reading('18 400,00 zł', 'model')])])])
    blocks = [
        Block('b0', 'heading', (72, 60, 300, 80), spans=[Span('Umowa ', bold=True), Span('najmu')], level=1, size=16.5),
        Block('b1', 'table', order=1, cells=[cell, Cell(1, 0, blocks=[Block('b3', spans=[Span('a')])]), Cell(1, 1, blocks=[Block('b4', spans=[Span('b')])])]),
    ]
    page = Page(1, 595, 842, blocks=blocks, to_source=(2, 0, 10, 0, 2, 20, 0, 0, 1), parts=[Part((0, 0, 595, 440), (0, 0, 595, 421), [Reading('Umowa najmu', 'model')])])
    return Document([page], 'pl', [Doubt('d1', 'b1', 'digits', (0, 0), 0, [Reading('18 400,00 zł', 'model')])], [{'name': 'note', 'count': 2}], 'umowa.jpg')


class ModelTests(unittest.TestCase):
    def test_a_document_survives_saving_and_reading(self):
        with tempfile.TemporaryDirectory() as folder:
            store = DocumentStore(Path(folder, 'made'))
            store.save(example())
            self.assertEqual(store.load(), example())

    def test_only_values_that_say_something_are_saved(self):
        content = as_dict(example())
        self.assertEqual(content['version'], 1)
        self.assertEqual(content['pages'][0]['blocks'][0]['spans'], [{'text': 'Umowa ', 'bold': True}, {'text': 'najmu'}])

    def test_unknown_fields_are_skipped_and_newer_files_refused(self):
        content = {**as_dict(example()), 'colour': 'red'}
        self.assertEqual(from_dict(json.loads(json.dumps(content))), example())
        for wrong, code in (({'version': 99}, 'err_document_newer'), ({}, 'err_document_damaged'), ([], 'err_document_damaged'), ({'version': 1, 'pages': [{}]}, 'err_document_damaged'), ({'version': 1, 'pages': [3]}, 'err_document_damaged')):
            with self.assertRaises(DocumentError) as caught:
                from_dict(wrong)
            self.assertEqual(caught.exception.code, code)

    def test_text_rows_and_shape(self):
        document = example()
        heading, table = document.pages[0].blocks
        self.assertEqual((heading.text, table.text, table.shape), ('Umowa najmu', '18 400,00 zł\na\tb', (2, 2)))
        self.assertEqual([block.id for _, block in document.blocks(nested=True)], ['b0', 'b1', 'b2', 'b3', 'b4'])
        self.assertEqual(document.find('b3')[1].text, 'a')
        self.assertIsNone(document.find('b9'))

    def test_a_place_on_the_page_is_found_on_the_source_picture(self):
        self.assertEqual(example().pages[0].source_points((0, 0, 100, 50)), (10, 20, 210, 20, 210, 120, 10, 120))

    def test_pictures_stay_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            store = DocumentStore(folder)
            store.add_picture('p1-b2.png', b'abc')
            self.assertEqual((store.picture('p1-b2.png'), store.picture('p1-b3.png')), (b'abc', b''))
            for name in ('../secret.png', 'C:/a.png', '', 'a.exe'):
                with self.assertRaises(DocumentError):
                    store.picture(name)


if __name__ == '__main__':
    unittest.main()
