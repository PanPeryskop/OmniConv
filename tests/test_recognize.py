import io
import unittest
import zipfile

from app.routes.api_convert import ARCHIVE_EXTENSIONS
from app.services.recognize import right_name
from app.utils.exceptions import CodedError
from app.utils.file_handler import get_file_type
from tests.test_anki import FACTS, AppCase, pdf_bytes, png_bytes

OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + bytes(600)


def packed(*members, first=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as out:
        if first:
            out.writestr('mimetype', first)
        for member in members:
            out.writestr(member, b'x')
    return buffer.getvalue()


def stream(name):
    return OLE + name.encode('utf-16-le') + bytes(100)


class RecognizeTest(unittest.TestCase):
    def test_a_known_file_gets_the_right_ending(self):
        word = packed('[Content_Types].xml', 'word/document.xml')
        cases = [
            ('raport', pdf_bytes(['a']), 'raport.pdf'), ('logo.ai', pdf_bytes(['a']), 'logo.pdf'), ('foto.jfif', b'\xff\xd8\xff\xe0' + bytes(20), 'foto.jpg'),
            ('Umowa 2.5 nowa', word, 'Umowa 2.5 nowa.docx'), ('a.bin', packed('xl/workbook.xml', '[Content_Types].xml'), 'a.xlsx'),
            ('a', packed('ppt/presentation.xml', '[Content_Types].xml'), 'a.pptx'), ('b', packed(first='application/epub+zip'), 'b.epub'),
            ('b', packed(first='application/vnd.oasis.opendocument.text'), 'b.odt'), ('album.cbz', packed('1.png'), 'album.zip'),
            ('a.dot', stream('WordDocument'), 'a.doc'), ('a', stream('Workbook'), 'a.xls'), ('a', stream('PowerPoint Document'), 'a.ppt'),
            ('film', b'\0\0\0\x18ftypisom' + bytes(40), 'film.mp4'), ('film', b'\0\0\0\x18ftypqt  ' + bytes(40), 'film.mov'), ('a.m4b', b'\0\0\0\x18ftypM4B ' + bytes(40), 'a.m4a'),
            ('a', b'RIFF\0\0\0\0WAVEfmt ' + bytes(40), 'a.wav'), ('a.oga', b'OggS' + bytes(24) + b'\x01vorbis' + bytes(40), 'a.ogg'), ('a', b'ID3\x04\0\0' + bytes(40), 'a.mp3'),
            ('log.log', 'Zażółć gęślą\n'.encode(), 'log.txt'), ('old.log', 'Zażółć gęślą jaźń w dużym mieście\n'.encode('cp1250'), 'old.txt'), ('a.json', b'{"a": 1}', 'a.txt'),
            ('dos.lst', 'Zażółć gęślą jaźń w dużym mieście\n'.encode('cp852'), 'dos.txt'), ('a', b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY k "red">]><svg/>', 'a.svg'),
            ('a', b'<!DOCTYPE html><html></html>', 'a.html'), ('a', b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'a.svg'), ('a', b'{\\rtf1 a}', 'a.rtf'),
            ('a', b'{"cells": [], "nbformat": 4}', 'a.ipynb'), ('a.dat', b'BZh91AY&SY' + bytes(40), 'a.bz2'), ('a.dat', b'\x1f\x8b\x08' + bytes(40), 'a.gz'),
        ]
        for name, data, expected in cases:
            with self.subTest(name=name, expected=expected):
                self.assertEqual(right_name(name, data, data), expected)
                self.assertTrue(get_file_type(expected) or expected.endswith(ARCHIVE_EXTENSIONS))

    def test_the_cut_does_not_break_a_letter(self):
        data = ('a' + 'ż' * 40000).encode()
        self.assertEqual(right_name('a.log', data, data), 'a.txt')

    def test_other_files_get_a_reason(self):
        macros = packed('[Content_Types].xml', 'word/document.xml', 'word/vbaProject.bin')
        cases = [
            ('a.7z', b'7z\xbc\xaf\x27\x1c\0\4', 'err_kind_archive', {'kind': '7Z'}), ('zdjecie.jpg.rar', b'Rar!\x1a\x07\x01\0', 'err_kind_archive', {'kind': 'RAR'}),
            ('setup.exe', b'MZ\x90\0\3', 'err_kind_program', {}), ('app.apk', packed('AndroidManifest.xml'), 'err_kind_program', {}),
            ('a.db', b'SQLite format 3\0' + bytes(50), 'err_kind_database', {}), ('a.mdb', b'\0\1\0\0Standard Jet DB\0', 'err_kind_database', {}),
            ('a.ttf', b'\0\1\0\0\0\x0f' + bytes(50), 'err_kind_font', {}), ('a.nef', b'MM\0*' + bytes(50), 'err_kind_photo', {'kind': 'RAW'}),
            ('a.jxl', b'\xff\x0a\xfa\x1f\0', 'err_kind_photo', {'kind': 'JPEG XL'}), ('a.azw3', b'x' * 60 + b'BOOKMOBI' + bytes(20), 'err_kind_kindle', {}),
            ('a.docm', macros, 'err_kind_save_as', {'program': 'Word', 'format': 'DOCX'}), ('a', macros, 'err_kind_save_as', {'program': 'Word', 'format': 'DOCX'}),
            ('a.numbers', packed('Index/Document.iwa'), 'err_kind_save_as', {'program': 'Numbers', 'format': 'XLSX'}), ('a.vsd', stream('VisioDocument'), 'err_kind_save_as', {'program': 'Visio', 'format': 'PDF'}),
            ('a.eml', b'From: a@example.com\nTo: b@example.com\nMIME-Version: 1.0\n\nHi', 'err_kind_mail', {}), ('a.msg', stream('__properties_version1.0'), 'err_kind_mail', {}),
            ('a', stream('EncryptedPackage'), 'err_office_password', {}), ('a.iso', bytes(32768) + b'\1CD001' + bytes(50), 'err_kind_disk', {}),
            ('a.pdf.crdownload', pdf_bytes(['a']), 'err_kind_partial', {}), ('a.dat', bytes(range(256)) * 9, 'err_kind_unknown', {}), ('a.dat', b'', 'err_file_empty', {}),
        ]
        for name, data, code, details in cases:
            with self.subTest(name=name, code=code), self.assertRaises(CodedError) as caught:
                right_name(name, data, data)
            self.assertEqual((caught.exception.code, caught.exception.details), (code, details))


class UploadTest(AppCase):
    def upload(self, name, data):
        return self.client.post('/api/upload', data={'file': (io.BytesIO(data), name)}, content_type='multipart/form-data')

    def test_a_text_file_is_taken(self):
        data = self.upload('notatka.txt', 'Zażółć'.encode()).get_json()['data']
        self.assertEqual((data['filename'], data['group'], data['size']), ('notatka.txt', 'text', 10))

    def test_a_file_without_an_ending_is_taken_by_its_content(self):
        for name, data, expected in (('skan', pdf_bytes([FACTS[0]]), 'skan.pdf'), ('obraz.tmp', png_bytes(), 'obraz.png')):
            answer = self.upload(name, data).get_json()['data']
            self.assertEqual((answer['filename'], answer['size']), (expected, len(data)))

    def test_a_refused_file_says_what_it_is(self):
        response = self.upload('a.7z', b'7z\xbc\xaf\x27\x1c' + bytes(100))
        error = response.get_json()['error']
        self.assertEqual((response.status_code, error['type'], error['code'], error['details']), (400, 'UnsupportedFormatError', 'err_kind_archive', {'kind': '7Z'}))
        self.assertEqual(self.upload('a.zip', packed('a.png')).get_json()['error']['code'], 'unsupported_format')

    def test_the_page_asks_with_the_edges_of_a_file(self):
        def ask(name, data):
            form = {'name': name, 'start': (io.BytesIO(data[:65536]), 'start'), 'end': (io.BytesIO(data[-65536:]), 'end')}
            return self.client.post('/api/recognize', data=form, content_type='multipart/form-data').get_json()
        self.assertEqual(ask('skan', pdf_bytes(['a']))['data'], {'name': 'skan.pdf'})
        self.assertEqual(ask('a.exe', b'MZ\x90\0')['error']['code'], 'err_kind_program')
        self.assertEqual(self.client.post('/api/recognize').get_json()['error']['code'], 'err_file_empty')


if __name__ == '__main__':
    unittest.main()
