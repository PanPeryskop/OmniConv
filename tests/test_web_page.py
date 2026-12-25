import base64
import http.server
import io
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pymupdf
from docx import Document
from PIL import Image

from app.services.document import DocumentConverter
from app.services.web import browser, page_copy
from app.utils.exceptions import ConversionError


def picture():
    data = io.BytesIO()
    Image.new('RGB', (60, 40), (200, 60, 60)).save(data, 'PNG')
    return f'data:image/png;base64,{base64.b64encode(data.getvalue()).decode()}'


def page(address):
    return f'''<!DOCTYPE html><html lang="pl"><head><meta charset="windows-1250"><title>Łodzie</title><base href="{address}/"><link rel="stylesheet" href="{address}/a.css">
    <meta http-equiv="refresh" content="0;url={address}/refresh"><script src="{address}/s.js"></script>
    <style>@import "{address}/i.css"; h1 {{ color: red; background: URL( '{address}/b.png' ) }} p > b {{ color: blue }} .x {{ background: u\\72l({address}/e.png) }}</style></head>
    <body onload="fetch('{address}/load')"><noscript>WLACZ SKRYPTY</noscript><h1>Żółta łódź<a href="#x">¶</a></h1>
    <p>Tekst z <a href="https://example.com/x">linkiem</a>, <a href="file://127.0.0.1/c/x">plikiem</a> i <a href="javascript:alert(1)">skryptem</a>.</p>
    <img src="{picture()}" alt="figura"><img src="{address}/p.png" alt="opis obrazu"><img src="file:///C:/x.png"><iframe src="{address}/f"></iframe><object data="{address}/o"></object>
    <svg width="9" height="9"><image href="{address}/v.png"/></svg><div class="x" style="background: url({address}/d.png)">tło</div><p style="display: none">UKRYTE</p>
    <details><summary>Więcej</summary>Szczegóły</details><script>document.body.append('SKRYPT')</script>
    <table><tr><th>Nazwa</th><th>Kwota</th></tr><tr><td>Łódź</td><td>1,50</td></tr></table></body></html>'''.encode('cp1250', 'xmlcharrefreplace')


class Trap(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args):
        return


class WebPageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Trap)
        self.server.asked = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.source = self.folder / 'strona.html'
        self.source.write_bytes(page(f'http://127.0.0.1:{self.server.server_port}'))

    def change(self, output, source=None):
        converter = DocumentConverter()
        made = converter.convert(str(source or self.source), str(self.folder / f'wynik.{output}'), output, {})
        return Path(made), {note['code']: note['count'] for note in converter.notes}

    def test_text_outputs_keep_content_and_leave_the_rest(self):
        text, notes = self.change('txt')
        words = text.read_text('utf-8')
        for wanted in ('Żółta łódź\n', 'Tekst z linkiem, plikiem i skryptem.', 'opis obrazu', 'Więcej\n', 'Szczegóły', 'Łódź\t1,50'):
            self.assertIn(wanted, words)
        for unwanted in ('UKRYTE', 'SKRYPT', 'WLACZ', '¶'):
            self.assertNotIn(unwanted, words)
        self.assertEqual(notes, {'note_page_files': 3})
        marked = self.change('md')[0].read_text('utf-8')
        self.assertIn('# Żółta łódź\n', marked)
        self.assertIn('[linkiem](https://example.com/x), plikiem i skryptem.', marked)
        self.assertIn('| Łódź | 1,50 |', marked)

    def test_an_empty_tag_takes_only_itself_away(self):
        picture = 'data:image/png;base64,' + base64.b64encode(b'x').decode()
        for tag in ('<embed src="a.swf">', '<source srcset="a.webp">', '<track src="a.vtt">'):
            with self.subTest(tag=tag):
                page = page_copy.load_text(f'<body><p>first</p><div>{tag}<img src="{picture}" alt="x"></div><p>last</p></body>')
                self.assertIn('last', page.body)
                self.assertIn(picture, page.whole)
                self.assertNotIn(tag[1:6], page.whole)

    def test_word_and_book_have_the_picture(self):
        document = Document(self.change('docx')[0])
        self.assertEqual((len(document.inline_shapes), document.tables[0].cell(1, 0).text), (1, 'Łódź'))
        with zipfile.ZipFile(self.change('epub')[0]) as book:
            self.assertTrue(any(name.endswith('.png') for name in book.namelist()))
            self.assertIn('Żółta łódź', b''.join(book.read(name) for name in book.namelist() if name.endswith('.opf')).decode())

    def test_the_copy_for_the_browser_has_no_way_out(self):
        whole = page_copy.load(self.source).whole
        self.assertNotIn('127.0.0.1', whole)
        for unwanted in ('<script', 'onload', 'javascript:', 'file:', '<iframe', '<base', 'refresh'):
            self.assertNotIn(unwanted, whole)
        self.assertIn("default-src 'none'", whole)
        self.assertIn('p > b { color: blue }', whole)

    def test_simple_print_without_a_browser(self):
        with mock.patch.object(browser, 'browser_path', return_value=None):
            made, notes = self.change('pdf')
        with pymupdf.open(made) as doc:
            self.assertIn('Żółta łódź', doc[0].get_text())
        self.assertIn('note_page_layout', notes)

    @unittest.skipUnless(browser.browser_path(), 'needs Chrome or Edge')
    def test_the_browser_prints_and_asks_nobody(self):
        with mock.patch.object(page_copy, 'HEAD', '<meta charset="utf-8">'), mock.patch.object(page_copy, 'quieted', side_effect=lambda soup: soup):
            browser.print_page(page_copy.load(self.source).whole, str(self.folder / 'raw.pdf'))
        made, notes = self.change('pdf')
        with pymupdf.open(made) as doc:
            self.assertIn('Żółta łódź', doc[0].get_text())
            self.assertEqual((round(doc[0].rect.width), round(doc[0].rect.height)), (595, 842))
        self.assertNotIn('note_page_layout', notes)
        self.assertEqual(self.server.asked, [])

    def test_a_page_made_by_scripts_says_so(self):
        for content, code in ((b'<html><body><div id="app"></div><script>go()</script></body></html>', 'err_page_scripts'), (b'<html></html>', 'err_document_empty')):
            source = self.folder / 'pusta.html'
            source.write_bytes(content)
            with self.subTest(code=code), self.assertRaises(ConversionError) as caught:
                self.change('pdf', source)
            self.assertEqual(caught.exception.code, code)

    def test_a_stopped_print_leaves_nothing(self):
        converter = DocumentConverter()
        with mock.patch.object(browser, 'print_page', return_value=None):
            self.assertIsNone(converter.convert(str(self.source), str(self.folder / 'stop.pdf'), 'pdf', {}))
        self.assertFalse((self.folder / 'stop.pdf').exists())


if __name__ == '__main__':
    unittest.main()
