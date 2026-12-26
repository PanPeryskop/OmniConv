import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup

from app.services.markdown_doc import PARSER
from app.services.office import OfficeError
from app.services.translation import epub_file, html_file, markdown_file, srt_file
from app.services.translation.tagged import core, plain
from app.utils.exceptions import CodedError
from tests.fakes.translation_files import book_file
from tests.translation_case import broken, lost, upper

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = '''---
title: Nie ruszaj
---
# Umowa *najmu* lokalu

Najemca zapłaci **1 250,50 zł** do dnia
_10 stycznia_, zgodnie z [regulaminem **budynku**](https://example.com/a_b "Tytuł") i kodem `x = 1`.\x20\x20
Druga linia \\*bez gwiazdek\\* i wzór $a_1 + b$ oraz <https://x.pl>.

> Cytat pierwszy
> w dwóch liniach\\
> i trzecia

- [ ] zadanie pierwsze
- punkt **drugi**
  ciąg dalszy, naciśnij <kbd>Ctrl</kbd>

| Pozycja | Kwota **brutto** |
|---|---|
| Czynsz a\\|b | 100 zł |

![Plan mieszkania](plan.png)

```python
print("nie ruszaj")
```

<div class="a"><p>Tekst <b>ważny</b> w ramce</p></div>

Zobacz [regulamin][r] i [r]. Przypis[^1]. Znak 5 < 6 & 7 oraz a <b>grubo</b> b***razem***.

[r]: https://example.com
[^1]: Treść przypisu tutaj.
'''
PAGE = '''<!DOCTYPE html>
<html lang="pl">
<head><meta charset="utf-8"><title>Umowa najmu</title><meta name="description" content="Opis strony"><style>p { color: red }</style><script>var tekst = "nie ruszaj";</script></head>
<body>
<!-- komentarz zostaje -->
<h1 title='Podpowiedź "ważna"'>Umowa <em>najmu</em></h1>
<p>Najemca zapłaci <b>1&nbsp;250,50 zł</b> zgodnie z
   <a href="/r?a=1&amp;b=2">regulaminem <i>budynku</i></a><br>Druga linia &amp; koniec, kod <code>x = 1</code>.</p>
<ul><li>Pierwszy<li>Drugi <span class=x>ważny</span></ul>
<img src="a.png" alt="Plan &quot;mieszkania&quot;"><pre>nie ruszaj</pre><p translate="no">Nazwa własna</p>
<div>Tekst luźny <p>w środku</p> i po nim</div><input placeholder="Wpisz imię"><select><option>Wybór</option></select>
</body></html>
'''
SUBTITLES = '''1\r
00:00:01,000 --> 00:00:03,500\r
<i>Dzień dobry państwu,</i>\r
witam na wykładzie.\r
\r
2\r
00:00:04,000 --> 00:00:06,000 X1:10\r
- Kto tam?\r
- To ja.\r
\r
3\r
00:00:07,000 --> 00:00:08,000\r
{\\an8}Koniec 5\r
'''


class TextCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def changed(self, module, name, data, change, marked=(), **options):
        source, target = self.folder / name, self.folder / f'out_{name}'
        source.write_bytes(data if isinstance(data, bytes) else data.encode())
        before = source.read_bytes()
        content = module.extract(str(source))
        for number, segment in enumerate(content.segments):
            head, middle, tail = core(segment.source)
            segment.target, segment.marked = head + change(middle) + tail, number in marked
        module.apply(str(source), content.segments, str(target), {'target': 'en', **options})
        self.assertEqual(source.read_bytes(), before)
        return target.read_bytes(), content


