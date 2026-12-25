import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from docx import Document
from PIL import Image

from app.services.document import DocumentConverter
from app.services.web import browser
from app.utils.exceptions import CodedError


def picture():
    data = io.BytesIO()
    Image.new('RGB', (60, 40), (200, 60, 60)).save(data, 'PNG')
    return base64.b64encode(data.getvalue()).decode()


def code(source, *outputs):
    return {'cell_type': 'code', 'execution_count': 1, 'source': source, 'outputs': list(outputs)}


def result(**data):
    return {'output_type': 'execute_result', 'data': {key.replace('__', '/').replace('_', '+' if 'svg' in key else '_'): value for key, value in data.items()}}


CELLS = [
    {'cell_type': 'markdown', 'source': ['# Zażółć\n', '\n', 'Wzór $a_1 + b_1$, cena 5$ i 10$. <script>alert(1)</script>']},
    {'cell_type': 'markdown', 'source': '![z](attachment:z.png)', 'attachments': {'z.png': {'image/png': picture()}}},
    code('%matplotlib inline\n!pip install x\nx = "ą"\nprint(x)', {'output_type': 'stream', 'text': ['10%\r100%\n', '\x1b[31mczerwony\x1b[0m\n']}),
    code('await wynik()', result(text__html='<table><tr><th>kwota</th></tr><tr><td>1.5</td></tr></table><script>x()</script><img src="http://127.0.0.1:9/a.png">', text__plain='tekst zamiast tabeli')),
    code('wykres', result(image__png=picture(), text__plain='<Figure>')),
    code('1/0', {'output_type': 'error', 'ename': 'E', 'evalue': 'x', 'traceback': ['\x1b[0;31mZeroDivisionError\x1b[0m: zero']}),
    code('plotly', {'output_type': 'display_data', 'data': {'application/vnd.plotly.v1+json': {}, 'text/html': '<div id="p"></div><script>d()</script>'}}),
]


class NotebookTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def notebook(self, cells=CELLS, **more):
        path = self.folder / 'zeszyt.ipynb'
        path.write_text(json.dumps({'nbformat': 4, 'metadata': {}, 'cells': cells, **more}), encoding='utf-8')
        return path

    def change(self, output, path=None, browser_path=None):
        converter = DocumentConverter()
        with mock.patch.object(browser, 'browser_path', return_value=browser_path):
            made = converter.convert(str(path or self.notebook()), str(self.folder / f'wynik.{output}'), output, {})
        return Path(made), {note['code']: note['count'] for note in converter.notes}

    def test_markdown_has_code_results_and_pictures(self):
        made, notes = self.change('md')
        text = made.read_text('utf-8')
        for wanted in ('![z](data:image/png;base64,', '```python\n%matplotlib', '```text\n100%\nczerwony\n```', '| kwota |', '```text\nZeroDivisionError: zero\n```', '![](data:image/png'):
            self.assertIn(wanted, text)
        self.assertNotIn('tekst zamiast tabeli', text)
        self.assertEqual(notes, {'note_widgets': 1})

    def test_python_file_can_be_run(self):
        text = self.change('py')[0].read_text('utf-8')
        compile(text.replace('await ', ''), 'made', 'exec')
        for wanted in ('# %% [markdown]\n# # Zażółć\n#\n# Wzór', '# %%\n# %matplotlib inline\n# !pip install x\nx = "ą"', '# %%\nawait wynik()'):
            self.assertIn(wanted, text)

    def test_web_page_is_quiet_and_complete(self):
        made, notes = self.change('html')
        page = made.read_text('utf-8')
        for unwanted in ('<script', '127.0.0.1', 'alert('):
            self.assertNotIn(unwanted, page)
        for wanted in ('<h1>Zażółć</h1>', '$a_1 + b_1$', 'czerwony', '<td>1.5</td>', "default-src 'none'"):
            self.assertIn(wanted, page)
        self.assertEqual(notes, {'note_widgets': 1, 'note_page_files': 1, 'note_formulas_text': 1})

    def test_simple_pdf_and_word_file(self):
        with pymupdf.open(self.change('pdf')[0]) as doc:
            text = ''.join(page.get_text() for page in doc)
            self.assertIn('$a_1 + b_1$', text)
            self.assertEqual(sum(len(page.get_image_info()) for page in doc), 2)
        self.assertEqual(len(Document(self.change('docx')[0]).inline_shapes), 2)

    @unittest.skipUnless(browser.browser_path(), 'needs Chrome or Edge')
    def test_formulas_are_drawn_and_prices_stay(self):
        path = browser.browser_path()
        made, notes = self.change('html', browser_path=path)
        page = made.read_text('utf-8')
        self.assertEqual(page.count('<mjx-container'), 1)
        self.assertIn('cena 5$ i 10$.', page)
        self.assertNotIn('<script', page)
        self.assertNotIn('note_formulas_text', notes)
        with pymupdf.open(self.change('pdf', browser_path=path)[0]) as doc:
            self.assertIn('Zażółć', doc[0].get_text())

    def test_older_notebooks_other_languages_and_damage(self):
        old = self.notebook(worksheets=[{'cells': [{'cell_type': 'heading', 'level': 2, 'source': 'Stary'}, {'cell_type': 'code', 'input': 'print 1', 'prompt_number': 3, 'outputs': [{'output_type': 'pyout', 'text': ['wynik']}]}]}], cells=None)
        self.assertEqual(self.change('md', old)[0].read_text('utf-8'), '## Stary\n\n```python\nprint 1\n```\n\n```text\nwynik\n```\n')
        for data, output, code_name in (
            (json.dumps({'cells': CELLS[2:3], 'metadata': {'language_info': {'name': 'R'}}}), 'py', 'err_notebook_language'), ('{"cells": 5', 'pdf', 'err_notebook_damaged'), ('[]', 'pdf', 'err_notebook_damaged'),
        ):
            path = self.folder / 'inny.ipynb'
            path.write_text(data, encoding='utf-8')
            with self.subTest(code=code_name), self.assertRaises(CodedError) as caught:
                self.change(output, path)
            self.assertEqual(caught.exception.code, code_name)


if __name__ == '__main__':
    unittest.main()
