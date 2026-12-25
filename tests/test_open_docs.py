import base64
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl
import pymupdf
from docx import Document
from PIL import Image

from app.services import office
from app.services.document import DocumentConverter
from app.services.office_links import UnsafeDocument
from app.services.open_docs import odf, plain_text, rtf_reader, rtf_tokens
from app.utils.exceptions import ConversionError

SPACES = ' '.join(f'xmlns:{short}="urn:oasis:names:tc:opendocument:xmlns:{name}:1.0"' for short, name in (
    ('office', 'office'), ('text', 'text'), ('table', 'table'), ('style', 'style'), ('draw', 'drawing'), ('presentation', 'presentation'), ('fo', 'xsl-fo-compatible'), ('script', 'script'),
)) + ' xmlns:xlink="http://www.w3.org/1999/xlink"'


def picture():
    data = io.BytesIO()
    Image.new('RGB', (60, 40), (200, 60, 60)).save(data, 'PNG')
    return data.getvalue()


def open_file(path, kind, body, styles='', extra=''):
    with zipfile.ZipFile(path, 'w') as package:
        package.writestr('mimetype', f'application/vnd.oasis.opendocument.{kind}')
        package.writestr('META-INF/manifest.xml', f'<manifest>{extra}</manifest>')
        package.writestr('Basic/Standard/Module1.xml', '<module>Shell("calc")</module>')
        package.writestr('Pictures/a.png', picture())
        package.writestr('content.xml', f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {SPACES}><office:scripts><script:event-listener/></office:scripts><office:automatic-styles>{styles}</office:automatic-styles><office:body>{body}</office:body></office:document-content>')
    return str(path)


TEXT_STYLES = '<style:style style:name="B"><style:text-properties fo:font-weight="bold"/></style:style><text:list-style style:name="N"><text:list-level-style-number/></text:list-style>'
TEXT_BODY = '''<office:text><text:tracked-changes><text:p>USUNIĘTE</text:p></text:tracked-changes><text:h text:outline-level="1">Umowa</text:h>
<text:p>Zażółć <text:span text:style-name="B">gęślą</text:span><text:s text:c="2"/>jaźń <text:a xlink:href="https://example.com/x">link</text:a></text:p>
<text:list><text:list-item><text:p>jeden</text:p><text:list><text:list-item><text:p>pod</text:p></text:list-item></text:list></text:list-item></text:list>
<text:list text:style-name="N"><text:list-item><text:p>krok</text:p></text:list-item></text:list>
<table:table><table:table-row><table:table-cell><text:p>A &lt;b&gt;</text:p></table:table-cell><table:table-cell><text:p>B</text:p></table:table-cell></table:table-row></table:table>
<text:p><draw:frame><draw:image xlink:href="Pictures/a.png"/></draw:frame><draw:frame><draw:image xlink:href="http://127.0.0.1:9/x.png"/></draw:frame></text:p></office:text>'''
SHEET_BODY = '''<office:spreadsheet><table:table table:name="Dane"><table:table-row><table:table-cell office:value-type="string"><text:p>Kod</text:p></table:table-cell><table:table-cell office:value-type="string"><text:p>Kwota</text:p></table:table-cell><table:table-cell office:value-type="string"><text:p>Dzień</text:p></table:table-cell></table:table-row>
<table:table-row table:number-rows-repeated="2"><table:table-cell office:value-type="string"><text:p>007</text:p></table:table-cell><table:table-cell office:value-type="float" office:value="1234.5" table:formula="of:=WEBSERVICE(&quot;http://127.0.0.1:9&quot;)"><text:p>1 234,50</text:p></table:table-cell><table:table-cell office:value-type="date" office:date-value="2025-03-07"><text:p>07.03.2025</text:p></table:table-cell><table:table-cell table:number-columns-repeated="16381"/></table:table-row>
<table:table-row table:number-rows-repeated="1048570"><table:table-cell table:number-columns-repeated="16384"/></table:table-row></table:table>
<table:table table:name="Tajny" table:style-name="H"><table:table-row><table:table-cell office:value-type="string"><text:p>sekret</text:p></table:table-cell></table:table-row></table:table></office:spreadsheet>'''
HIDDEN = '<style:style style:name="H"><style:table-properties table:display="false"/></style:style>'
RTF = (
    rb'{\rtf1\ansi\ansicpg1250\deff0{\fonttbl{\f0\fnil\fcharset238 Calibri;}{\f1\fcharset2 Symbol;}{\f2\fcharset204 Arial;}}{\stylesheet{\s1\outlinelevel0 heading 1;}}'
    rb'{\*\generator UKRYTE;}{\*\template http://127.0.0.1:9/t.dotm}{\info{\title UKRYTE}}'
    rb"\pard\s1 Um\'f3wa\par\pard Za\'bf\'f3\'b3\'e6 {\b g\u281?\u347?l\u261?} \i ja\'9f\'f1\i0 {\f2 \'cf\'f0}\par"
    rb"{\listtext\f1\'b7\tab}jeden\par{\listtext\f1\'b7\tab}dwa\par"
    rb'\trowd\cellx100\cellx200\pard\intbl A\cell B\cell\row\pard '
    rb'{\field{\*\fldinst HYPERLINK "https://example.com/x"}{\fldrslt link}} {\field{\*\fldinst {INCLUDE}PICTURE "http://127.0.0.1:9/a.png" \\d}{\fldrslt wynik}}\par'
    rb'{\object\objautlink\objupdate{\*\objclass Excel}{\*\objdata 0105}{\result pokazane}}{\sp{\sn pibName}{\sv http://127.0.0.1:9/b.png}}\par'
    rb'{\v niewidoczne}{\pict\pngblip ' + picture().hex().encode() + rb'}\u-10179?\u-8704?\par}'
)


class OpenCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = mock.patch.object(office, 'engine_for', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def change(self, path, output, **options):
        converter = DocumentConverter()
        made = converter.convert(str(path), str(self.folder / f'wynik.{output}'), output, {'title': 'Tytuł', 'language': 'pl', **options})
        return Path(made), [note['code'] for note in converter.notes]

    def refused(self, path, output='txt'):
        with self.assertRaises(Exception) as caught:
            self.change(path, output)
        return getattr(caught.exception, 'code', caught.exception)


class OpenDocumentTest(OpenCase):
    def test_text_document(self):
        source = open_file(self.folder / 'umowa.odt', 'text', TEXT_BODY, TEXT_STYLES)
        text = self.change(source, 'md')[0].read_text('utf-8')
        for wanted in ('# Umowa\n', 'Zażółć **gęślą** jaźń [link](https://example.com/x)', '- jeden\n', 'pod', '1. krok', '| A \\<b> | B |'):
            self.assertIn(wanted, text)
        self.assertNotIn('USUNIĘTE', text)
        made, notes = self.change(source, 'docx')
        document = Document(made)
        self.assertEqual((len(document.inline_shapes), document.tables[0].cell(0, 0).text, notes), (1, 'A <b>', ['note_simple_layout']))
        with pymupdf.open(self.change(source, 'pdf')[0]) as doc:
            self.assertIn('Zażółć gęślą', doc[0].get_text())

    def test_slides(self):
        source = open_file(self.folder / 'a.odp', 'presentation', '<office:presentation><draw:page draw:name="page1"><draw:frame presentation:class="title"><draw:text-box><text:p>Łodzie</text:p></draw:text-box></draw:frame><draw:frame><draw:text-box><text:p>żagiel</text:p></draw:text-box></draw:frame><presentation:notes><draw:frame><draw:text-box><text:p>notatka</text:p></draw:text-box></draw:frame></presentation:notes></draw:page></office:presentation>')
        self.assertEqual(self.change(source, 'md')[0].read_text('utf-8').split('\n\n'), ['## Łodzie', 'żagiel', '> notatka\n'])

    def test_sheets_keep_types_and_huge_empty_parts_cost_nothing(self):
        source = open_file(self.folder / 'a.ods', 'spreadsheet', SHEET_BODY, HIDDEN)
        made, notes = self.change(source, 'csv')
        self.assertEqual(made.read_text('utf-8-sig').splitlines(), ['Kod;Kwota;Dzień', '007;1234,5;07.03.2025', '007;1234,5;07.03.2025'])
        self.assertEqual(notes, ['note_sheets_hidden'])
        sheet = openpyxl.load_workbook(self.change(source, 'xlsx')[0]).active
        self.assertEqual([cell.data_type for cell in sheet[2]], ['s', 'n', 'd'])

    def test_the_copy_for_office_has_no_macros_or_addresses(self):
        for name, kind, body, styles in (('a.odt', 'text', TEXT_BODY, TEXT_STYLES), ('a.ods', 'spreadsheet', SHEET_BODY, HIDDEN)):
            target = self.folder / f'copy{name}'
            odf.clean_open(open_file(self.folder / name, kind, body, styles), str(target))
            with zipfile.ZipFile(target) as package:
                self.assertFalse([part for part in package.namelist() if part.startswith('Basic/')])
                self.assertEqual(package.infolist()[0].filename, 'mimetype')
                content = package.read('content.xml')
            for unwanted in (b'127.0.0.1', b'scripts', b'WEBSERVICE'):
                self.assertNotIn(unwanted, content)
            self.assertIn(b'Pictures/a.png' if kind == 'text' else b'1 234,50', content)

    def test_locked_damaged_and_dangerous_files(self):
        self.assertEqual(self.refused(open_file(self.folder / 'l.odt', 'text', TEXT_BODY, extra='<encryption-data/>')), 'err_office_password')
        (self.folder / 'd.odt').write_bytes(b'PK nic')
        self.assertEqual(self.refused(self.folder / 'd.odt'), 'err_office_damaged')
        with zipfile.ZipFile(self.folder / 'e.odt', 'w') as package:
            package.writestr('content.xml', '<!DOCTYPE a [<!ENTITY b SYSTEM "file:///c:/x">]><a>&b;</a>')
        self.assertEqual(self.refused(self.folder / 'e.odt'), 'err_office_damaged')
        with self.assertRaises(UnsafeDocument):
            odf.clean_open(self.folder / 'e.odt', self.folder / 'f.odt')

    def test_office_is_used_first_and_replaced_when_it_fails(self):
        source = open_file(self.folder / 'a.odt', 'text', TEXT_BODY)
        with mock.patch.object(office, 'engine_for', return_value='word'), mock.patch.object(office.OFFICE, 'convert', side_effect=office.OfficeError('x')) as convert:
            _made, notes = self.change(source, 'pdf')
        convert.assert_called_once()
        self.assertEqual(notes, ['note_simple_layout'])


class RtfTest(OpenCase):
    def test_text_letters_tables_and_pictures(self):
        made = rtf_reader.rtf_html(rtf_tokens.cleaned(RTF))
        for wanted in (
            '<h1>Umówa</h1>', 'Zażółć <strong>gęślą</strong> <em>jaźń</em>Пр', '<ul>\n<li>jeden</li>\n<li>dwa</li>\n</ul>', '<table><tr><td>A</td><td>B</td></tr></table>',
            '<a href="https://example.com/x">link</a> wynik', 'pokazane', f'base64,{base64.b64encode(picture()).decode()}', '😀',
        ):
            self.assertIn(wanted, made)
        for unwanted in ('UKRYTE', 'niewidoczne', '127.0.0.1', 'Calibri'):
            self.assertNotIn(unwanted, made)

    def test_the_copy_for_office_has_no_way_out(self):
        copy = rtf_tokens.cleaned(RTF)
        for unwanted in (b'127.0.0.1', b'objdata', b'objautlink', b'template', b'PICTURE'):
            self.assertNotIn(unwanted, copy)
        self.assertEqual(copy.count(b'{'), copy.count(b'}'))
        self.assertIn(b'HYPERLINK', copy)

    def test_cut_and_false_files(self):
        self.assertIn('Umówa', rtf_reader.rtf_html(rtf_tokens.cleaned(RTF[:500])))
        (self.folder / 'a.rtf').write_bytes(b'zwykly tekst')
        self.assertEqual(self.refused(self.folder / 'a.rtf'), 'err_office_damaged')


class PlainTextTest(OpenCase):
    def file(self, text, encoding='utf-8'):
        path = self.folder / 'notatka.txt'
        path.write_bytes(text.encode(encoding))
        return path

    def test_old_polish_letters_in_every_output(self):
        source = self.file('Tytuł\n\nZażółć gęślą jaźń.\n  - punkt *a*\n# nie nagłówek\n1. x\n', 'cp1250')
        self.assertEqual(self.change(source, 'txt')[0].read_text('utf-8').splitlines()[2], 'Zażółć gęślą jaźń.')
        self.assertIn('\\- punkt \\*a\\*  \n\\# nie nagłówek  \n1\\. x', self.change(source, 'md')[0].read_text('utf-8'))
        self.assertEqual([paragraph.text for paragraph in Document(self.change(source, 'docx')[0]).paragraphs][0], 'Tytuł')
        self.assertIn('<br>\u00a0\u00a0- punkt', self.change(source, 'html')[0].read_text('utf-8'))
        with pymupdf.open(self.change(source, 'pdf')[0]) as doc:
            self.assertIn('Zażółć gęślą jaźń.', doc[0].get_text())
        self.assertTrue(zipfile.is_zipfile(self.change(source, 'epub')[0]))

    def test_columns_keep_their_places(self):
        source = self.file('Nazwa      Cena\n' + '\n'.join(f'Śruba {number}     {number},50' for number in range(20)))
        self.assertTrue(self.change(source, 'md')[0].read_text('utf-8').startswith('```\nNazwa      Cena\n'))
        with pymupdf.open(self.change(source, 'pdf')[0]) as doc:
            self.assertTrue(all('ourier' in span['font'] or 'ono' in span['font'] for block in doc[0].get_text('dict')['blocks'] for line in block['lines'] for span in line['spans']))

    def test_wide_empty_and_binary_files(self):
        self.assertEqual(plain_text.read_text(self.file('Zażółć\n', 'utf-16-le'))[0], 'Zażółć\n')
        self.assertEqual(self.refused(self.file(' \n')), 'err_document_empty')
        (self.folder / 'b.txt').write_bytes(bytes(range(256)) * 20 + bytes(400))
        with self.assertRaises(ConversionError) as caught:
            plain_text.read_text(self.folder / 'b.txt')
        self.assertEqual(caught.exception.code, 'err_text_binary')


if __name__ == '__main__':
    unittest.main()