class MarkdownTest(TextCase):
    def make(self, change, data=MARKDOWN, **values):
        made, content = self.changed(markdown_file, 'a.md', data, change, **values)
        return made.decode(), content

    def test_the_same_text_gives_the_same_bytes(self):
        for data in (MARKDOWN, MARKDOWN.replace('\n', '\r\n'), '\ufeff' + MARKDOWN):
            made, content = self.make(lambda text: text, data)
            self.assertEqual(made, data)
            self.assertEqual(content.notes, [])
            self.assertEqual(len(content.segments), 13)

    def test_only_words_change(self):
        for data in (MARKDOWN, MARKDOWN.replace('\n', '\r\n')):
            made, _content = self.make(upper, data)
            shown = [re.sub(r'\s+', ' ', PARSER.render(text.replace('\r\n', '\n'))) for text in (data, made)]
            self.assertEqual(shown[0].casefold(), shown[1].casefold())
            for kept in ('title: Nie ruszaj', '`x = 1`', '$a_1 + b$', '<https://x.pl>', 'print("nie ruszaj")', '(https://example.com/a_b "Tytuł")', '[r]: https://example.com', '<kbd>Ctrl</kbd>', '(plan.png)'):
                self.assertIn(kept, made)
            self.assertIn('ZAPŁACI **1 250,50 ZŁ** DO', made)

    def test_words_with_special_signs_stay_words(self):
        made, _content = self.make(lambda text: '1. a*b_c_ [x](y) <b> & &amp; # | `z`', 'Zwykły tekst.\n')
        self.assertEqual(BeautifulSoup(PARSER.render(made), 'html.parser').get_text().strip(), '1. a*b_c_ [x](y) <b> & &amp; # | `z`')
        self.assertNotIn('<ol', PARSER.render(made))
        for start in ('- a', '+ a', '# a', '> a', '12) a', '=== ', '~~~ a'):
            made, _content = self.make(lambda text, start=start: start, 'Zwykły tekst.\n')
            self.assertEqual(BeautifulSoup(PARSER.render(made), 'html.parser').p.get_text(), start.strip(), made)

    def test_links_and_codes_are_never_lost(self):
        for change in (lost, broken):
            made, _content = self.make(change)
            for kept in ('`x = 1`', '$a_1 + b$', '(https://example.com/a_b "Tytuł")', '(plan.png)', '[^1].', '[^1]:', '<kbd>Ctrl</kbd>'):
                self.assertIn(kept, made)

    def test_an_unchecked_text_is_marked(self):
        made, _content = self.make(upper, marked=(0, 3))
        self.assertIn('# <mark>UMOWA *NAJMU* LOKALU</mark>', made)
        self.assertIn('- [ ] <mark>ZADANIE PIERWSZE</mark>', made)

    def test_the_readme_is_written_back_without_a_change(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        found, skipped = markdown_file.pieces(text)
        self.assertEqual(skipped, 0)
        out, at = [], 0
        for piece in found:
            out += [text[at:piece.start], piece.write(piece.coded, piece.coded.source)]
            at = piece.end
        self.assertEqual(*(re.sub(r'\s+', ' ', PARSER.render(value)) for value in (text, ''.join([*out, text[at:]]))))


class HtmlTest(TextCase):
    def make(self, change, data=PAGE, **values):
        made, content = self.changed(html_file, 'a.html', data, change, **values)
        return made, content

    def test_the_same_text_changes_only_the_language(self):
        made, _content = self.make(lambda text: text)
        self.assertEqual(made.decode(), PAGE.replace('lang="pl"', 'lang="en"'))

    def test_only_words_change(self):
        made, content = self.make(upper)
        first, second = (BeautifulSoup(text, 'html.parser') for text in (PAGE, made.decode()))
        self.assertEqual([(node.name, node.get('href'), node.get('class')) for node in first.find_all(True)], [(node.name, node.get('href'), node.get('class')) for node in second.find_all(True)])
        words = ' '.join(second.get_text(' ').split())
        for shown in ('UMOWA NAJMU', 'NAJEMCA ZAPŁACI', 'DRUGA LINIA & KONIEC', 'TEKST LUŹNY', 'W ŚRODKU', 'I PO NIM', 'WYBÓR'):
            self.assertIn(shown, words)
        for kept in ('komentarz zostaje', 'var tekst = "nie ruszaj"', 'p { color: red }', '<code>x = 1</code>', '<pre>nie ruszaj</pre>', 'Nazwa własna'):
            self.assertIn(kept, made.decode())
        self.assertEqual((second.img['alt'], second.input['placeholder'], second.h1['title'], second.find('meta', {'name': 'description'})['content']), ('PLAN "MIESZKANIA"', 'WPISZ IMIĘ', 'PODPOWIEDŹ "WAŻNA"', 'OPIS STRONY'))
        self.assertIn('<1>1\u00a0250,50 zł</1>', content.segments[2].source)

    def test_a_translation_cannot_add_code_to_the_page(self):
        made, _content = self.make(lambda text: '<script>alert(1)</script>" onload="x')
        self.assertEqual(len(BeautifulSoup(made, 'html.parser').find_all('script')), 1)
        self.assertIsNone(BeautifulSoup(made, 'html.parser').img.get('onload'))

    def test_the_encoding_of_the_page_stays(self):
        data = PAGE.replace('utf-8', 'iso-8859-2').encode('iso-8859-2')
        made, _content = self.make(lambda text: f'{upper(text)} €', data)
        self.assertIn('NAJEMCA ZAPŁACI', made.decode('iso-8859-2'))
        self.assertIn(b'&#8364;', made)

    def test_an_unchecked_text_is_marked(self):
        made, _content = self.make(upper, marked=range(100))
        text = made.decode()
        self.assertIn('<title>UMOWA NAJMU</title>', text)
        self.assertIn('<mark>UMOWA <em>NAJMU</em></mark>', text)

    def test_damaged_pages_do_not_stop_the_work(self):
        for data in ('<p>Tekst <b>bez końca', '<p>a < b i <code>kod bez końca oraz tekst</p>', '</b></p>Tekst<!-- bez końca', '<p title="bez końca>Tekst</p>', '<a href=x><div>Tekst</div></a>'):
            with self.subTest(data=data):
                made, content = self.make(lambda text: text, data)
                self.assertEqual(made.decode(), data)
                self.assertTrue(content.segments or 'title' in data)

    def test_a_long_page_is_quick(self):
        import time
        start = time.time()
        for data in ('<b>' * 100_000, '<!--' * 100_000, '<a "' * 20_000, '<code>a' * 50_000, '<p>Tekst <b>ważny</b></p>' * 20_000):
            html_file.blocks(data)
        self.assertLess(time.time() - start, 10)

    def test_a_large_picture_inside_the_page_is_not_text(self):
        picture = '<img alt="kot" src="data:image/png;base64,' + 'iVBORw0K' * 40_000 + '">'
        found = html_file.text_segments(f'<p>Przed <b>obrazem</p>{picture}<p>Po obrazie</p>', 'html')
        self.assertEqual([segment.text for segment in found][1:], ['Po obrazie', 'kot'])
        self.assertLess(len(found[0].text), 40)


class EpubTest(TextCase):
    def test_a_book_is_translated_with_its_contents(self):
        data = book_file(self.folder / 'book.epub')
        made, content = self.changed(epub_file, 'a.epub', data, upper)
        self.assertEqual([segment.text for segment in content.segments], ['R', 'Rozdział pierwszy', 'Był sobie król i królowa & zamek.'.replace(' i ', 'i '), 'R', 'Rozdział pierwszy', 'Rozdział pierwszy'])
        with zipfile.ZipFile(io.BytesIO(made)) as archive:
            self.assertEqual((archive.infolist()[0].filename, archive.infolist()[0].compress_type), ('mimetype', zipfile.ZIP_STORED))
            text = {name: archive.read(name).decode() for name in archive.namelist()}
        self.assertIn('<h1 id="r">ROZDZIAŁ PIERWSZY</h1><p>BYŁ <i>SOBIE</i> KRÓL<br/>I KRÓLOWA &amp; ZAMEK.</p>', text['OPS/text/a 1.xhtml'])
        self.assertIn('xml:lang="en"', text['OPS/text/a 1.xhtml'])
        self.assertIn('<text>ROZDZIAŁ PIERWSZY</text>', text['OPS/toc.ncx'])
        self.assertIn('#r">ROZDZIAŁ PIERWSZY</a>', text['OPS/nav.xhtml'])
        self.assertIn('<dc:language>en</dc:language>', text['OPS/book.opf'])

    def test_locked_and_damaged_books_are_told(self):
        lock = '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#"><EncryptionMethod Algorithm="{}"/></EncryptedData></encryption>'
        cases = ({'META-INF/encryption.xml': lock.format('http://www.w3.org/2001/04/xmlenc#aes128-cbc')}, 'err_book_locked'), ({'META-INF/container.xml': '<a/>'}, 'err_office_damaged'), (
            {'OPS/book.opf': '<!DOCTYPE a [<!ENTITY x SYSTEM "file:///c:/x">]><a>&x;</a>'}, 'err_office_unsafe')
        for more, code in cases:
            with self.subTest(code=code), self.assertRaises((CodedError, OfficeError)) as caught:
                book_file(self.folder / 'bad.epub', **more)
                epub_file.extract(str(self.folder / 'bad.epub'))
            self.assertEqual(caught.exception.code, code)
        book_file(self.folder / 'fonts.epub', **{'META-INF/encryption.xml': lock.format('http://www.idpf.org/2008/embedding')})
        self.assertTrue(epub_file.extract(str(self.folder / 'fonts.epub')).segments)


class SubtitlesTest(TextCase):
    def test_times_never_change(self):
        for data in (SUBTITLES, SUBTITLES.replace('\r\n', '\n'), '\ufeff' + SUBTITLES):
            made, content = self.changed(srt_file, 'a.srt', data, upper)
            text = made.decode()
            self.assertEqual(srt_file.TIME.findall(text), srt_file.TIME.findall(data))
            self.assertEqual(text.split(), data.upper().replace('<I>', '<i>').replace('</I>', '</i>').replace('\\AN8', '\\an8').split())
            self.assertEqual([segment.text for segment in content.segments], ['Dzień dobry państwu, witam na wykładzie.', '- Kto tam?\n- To ja.', 'Koniec 5'])
            self.assertEqual(text.count('\r\n'), data.count('\r\n') - ('\r\n' in data))

    def test_long_lines_are_broken_and_have_a_limit(self):
        made, content = self.changed(srt_file, 'a.srt', SUBTITLES, lambda text: 'Good morning, ladies and gentlemen, and welcome to my lecture today.')
        lines = made.decode().split('\r\n')[2:4]
        self.assertTrue(all(len(re.sub(r'<[^>]*>', '', line)) <= 42 for line in lines), lines)
        self.assertEqual([segment.limit for segment in content.segments], [42, 34, 24])
        self.assertEqual(plain(' '.join(lines)).replace('<i>', '').replace('</i>', ''), 'Good morning, ladies and gentlemen, and welcome to my lecture today.')

    def test_a_talk_keeps_its_dashes(self):
        for change in (lambda text: text.upper().replace('- ', '', 1), lambda text: text.upper().replace('- ', ' - '), lambda text: text.upper()):
            made, _content = self.changed(srt_file, 'a.srt', SUBTITLES, change, marked=(1,))
            self.assertIn('\r\n[?] - KTO TAM?\r\n- TO JA.\r\n', made.decode())

    def test_an_unchecked_line_is_marked(self):
        made, _content = self.changed(srt_file, 'a.srt', SUBTITLES, upper, marked=(2,))
        self.assertIn('{\\an8}[?] KONIEC 5', made.decode())


if __name__ == '__main__':
    unittest.main()
