import io
import os
import re
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import pymupdf
from PIL import Image

from app.services import pdf_extras
from app.services.compressor import CompressionError, PdfCompressor
from app.services.document import DocumentConverter
from app.services.pdf_tools import PdfToolError, PdfTools
from app.utils import pdf_lock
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


def noisy_picture(seed, size=(900, 1200)):
    buffer = io.BytesIO()
    Image.effect_noise(size, 60 + seed).convert('RGB').save(buffer, 'JPEG', quality=95)
    return buffer.getvalue()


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

    def with_attachment(self, name, content, tree=False, language='pl', labels=None):
        path = self.path(name)
        with pymupdf.open() as doc:
            for number in range(3):
                page = doc.new_page()
                page.insert_text((72, 72), f'Page {number + 1}')
                page.insert_image(pymupdf.Rect(72, 100, 500, 700), stream=noisy_picture(number))
            doc.embfile_add('faktura.xml', content, filename='faktura.xml', ufilename='faktura.xml')
            catalog = doc.pdf_catalog()
            _, files = doc.xref_get_key(catalog, 'Names/EmbeddedFiles/Names')
            shared = doc.get_new_xref()
            doc.update_object(shared, files[files.index('<<'):files.rindex('>>') + 2])
            doc.xref_set_key(catalog, 'AF', f'[{shared} 0 R]')
            doc.xref_set_key(catalog, 'Names/EmbeddedFiles', f'<</Names[(faktura.xml) {shared} 0 R]>>')
            if tree:
                node = doc.get_new_xref()
                doc.update_object(node, f'<</Limits[(faktura.xml)(faktura.xml)]/Names[(faktura.xml) {shared} 0 R]>>')
                doc.xref_set_key(catalog, 'Names/EmbeddedFiles', f'<</Kids[{node} 0 R]>>')
            doc.xref_set_key(catalog, 'Lang', f'({language})')
            if labels:
                doc.set_page_labels(labels)
            doc.save(path)
        return path

    def attached(self, path):
        with pymupdf.open(path) as doc:
            linked = len(pdf_extras.related_files(doc))
            return dict(pdf_extras.Extras(doc).contents()), linked, doc.xref_get_key(doc.pdf_catalog(), 'Lang')[1], [page.get_label() for page in doc]

    def test_attachments_survive_every_tool_that_rebuilds_the_file(self):
        roman = [{'startpage': 0, 'prefix': '', 'style': 'r', 'firstpagenum': 1}, {'startpage': 1, 'prefix': 'A-', 'style': 'D', 'firstpagenum': 5}]
        for tree in (False, True):
            first = self.with_attachment('a.pdf', b'<first/>', tree, 'pl-PL', roman)
            second = self.with_attachment('b.pdf', b'<second/>', tree, 'pl-PL')
            swapped = [{'src': 0, 'index': 2}, {'blank': True}, {'src': 0, 'index': 0}]
            both = {'faktura.xml': b'<first/>', 'faktura (2).xml': b'<second/>'}
            for tool, paths, options, expected in (
                ('compress', [first], {'mode': 'strong'}, ({'faktura.xml': b'<first/>'}, 1, 'pl-PL', ['i', 'A-5', 'A-6'])),
                ('merge', [first, second], {}, (both, 2, 'pl-PL', ['i', 'A-5', 'A-6', '1', '2', '3'])),
                ('organize', [first], {'pages': swapped}, ({'faktura.xml': b'<first/>'}, 1, 'pl-PL', ['A-6', '', 'i'])),
                ('organize', [first, second], {'pages': [{'src': 1, 'index': 1}, {'src': 0, 'index': 1}]}, (both, 2, 'pl-PL', ['2', 'A-5'])),
                ('edit', [first], {'ops': [{'type': 'page', 'action': 'move', 'page': 2, 'to': 0}]}, ({'faktura.xml': b'<first/>'}, 1, 'pl-PL', ['A-6', 'i', 'A-5'])),
            ):
                with self.subTest(tool=tool, tree=tree, files=len(paths)):
                    self.assertEqual(self.attached(self.run_tool(tool, paths, **options)), expected)
        with mock.patch.object(PdfCompressor, 'find_ghostscript', return_value=None):
            self.assertEqual(self.attached(self.run_tool('compress', [first], mode='strong'))[0], {'faktura.xml': b'<first/>'})

    def test_merged_files_in_two_languages_have_none(self):
        merged = self.run_tool('merge', [self.with_attachment('a.pdf', b'1'), self.with_attachment('b.pdf', b'2', language='de')])
        self.assertEqual(self.attached(merged)[2], 'null')

    def test_split_says_where_the_attachments_are(self):
        source = self.with_attachment('a.pdf', b'<first/>')
        tools = PdfTools()
        with zipfile.ZipFile(tools.run('split', [source], self.path('parts'), {'mode': 'every'})) as archive:
            self.assertEqual(archive.namelist(), ['parts_1.pdf', 'parts_2.pdf', 'parts_3.pdf', 'attachments/faktura.xml'])
            self.assertEqual(archive.read('attachments/faktura.xml'), b'<first/>')
        self.assertEqual(tools.notes, [{'code': 'note_pdf_attachments_zip', 'count': 1}])
        tools = PdfTools()
        self.assertEqual(self.attached(tools.run('split', [source], self.path('cut'), {'mode': 'extract', 'ranges': '2'}))[0], {})
        self.assertEqual(tools.notes, [{'code': 'note_pdf_attachments_left', 'count': 1}])
        tools = PdfTools()
        self.assertEqual(len(self.attached(tools.run('split', [source], self.path('whole'), {'mode': 'every_n', 'n': 9}))[0]), 1)
        self.assertEqual(tools.notes, [])

    def test_removed_attachments_leave_nothing_in_the_file(self):
        for tree in (False, True):
            source = self.with_attachment('a.pdf', b'<secret/>' * 5, tree)
            for name, op in (('redact', {'type': 'redact', 'page': 0, 'rect': [60, 60, 200, 80]}), ('sanitize', {'type': 'sanitize', 'options': {'attachments': True}})):
                with self.subTest(op=name, tree=tree):
                    result = self.run_tool('edit', [source], ops=[op])
                    self.assertEqual(self.attached(result)[:2], ({}, 0))
                    with pymupdf.open(result) as doc:
                        streams = [doc.xref_stream(xref) for xref in range(1, doc.xref_length()) if doc.xref_is_stream(xref)]
                    self.assertFalse(any(b'<secret/>' in stream for stream in streams))

    def damaged(self, share=0.6):
        whole = self.path('whole.pdf')
        with pymupdf.open() as doc:
            for number in range(10):
                page = doc.new_page()
                page.insert_text((72, 72), f'Page {number + 1}')
                page.insert_image(pymupdf.Rect(72, 100, 500, 700), stream=noisy_picture(number))
            doc.save(whole, deflate=True)
        with open(whole, 'rb') as handle:
            data = handle.read()
        cut, small_fault = self.path('cut.pdf'), self.path('fault.pdf')
        with open(cut, 'wb') as handle:
            handle.write(data[:int(len(data) * share)])
        with open(small_fault, 'wb') as handle:
            handle.write(re.sub(rb'startxref\s+\d+', b'startxref\n7', data))
        return cut, small_fault

    def test_missing_pages_are_counted_and_small_faults_are_not(self):
        cut, small_fault = self.damaged()
        lost = PdfTools.info(cut)['lost_pages']
        self.assertIn(lost, (4, 5))
        self.assertEqual(PdfTools.info(small_fault)['lost_pages'], 0)
        for tool, paths, options, expected in (
            ('watermark', [cut], {'text': 'x'}, lost), ('merge', [cut, cut], {}, lost * 2), ('compress', [cut], {'mode': 'lossless'}, lost),
            ('unlock', [cut], {}, lost), ('watermark', [small_fault], {'text': 'x'}, 0),
        ):
            with self.subTest(tool=tool, expected=expected):
                tools = PdfTools()
                tools.run(tool, paths, self.path(f'damaged_{tool}'), options)
                self.assertEqual([note['count'] for note in tools.notes if note['code'] == 'note_pdf_damaged'], [expected] if expected else [])
        for path, expected in ((cut, [lost]), (small_fault, [])):
            converter = DocumentConverter()
            converter.convert(path, self.path('text.txt'), 'txt')
            self.assertEqual([note['count'] for note in converter.notes if note['code'] == 'note_pdf_damaged'], expected)

    def test_a_cut_file_can_still_be_merged_and_arranged(self):
        cut, _ = self.damaged(0.4)
        for tool, paths, options, pages in (
            ('merge', [cut, cut], {}, 20), ('organize', [cut], {'pages': [{'src': 0, 'index': 9}, {'src': 0, 'index': 0}]}, 2),
            ('split', [cut], {'mode': 'extract', 'ranges': '1-10'}, 10), ('page_numbers', [cut], {}, 10),
        ):
            with self.subTest(tool=tool), pymupdf.open(self.run_tool(tool, paths, **options)) as doc:
                self.assertEqual(doc.page_count, pages)
                self.assertTrue(any('Page 1' in page.get_text() for page in doc))

    def test_a_pdf_without_any_page_is_damaged(self):
        path = self.path('nothing.pdf')
        with open(path, 'wb') as handle:
            handle.write(b'%PDF-1.7\n1 0 obj\n<</Type/Catalog>>\nendobj\n')
        for call in (PdfTools.info, PdfTools.open):
            with self.assertRaises(PdfToolError) as caught:
                call(path)
            self.assertEqual(caught.exception.code, 'err_pdf_damaged')

    def test_a_web_page_named_pdf_is_refused_everywhere(self):
        fake = self.path('fake.pdf')
        with open(fake, 'w', encoding='utf-8') as handle:
            handle.write('<!DOCTYPE html><html><body><h1>Log in</h1></body></html>')
        real = make_pdf(self.path('real.pdf'))
        page = [{'src': 0, 'index': 0}]
        for tool, paths, options in (
            ('compress', [fake], {}), ('merge', [real, fake], {}), ('split', [fake], {}), ('organize', [real, fake], {'pages': page}),
            ('protect', [fake], {'password': 'sekret'}), ('unlock', [fake], {}), ('watermark', [fake], {'text': 'x'}), ('page_numbers', [fake], {}),
            ('metadata', [fake], {'title': 'x'}), ('extract_images', [fake], {}), ('to_images', [fake], {}), ('edit', [fake], {'ops': []}),
        ):
            with self.subTest(tool=tool), self.assertRaises(PdfToolError if tool != 'compress' else CompressionError) as caught:
                self.run_tool(tool, paths, **options)
            self.assertEqual(caught.exception.code, 'err_pdf_not_pdf')
        for call in (PdfTools.info, lambda path: DocumentConverter().convert(path, self.path('x.docx'), 'docx')):
            with self.assertRaises(Exception) as caught:
                call(fake)
            self.assertEqual(caught.exception.code, 'err_pdf_not_pdf')

    def test_a_wanted_size_is_used_up_instead_of_losing_quality(self):
        source = self.path('scans.pdf')
        with pymupdf.open() as doc:
            for number in range(3):
                page = doc.new_page()
                page.insert_image(page.rect, stream=noisy_picture(number, (2480, 3508)))
            doc.save(source)
        for ghostscript in (True, False):
            if ghostscript and not PdfCompressor.find_ghostscript():
                continue
            with mock.patch.object(PdfCompressor, 'find_ghostscript', **({'wraps': PdfCompressor.find_ghostscript} if ghostscript else {'return_value': None})):
                sizes = []
                for share in (0.45, 0.3):
                    target = os.path.getsize(source) * share / 1024 / 1024
                    compressor = PdfCompressor()
                    compressor.compress(source, self.path('small.pdf'), target, {'mode': 'target'})
                    sizes.append(os.path.getsize(self.path('small.pdf')))
                    with self.subTest(ghostscript=ghostscript, share=share):
                        self.assertTrue(compressor.info['target_reached'])
                if ghostscript:
                    self.assertGreater(sizes[0], sizes[1] * 1.2)

    def everything_in(self, path):
        with pymupdf.open(path) as doc:
            streams = [doc.xref_stream(xref) for xref in range(1, doc.xref_length()) if doc.xref_is_stream(xref)]
            objects = [doc.xref_object(xref).encode() for xref in range(1, doc.xref_length())]
        with open(path, 'rb') as handle:
            return b'\n'.join([handle.read(), *streams, *objects])

    def test_removed_content_is_not_left_in_the_file(self):
        source = self.path('private.pdf')
        with pymupdf.open() as doc:
            for text in ('Page one', 'Kowalczyk'):
                doc.new_page().insert_text((72, 100), text)
            doc.set_toc([[1, 'Start', 1], [1, 'Kowalczyk', 2]])
            doc.set_metadata({'author': 'Kowalczyk'})
            doc.save(source, deflate=False)
        hidden = (b'Kowalczyk', b'Kowalczyk'.hex().encode(), b'Kowalczyk'.hex().upper().encode())
        self.assertTrue(any(word in self.everything_in(source) for word in hidden))
        with pymupdf.open(source) as doc:
            doc.set_metadata({})
            doc.save(self.path('nameless.pdf'), deflate=False)
        nameless = self.path('nameless.pdf')
        redact = {'type': 'redact', 'page': 1, 'rect': [60, 80, 300, 110]}
        for tool, path, options in (
            ('edit', source, {'ops': [redact]}), ('edit', nameless, {'ops': [{'type': 'page', 'action': 'delete', 'page': 1}]}),
            ('organize', nameless, {'pages': [{'src': 0, 'index': 0}]}), ('split', nameless, {'mode': 'extract', 'ranges': '1'}),
        ):
            with self.subTest(tool=tool, path=os.path.basename(path)):
                left = self.everything_in(self.run_tool(tool, [path], **options))
                self.assertFalse([word for word in hidden if word in left])

    def test_tools_that_remove_data_clean_the_file_fully(self):
        source = make_pdf(self.path('a.pdf'), title='Old')
        save, seen = pymupdf.Document.save, []
        with mock.patch.object(pymupdf.Document, 'save', lambda doc, *args, **options: (seen.append(options['garbage']), save(doc, *args, **options))[1]):
            for tool, options in (
                ('edit', {'ops': [{'type': 'redact', 'page': 0, 'rect': [60, 60, 200, 80]}]}), ('edit', {'ops': [{'type': 'sanitize', 'options': {'metadata': True}}]}),
                ('metadata', {'strip': True}), ('metadata', {'title': 'New'}), ('compress', {'mode': 'lossless', 'strip_metadata': True}),
            ):
                with self.subTest(tool=tool, options=options):
                    seen.clear()
                    self.run_tool(tool, [source], **options)
                    self.assertTrue(seen and min(seen) >= 3)

    def test_attachments_wait_for_other_work_on_pdfs(self):
        with pymupdf.open(self.with_attachment('a.pdf', b'<first/>')) as doc:
            extras = pdf_extras.Extras(doc)
            for work in (pdf_extras.embedded_files, pdf_extras.related_files, lambda source: pdf_extras.keep_files(source, extras)):
                done = threading.Event()
                with pdf_lock.pdf_lock:
                    thread = threading.Thread(target=lambda work=work, done=done: (work(doc), done.set()))
                    thread.start()
                    self.assertFalse(done.wait(0.1))
                self.assertTrue(done.wait(5))
                thread.join()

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
