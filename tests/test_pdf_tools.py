import io
import os
import tempfile
import unittest
import zipfile

import pymupdf
from PIL import Image

from app.services.pdf_tools import PdfToolError, PdfTools
from app.utils.doc_cache import DocumentCache


def make_pdf(path, pages=2, toc=None, title='', xmp=False):
    with pymupdf.open() as doc:
        for number in range(pages):
            doc.new_page().insert_text((72, 72), f'Page {number + 1}')
        if toc:
            doc.set_toc(toc)
        if title:
            doc.set_metadata({'title': title, 'author': 'Old author'})
        if xmp:
            doc.set_xml_metadata('<x:xmpmeta xmlns:x="adobe:ns:meta/">Old author</x:xmpmeta>')
        doc.save(path)
    return path


class PdfToolsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_tool(self, tool, paths, **options):
        return PdfTools().run(tool, paths, self.path(f'result_{tool}'), options)

    def test_open_password_does_not_lift_restrictions(self):
        result = self.run_tool('protect', [make_pdf(self.path('a.pdf'))], password='sekret', allow_print=False, allow_copy=False)
        with pymupdf.open(result) as doc:
            level = doc.authenticate('sekret')
            self.assertTrue(level & 2)
            self.assertFalse(level & 4)
            self.assertFalse(doc.permissions & pymupdf.PDF_PERM_PRINT)
            self.assertFalse(doc.permissions & pymupdf.PDF_PERM_COPY)

    def test_password_still_unlocks_in_the_app(self):
        locked = self.run_tool('protect', [make_pdf(self.path('a.pdf'))], password='sekret', allow_print=False)
        with pymupdf.open(self.run_tool('unlock', [locked], password='sekret')) as doc:
            self.assertFalse(doc.needs_pass)

    def test_merge_keeps_bookmarks(self):
        first = make_pdf(self.path('a.pdf'), 2, [[1, 'Intro', 1], [2, 'Detail', 2]])
        second = make_pdf(self.path('b.pdf'), 3, [[1, 'Summary', 3]])
        with pymupdf.open(self.run_tool('merge', [first, second], names=['Raport.pdf', 'Dodatek.pdf'])) as doc:
            self.assertEqual(doc.get_toc(), [[1, 'Raport', 1], [2, 'Intro', 1], [3, 'Detail', 2], [1, 'Dodatek', 3], [2, 'Summary', 5]])

    def test_organize_with_a_blank_page_keeps_bookmarks_and_title(self):
        first = make_pdf(self.path('a.pdf'), 3, [[1, 'Intro', 1], [1, 'Middle', 2], [1, 'End', 3]], title='Raport')
        pages = [{'src': 0, 'index': 2}, {'blank': True}, {'src': 0, 'index': 0}]
        with pymupdf.open(self.run_tool('organize', [first], pages=pages)) as doc:
            self.assertEqual(doc.page_count, 3)
            self.assertEqual(sorted(doc.get_toc()), [[1, 'End', 1], [1, 'Intro', 3]])
            self.assertEqual(doc.metadata['title'], 'Raport')

    def test_organize_joins_bookmarks_of_both_files(self):
        first = make_pdf(self.path('a.pdf'), 2, [[1, 'A1', 1], [1, 'A2', 2]])
        second = make_pdf(self.path('b.pdf'), 2, [[1, 'B1', 1], [2, 'B2', 2]])
        pages = [{'src': 1, 'index': 0}, {'src': 0, 'index': 1}, {'src': 1, 'index': 1}]
        with pymupdf.open(self.run_tool('organize', [first, second], pages=pages)) as doc:
            self.assertEqual({(title, page) for _, title, page in doc.get_toc()}, {('B1', 1), ('A2', 2), ('B2', 3)})

    def test_split_keeps_bookmarks_and_title(self):
        source = make_pdf(self.path('a.pdf'), 4, [[1, 'Intro', 1], [2, 'Detail', 3], [1, 'End', 4]], title='Raport')
        with pymupdf.open(self.run_tool('split', [source], mode='extract', ranges='3-4')) as doc:
            self.assertEqual(doc.get_toc(), [[1, 'Detail', 1], [1, 'End', 2]])
            self.assertEqual(doc.metadata['title'], 'Raport')

    def test_cancelled_tool_leaves_no_file(self):
        tools = PdfTools()
        source = make_pdf(self.path('a.pdf'), 4)
        tools.progress_callback = lambda value: tools.cancel() if value > 40 else None
        with self.assertRaises(PdfToolError):
            tools.run('split', [source], self.path('cut'), {'mode': 'every'})
        self.assertEqual([name for name in os.listdir(self.folder) if name.startswith('cut')], [])

    def test_redaction_reaches_everything_that_repeats_the_secret(self):
        path = self.path('secret.pdf')
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 100), 'Pacjent: Zenon Kowalczyk')
            page.insert_text((72, 200), 'Zalecenia ogolne')
            doc.set_toc([[1, 'Karta Zenon Kowalczyk', 1], [1, 'Zalecenia ogolne', 1]])
            doc.set_metadata({'title': 'Zenon Kowalczyk', 'author': 'Zenon Kowalczyk'})
            doc.embfile_add('dane.txt', b'Zenon Kowalczyk')
            doc.save(path)
        tools = PdfTools()
        result = tools.run('edit', [path], self.path('clean'), {'ops': [{'type': 'redact', 'page': 0, 'rect': [120, 85, 300, 105]}]})
        with pymupdf.open(result) as doc:
            self.assertNotIn('Kowalczyk', doc[0].get_text())
            self.assertIn('Zalecenia', doc[0].get_text())
            self.assertEqual([title for _, title, _ in doc.get_toc()], ['\u2588\u2588\u2588', 'Zalecenia ogolne'])
            self.assertFalse(doc.metadata['title'] or doc.metadata['author'])
            self.assertEqual(doc.embfile_count(), 0)
        self.assertEqual({note['code'] for note in tools.notes}, {'note_redact_metadata', 'note_redact_attachments', 'note_redact_bookmarks'})

    def test_the_author_is_gone_from_every_kind_of_pdf(self):
        for packed in (0, 1):
            source = self.path(f'packed{packed}.pdf')
            with pymupdf.open() as doc:
                doc.new_page().insert_text((72, 100), 'Pacjent: Zenon Kowalczyk')
                doc.set_metadata({'title': 'Zenon Kowalczyk', 'author': 'Zenon Kowalczyk'})
                doc.xref_set_key(int(doc.xref_get_key(-1, 'Info')[1].split()[0]), 'Company', '(Zenon Kowalczyk)')
                doc.save(source, garbage=4, deflate=True, use_objstms=packed)
            for tool, options in (
                ('metadata', {'strip': True}), ('compress', {'mode': 'lossless', 'strip_metadata': True}),
                ('edit', {'ops': [{'type': 'redact', 'page': 0, 'rect': [60, 85, 300, 105]}]}),
                ('edit', {'ops': [{'type': 'sanitize', 'options': {'metadata': True}}]}),
            ):
                with self.subTest(tool=tool, packed=packed, options=options), pymupdf.open(self.run_tool(tool, [source], **options)) as doc:
                    self.assertFalse(any(doc.metadata[key] for key in ('title', 'author')))
                    self.assertFalse([xref for xref in range(1, doc.xref_length()) if 'Kowalczyk' in doc.xref_object(xref)])

    def test_changed_metadata_removes_old_xmp(self):
        source = make_pdf(self.path('a.pdf'), title='Old', xmp=True)
        with pymupdf.open(self.run_tool('metadata', [source], author='New author')) as doc:
            self.assertEqual(doc.metadata['author'], 'New author')
            self.assertEqual(doc.metadata['title'], 'Old')
            self.assertNotIn('Old author', doc.get_xml_metadata())

    def test_extracted_image_keeps_transparency(self):
        buffer = io.BytesIO()
        picture = Image.new('RGBA', (64, 64), (200, 0, 0, 255))
        picture.paste((0, 0, 0, 0), (0, 0, 32, 64))
        picture.save(buffer, 'PNG')
        source = self.path('a.pdf')
        with pymupdf.open() as doc:
            doc.new_page().insert_image(pymupdf.Rect(50, 50, 200, 200), stream=buffer.getvalue())
            doc.save(source)
        with zipfile.ZipFile(self.run_tool('extract_images', [source])) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 1)
            with Image.open(io.BytesIO(archive.read(names[0]))) as image:
                self.assertEqual(image.mode, 'RGBA')
                self.assertEqual(image.getpixel((5, 5))[3], 0)
                self.assertEqual(image.getpixel((60, 5)), (200, 0, 0, 255))

    def test_released_preview_can_be_deleted(self):
        source = make_pdf(self.path('a.pdf'))
        cache = DocumentCache()
        with cache.lock:
            self.assertIs(cache.get(source, pymupdf.open), cache.get(source, pymupdf.open))
        cache.release(source)
        os.remove(source)
        self.assertFalse(os.path.exists(source))


if __name__ == '__main__':
    unittest.main()
