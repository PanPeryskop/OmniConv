import io
import os
import tempfile
import unittest
import zipfile

import fitz
from PIL import Image

from app.services.pdf_tools import PdfTools
from app.utils.doc_cache import DocumentCache


def make_pdf(path, pages=2, toc=None, title='', xmp=False):
    with fitz.open() as doc:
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
        with fitz.open(result) as doc:
            level = doc.authenticate('sekret')
            self.assertTrue(level & 2)
            self.assertFalse(level & 4)
            self.assertFalse(doc.permissions & fitz.PDF_PERM_PRINT)
            self.assertFalse(doc.permissions & fitz.PDF_PERM_COPY)

    def test_password_still_unlocks_in_the_app(self):
        locked = self.run_tool('protect', [make_pdf(self.path('a.pdf'))], password='sekret', allow_print=False)
        with fitz.open(self.run_tool('unlock', [locked], password='sekret')) as doc:
            self.assertFalse(doc.needs_pass)

    def test_merge_keeps_bookmarks(self):
        first = make_pdf(self.path('a.pdf'), 2, [[1, 'Intro', 1], [2, 'Detail', 2]])
        second = make_pdf(self.path('b.pdf'), 3, [[1, 'Summary', 3]])
        with fitz.open(self.run_tool('merge', [first, second], names=['Raport.pdf', 'Dodatek.pdf'])) as doc:
            self.assertEqual(doc.get_toc(), [[1, 'Raport', 1], [2, 'Intro', 1], [3, 'Detail', 2], [1, 'Dodatek', 3], [2, 'Summary', 5]])

    def test_changed_metadata_removes_old_xmp(self):
        source = make_pdf(self.path('a.pdf'), title='Old', xmp=True)
        with fitz.open(self.run_tool('metadata', [source], author='New author')) as doc:
            self.assertEqual(doc.metadata['author'], 'New author')
            self.assertEqual(doc.metadata['title'], 'Old')
            self.assertNotIn('Old author', doc.get_xml_metadata())

    def test_extracted_image_keeps_transparency(self):
        buffer = io.BytesIO()
        picture = Image.new('RGBA', (64, 64), (200, 0, 0, 255))
        picture.paste((0, 0, 0, 0), (0, 0, 32, 64))
        picture.save(buffer, 'PNG')
        source = self.path('a.pdf')
        with fitz.open() as doc:
            doc.new_page().insert_image(fitz.Rect(50, 50, 200, 200), stream=buffer.getvalue())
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
            self.assertIs(cache.get(source, fitz.open), cache.get(source, fitz.open))
        cache.release(source)
        os.remove(source)
        self.assertFalse(os.path.exists(source))


if __name__ == '__main__':
    unittest.main()
