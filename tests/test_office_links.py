import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

from app.services.office import OfficeError, offline_copy
from app.services.office_links import CLX_OFFSET, SCHEME_BYTES, clean_fields, clean_html, clean_links, clean_web_archive, without_updates

SPACE = 'http://schemas.openxmlformats.org/package/2006/relationships'
KIND = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
WORD = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
EVIL = 'http://evil.example/x.png'


def links(body, name=''):
    colon = f'{name}:' if name else ''
    space = f'xmlns:{name}' if name else 'xmlns'
    return f'<{colon}Relationships {space}="{SPACE}">{body}</{colon}Relationships>'


def targets(data):
    return [(item.get('Target'), item.get('TargetMode')) for item in etree.fromstring(data)]


def package(parts):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return data.getvalue()


def old_document(text, wide=False):
    start = 0x400
    body = text.encode('utf-16-le' if wide else 'latin-1')
    place = start if wide else (start * 2) | 0x40000000
    plan = struct.pack('<II', 0, len(text)) + struct.pack('<HIH', 0, place, 0)
    table = b'\x02' + struct.pack('<I', len(plan)) + plan
    document = bytearray(start) + body
    struct.pack_into('<II', document, CLX_OFFSET, 0, len(table))
    return bytes(document), table, start


class OfficeLinksTest(unittest.TestCase):
    def test_every_way_of_writing_an_outside_link_is_removed(self):
        picture = f'Type="{KIND}/image"'
        for name, data in {
            'plain': links(f'<Relationship Id="a" {picture} Target="{EVIL}" TargetMode="External"/>'),
            'entity': links(f'<Relationship Id="a" {picture} Target="{EVIL}" TargetMode="Ext&#101;rnal"/>'),
            'no mode': links(f'<Relationship Id="a" {picture} Target="{EVIL}"/>'),
            'network folder': links(f'<Relationship Id="a" {picture} Target="\\\\evil.example\\x"/>'),
            'prefix': links(f'<p:Relationship Id="a" {picture} Target="{EVIL}" TargetMode="External"/>', 'p'),
            'greater than sign': links(f'<Relationship Id="a>b" {picture} Target="{EVIL}" TargetMode="External"/>'),
            'hyperlink in the id': links(f'<Relationship Id=\'/hyperlink"\' {picture} Target="{EVIL}" TargetMode="External"/>'),
            'utf-16': f'<?xml version="1.0" encoding="UTF-16"?>{links(f"""<Relationship Id="a" {picture} Target="{EVIL}" TargetMode="External"/>""")}'.encode('utf-16'),
        }.items():
            with self.subTest(name):
                self.assertEqual(targets(clean_links(data if isinstance(data, bytes) else data.encode())), [('removed-link', 'External')])

    def test_own_parts_and_clickable_links_stay(self):
        data = links(f'<Relationship Id="a" Type="{KIND}/image" Target="media/image1.png"/>'
                     f'<Relationship Id="b" Type="{KIND}/hyperlink" Target="https://example.com" TargetMode="External"/>')
        self.assertEqual(targets(clean_links(data.encode())), [('media/image1.png', None), ('https://example.com', 'External')])

    def test_fields_are_not_updated_on_opening(self):
        data = f'<w:x xmlns:w="{WORD}"><w:updateFields w:val="true"/><w:fldSimple w:dirty="1" w:instr="A"/></w:x>'.encode()
        cleaned = without_updates(data)
        self.assertNotIn(b'dirty', cleaned)
        self.assertNotIn(b'updateFields', cleaned)
        self.assertIn(b'instr', cleaned)

    def test_attached_page_loses_outside_parts(self):
        page = f'<p style="background:url({EVIL})">Tekst</p><img src="{EVIL}"><link href="{EVIL}"><a href="https://example.com">x</a>' \
               f'<style>@import "{EVIL}"; p {{ color: red }}</style><img src="data:image/png;base64,AA=="><!--[if x]><img src="{EVIL}"><![endif]-->'
        cleaned = clean_html(page.encode()).decode()
        self.assertNotIn('evil.example', cleaned)
        for kept in ('Tekst', 'https://example.com', 'data:image/png', 'color: red'):
            self.assertIn(kept, cleaned)
        self.assertEqual(cleaned.count('<img'), 1)

    def test_web_archive_is_cleaned(self):
        archive = f'MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary="b"\r\n\r\n--b\r\nContent-Type: text/html; charset="utf-8"\r\n\r\n' \
                  f'<p>Tekst</p><img src="{EVIL}">\r\n--b--\r\n'
        cleaned = clean_web_archive(archive.encode())
        self.assertNotIn(b'evil.example', cleaned)

    def test_attached_documents_are_checked(self):
        chunk = links(f'<Relationship Id="a" Type="{KIND}/aFChunk" Target="part.bin"/>')
        inner = package({'word/_rels/document.xml.rels': links(f'<Relationship Id="a" Type="{KIND}/image" Target="{EVIL}" TargetMode="External"/>')})
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'in.docx'
            source.write_bytes(package({'word/_rels/document.xml.rels': chunk, 'word/part.bin': inner}))
            with zipfile.ZipFile(offline_copy(str(source), folder)) as copy:
                nested = zipfile.ZipFile(io.BytesIO(copy.read('word/part.bin')))
                self.assertNotIn(b'evil.example', nested.read('word/_rels/document.xml.rels'))
            for body, code in ((b'{\\rtf1 x}', 'err_office_unsafe'), (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1', 'err_office_unsafe')):
                source.write_bytes(package({'word/_rels/document.xml.rels': chunk, 'word/part.bin': body}))
                with self.assertRaises(OfficeError) as caught:
                    offline_copy(str(source), folder)
                self.assertEqual(caught.exception.code, code)
            source.write_bytes(b'not a package')
            with self.assertRaises(OfficeError) as caught:
                offline_copy(str(source), folder)
            self.assertEqual(caught.exception.code, 'err_office_damaged')

    def test_old_document_fields_lose_their_address(self):
        text = f'Start \x13 INCLUDEPICTURE "{EVIL}" \\d \x14\x15 middle \x13 HYPERLINK "https://example.com" \x14link\x15 end http://text.example'
        for wide in (False, True):
            with self.subTest(wide=wide):
                document, table, start = old_document(text, wide)
                cleaned = clean_fields(document, table)
                words = cleaned[start:].decode('utf-16-le' if wide else 'latin-1')
                self.assertEqual(len(cleaned), len(document))
                self.assertNotIn('http://evil', words)
                self.assertIn('https://example.com', words)
                self.assertIn('end http://text.example', words)

    def test_addresses_in_other_streams_are_broken(self):
        for data in (b'xx http://evil.example', 'xx http://evil.example'.encode('utf-16-le'), 'xx \\\\evil\\a'.encode('utf-16-le')):
            cleaned = data
            for pattern, replacement in SCHEME_BYTES:
                cleaned = pattern.sub(replacement, cleaned)
            self.assertNotEqual(cleaned, data)
            self.assertEqual(len(cleaned), len(data))


if __name__ == '__main__':
    unittest.main()
