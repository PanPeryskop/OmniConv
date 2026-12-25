import contextlib
import csv
import functools
import logging
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from lxml import etree

from . import markdown_doc, office, office_text, pdf_health, story_pdf
from .converter import BaseConverter
from .formats import DOCUMENT_GROUPS, INPUTS, OUTPUTS, group_of, split_target
from .notebooks import reader as notebook_reader, writing as notebook_writing
from .office_links import UnsafeDocument
from .open_docs import odf, plain_text, rtf_reader, rtf_tokens
from .sheets.convert import convert_sheet
from .sheets.writing import csv_cell
from .web import browser, drawing, page_copy
from ..utils.language import guess_language
from ..utils.exceptions import (
    CodedError,
    ConversionError,
    InvalidPasswordError,
    PasswordRequiredError,
    UnsupportedFormatError,
)

logger = logging.getLogger(__name__)

PAGE_NAMES = {'pl': 'Strona', 'en': 'Page', 'de': 'Seite', 'es': 'Página'}
DAMAGED_PDF = {'FileDataError', 'EmptyFileError'}
PICTURE_DPI = 200
REPLACEABLE = ('err_office_failed', 'err_office_timeout', 'err_office_missing')


class DocumentConverter(BaseConverter):
    def convert(self, input_path: str, output_path: str, output_format: str,
                options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        options = options or {}
        output_format = output_format.lower()
        group = group_of(input_path)
        handlers = self._markdown_handlers() if group == 'markdown' else {
            name: functools.partial({'sheet': self._from_sheet, 'page': self._from_page, 'text': self._from_text, 'open': self._from_open, 'notebook': self._from_notebook, 'drawing': self._from_drawing}.get(group, self._from_office), name) for name in OUTPUTS[group]
        } if group != 'pdf' else {
            'docx': self._pdf_to_docx,
            'txt': self._pdf_to_text,
            'md': self._pdf_to_md,
            'html': self._pdf_to_html,
            'images': self._extract_images,
            'csv': self._pdf_to_csv,
            'xlsx': self._pdf_to_xlsx,
            'epub': self._pdf_to_epub,
            'cbz': self._pdf_to_cbz,
        }
        handler = handlers.get(output_format)
        if not handler:
            raise UnsupportedFormatError(output_format, sorted(handlers))
        try:
            self.report_progress(5)
            if group == 'pdf':
                with self._open_pdf(input_path, options) as doc:
                    self.note('note_pdf_damaged', pdf_health.lost_pages(doc))
            result = handler(input_path, output_path, options)
        except (CodedError, ConversionError):
            self._discard(output_path)
            raise
        except Exception as e:
            self._discard(output_path)
            raise self._translate_error(e, options.get('password'))
        if not result:
            self._discard(output_path)
            return None
        self.report_progress(100)
        return result

    def _markdown_handlers(self):
        return {
            'pdf': self._md_to_pdf,
            'docx': self._md_to_docx,
            'html': self._md_to_html,
            'txt': self._md_to_text,
            'epub': self._md_to_epub,
        }

    def _from_sheet(self, output_format, input_path, output_path, options):
        self.report_progress(20)
        result, notes = convert_sheet(input_path, output_path, output_format, options, lambda: self.is_cancelled)
        for code, count in notes:
            self.note(code, count)
        return result

    def _from_page(self, output_format, input_path, output_path, options):
        page = page_copy.load(input_path)
        self.note('note_page_files', page.outside)
        self.report_progress(30)
        return self._print_or_write(output_format, page, page.whole, page.title or self._title(output_path, options), output_path, options)

    def _print_or_write(self, output_format, page, whole, title, output_path, options):
        if output_format == 'pdf':
            printed = browser.print_page(whole, output_path, lambda: self.is_cancelled)
            if printed or printed is None:
                return output_path if printed else None
            self.note('note_page_layout')
        return self._from_body(output_format, page.body, title, output_path, options)

    def _from_text(self, output_format, input_path, output_path, options):
        text, sure = plain_text.read_text(input_path)
        self.note('note_encoding_guess', not sure)
        self.report_progress(30)
        if output_format == 'txt':
            return self._write(output_path, text)
        if output_format == 'docx':
            return plain_text.write_docx(text, output_path)
        if output_format == 'md':
            return self._write(output_path, plain_text.as_markdown(text))
        if output_format == 'epub':
            markdown_doc.write_epub(plain_text.as_markdown(text), output_path, self._title(output_path, options))
            return output_path
        body = plain_text.as_html(text)
        if output_format == 'html':
            return self._write(output_path, markdown_doc.page_of(body, self._title(output_path, options)))
        return story_pdf.write_pdf(body, output_path, lambda: self.is_cancelled)

    def _from_open(self, output_format, input_path, output_path, options):
        extension = office.extension(input_path)
        if office.engine_for(extension):
            try:
                if output_format == 'docx' and extension != 'odp':
                    self.report_progress(30)
                    with tempfile.TemporaryDirectory(prefix='omniconv_text_') as folder:
                        made = office.modern_copy(input_path, folder, lambda: self.is_cancelled)
                        return made and shutil.copyfile(made, output_path)
                return self._from_office(output_format, input_path, output_path, options)
            except office.OfficeError as error:
                if error.code not in REPLACEABLE:
                    raise
                logger.warning('A document was read without its program: %s', error.code)
                self.notes = []
        office.check_package(input_path)
        try:
            body = rtf_reader.rtf_html(rtf_tokens.cleaned(Path(input_path).read_bytes())) if extension == 'rtf' else odf.open_html(input_path)
        except PermissionError as error:
            raise office.OfficeError('The file is password protected', code='err_office_password') from error
        except (UnsafeDocument, zipfile.BadZipFile, etree.XMLSyntaxError, KeyError) as error:
            raise office.OfficeError(str(error), code='err_office_damaged') from error
        self.report_progress(40)
        if output_format in ('pdf', 'docx'):
            self.note('note_simple_layout')
        return self._from_body(output_format, body, self._title(output_path, options), output_path, options)

    def _from_drawing(self, output_format, input_path, output_path, options):
        self.report_progress(20)
        with tempfile.TemporaryDirectory(prefix='omniconv_drawing_') as folder:
            made, simple, outside = drawing.convert(input_path, output_path, output_format, options, Path(folder), lambda: self.is_cancelled)
        self.note('note_drawing_simple', int(simple))
        self.note('note_page_files', outside)
        return made

    def _from_notebook(self, output_format, input_path, output_path, options):
        notebook = notebook_reader.read_notebook(input_path)
        if not any(cell.source.strip() or cell.outputs for cell in notebook.cells):
            raise ConversionError('The notebook is empty', code='err_document_empty')
        if output_format == 'py':
            return self._write(output_path, notebook_writing.as_python(notebook))
        self.note('note_widgets', sum(notebook_writing.lost(output) for cell in notebook.cells for output in cell.outputs))
        if output_format == 'md':
            return self._write(output_path, notebook_writing.as_markdown(notebook))
        title = notebook.title or self._title(output_path, options)
        page = page_copy.load_text(notebook_writing.page(notebook, title))
        self.note('note_page_files', page.outside)
        self.report_progress(30)
        whole = page.whole
        formulas = notebook_writing.has_formulas(notebook)
        if output_format == 'docx':
            self.note('note_formulas_text', int(formulas))
        elif formulas or notebook_writing.has_wide_table(notebook):
            ready = browser.prepared(notebook_writing.with_marks(whole), formulas, lambda: self.is_cancelled)
            if ready is None:
                return None
            self.note('note_formulas_text', int(formulas and not ready))
            whole = page_copy.load_text(ready).whole if ready else whole
            self.report_progress(60)
        if output_format == 'html':
            return self._write(output_path, whole)
        return self._print_or_write(output_format, page, whole, title, output_path, options)

    def _from_office(self, output_format, input_path, output_path, options):
        extension = office.extension(input_path)
        if output_format == 'pdf' and extension == 'epub':
            return self._book_to_pdf(input_path, output_path)
        if output_format == 'pdf' and office.engine_for(extension):
            self.report_progress(30)
            return office.to_pdf(input_path, output_path, lambda: self.is_cancelled)
        with tempfile.TemporaryDirectory(prefix='omniconv_text_') as folder:
            source = office.modern_copy(input_path, folder, lambda: self.is_cancelled) if extension != 'epub' else input_path
            if not source or self.is_cancelled:
                return None
            self.report_progress(40)
            title, body = self._office_html(source, extension)
            if output_format == 'pdf':
                self.note('note_simple_layout')
            return self._from_body(output_format, body, title or self._title(output_path, options), output_path, options)

    def _from_body(self, output_format, body, title, output_path, options):
        if not re.sub(r'<[^>]+>', '', body).strip() and '<img' not in body:
            raise ConversionError('The document has no text', code='err_document_empty')
        self.report_progress(70)
        images = output_format in ('html', 'docx', 'epub', 'pdf')
        if images:
            body, skipped = office_text.readable_images(body)
            self.note('note_images_unreadable', skipped)
        if output_format == 'html':
            return self._write(output_path, markdown_doc.page_of(body, title))
        if self.is_cancelled:
            return None
        if output_format == 'md':
            self.note('note_images', body.count('<img'))
        text = office_text.as_markdown(office_text.guarded(body), images)
        text = markdown_doc.FORMULA.sub(lambda found: found[0].replace('\\_', '_').replace('\\*', '*'), text)
        if output_format == 'md':
            return self._write(output_path, text)
        with tempfile.TemporaryDirectory(prefix='omniconv_text_') as folder:
            return self._markdown_handlers()[output_format](self._write(os.path.join(folder, 'text.md'), text), output_path, {**options, 'title': title})

    @staticmethod
    def _office_html(source, extension):
        if extension == 'epub':
            return office_text.book_html(source)
        if extension in office.SLIDE_FORMATS:
            return '', office_text.slides_html(source)
        return '', office_text.docx_html(source)

    def _book_to_pdf(self, input_path, output_path):
        import pymupdf
        office_text.open_book(input_path).close()
        with pymupdf.open(input_path) as book:
            book.layout(rect=pymupdf.paper_rect('a4'), fontsize=11)
            self.report_progress(30)
            outline = book.get_toc()
            data = book.convert_to_pdf()
        if self.is_cancelled:
            return None
        with pymupdf.open('pdf', data) as result:
            result.set_toc(self._nested_outline(outline))
            result.save(output_path, garbage=3, deflate=True)
        return output_path

    @staticmethod
    def _nested_outline(outline):
        entries, depth = [], 0
        for level, title, page in outline:
            if page > 0:
                depth = min(level, depth + 1)
                entries.append([depth, title, page])
        return entries

    @staticmethod
    def _title(output_path, options):
        return options.get('title') or os.path.splitext(os.path.basename(output_path))[0]

    @staticmethod
    def _write(path, text):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return path

    @staticmethod
    def _discard(path: str) -> None:
        with contextlib.suppress(OSError):
            os.remove(path)

    @staticmethod
    def _translate_error(error: Exception, password: Optional[str]) -> ConversionError:
        name = type(error).__name__
        text = f'{name} {error}'.lower()
        if 'password' in text or 'encrypted' in text:
            return InvalidPasswordError() if password else PasswordRequiredError()
        if name in DAMAGED_PDF:
            return ConversionError('The PDF could not be opened', code='err_pdf_damaged')
        return ConversionError(str(error) or name)

    @staticmethod
    @contextlib.contextmanager
    def _open_pdf(path: str, options: Dict[str, Any]):
        import pymupdf
        with pymupdf.open(path) as doc:
            if not doc.is_pdf:
                raise ConversionError('This file is not a PDF', code='err_pdf_not_pdf')
            if doc.needs_pass:
                password = options.get('password')
                if not password:
                    raise PasswordRequiredError()
                if not doc.authenticate(password):
                    raise InvalidPasswordError()
            yield doc

    def _pages(self, doc) -> Iterator:
        for index, page in enumerate(doc):
            if self.is_cancelled:
                return
            yield index, page
            self.report_progress(5 + int((index + 1) / doc.page_count * 85))

    def _check_text(self, doc, needed=False):
        found, pictures = False, 0
        for page in doc:
            has_text = bool(page.get_text().strip())
            found = found or has_text
            pictures += not has_text and bool(page.get_images())
        if needed and not found:
            if pictures:
                raise ConversionError('This PDF is a scan without text', code='err_pdf_no_text')
            raise ConversionError('The document has no text', code='err_document_empty')
        self.note('note_pages_no_text', pictures)

    def _pdf_to_docx(self, input_path, output_path, options):
        with self._open_pdf(input_path, options) as doc:
            self._check_text(doc)
        document, failed = self._docx_pass(input_path, options.get('password'), 10, 75)
        if failed and not self.is_cancelled:
            with tempfile.TemporaryDirectory(prefix='omniconv_docx_') as folder:
                flat = self._with_pictures(input_path, options, failed, os.path.join(folder, 'pages.pdf'))
                document, lost = self._docx_pass(flat, None, 75, 95)
            self.note('note_pages_lost', len(lost))
            self.note('note_pages_as_pictures', len(set(failed) - set(lost)))
        if self.is_cancelled:
            return None
        document.save(output_path)
        return output_path

    def _docx_pass(self, path, password, start, end):
        from docx import Document
        from pdf2docx import Converter
        converter = Converter(path, password=password)
        failed = []
        try:
            settings = converter.default_settings
            converter.load_pages()
            converter.parse_document(**settings)
            document, pages = Document(), list(converter.pages)
            for index, page in enumerate(pages):
                if self.is_cancelled:
                    break
                try:
                    page.parse(**settings)
                    page.make_docx(document)
                except Exception as error:
                    logger.warning('Page %s could not be rebuilt: %s', index + 1, type(error).__name__)
                    failed.append(index)
                self.report_progress(start + int((index + 1) / max(1, len(pages)) * (end - start)))
            return document, failed
        finally:
            converter.close()

    def _with_pictures(self, path, options, pages, target):
        import pymupdf
        with self._open_pdf(path, options) as doc, pymupdf.open() as result:
            for index, page in enumerate(doc):
                if index in pages:
                    result.new_page(width=page.rect.width, height=page.rect.height).insert_image(
                        page.rect, stream=page.get_pixmap(dpi=PICTURE_DPI).tobytes('jpg'))
                else:
                    result.insert_pdf(doc, from_page=index, to_page=index)
            result.save(target)
        return target

    def _pdf_to_text(self, input_path, output_path, options):
        with self._open_pdf(input_path, options) as doc:
            self._check_text(doc, needed=True)
            blocks = [page.get_text() for _, page in self._pages(doc)]
        if self.is_cancelled:
            return None
        with open(output_path, 'w', encoding='utf-8') as handle:
            handle.write('\n\n'.join(blocks))
        return output_path

    def _pdf_to_md(self, input_path, output_path, options):
        lines: List[str] = []
        pictures = 0
        with self._open_pdf(input_path, options) as doc:
            self._check_text(doc, needed=True)
            for _, page in self._pages(doc):
                for block in page.get_text('dict')['blocks']:
                    if block['type'] == 0:
                        lines.extend(self._markdown_lines(block))
                        lines.append('')
                    pictures += block['type'] == 1
        self.note('note_images', pictures)
        if self.is_cancelled:
            return None
        with open(output_path, 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(lines))
        return output_path

    @staticmethod
    def _markdown_lines(block) -> Iterator[str]:
        for line in block['lines']:
            text = ''.join(span['text'] for span in line['spans']).strip()
            if not text:
                continue
            size = max(span['size'] for span in line['spans'] if span['text'].strip())
            prefix = '# ' if size > 18 else '## ' if size > 14 else '### ' if size > 12 else ''
            yield prefix + text

    def _pdf_to_html(self, input_path, output_path, options):
        with self._open_pdf(input_path, options) as doc:
            self._check_text(doc)
            parts = [page.get_text('html') for _, page in self._pages(doc)]
        if self.is_cancelled:
            return None
        with open(output_path, 'w', encoding='utf-8') as handle:
            handle.write(f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>{"<hr>".join(parts)}</body></html>')
        return output_path

    def _extract_images(self, input_path, output_path, options):
        archive_path = output_path if output_path.endswith('.zip') else f'{os.path.splitext(output_path)[0]}_images.zip'
        count = 0
        try:
            with self._open_pdf(input_path, options) as doc, zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_STORED) as archive:
                for index, page in self._pages(doc):
                    for number, image in enumerate(page.get_images(), 1):
                        try:
                            extension, data = self._image_bytes(doc, image)
                        except Exception as error:
                            logger.warning('An image on page %s could not be read: %s', index + 1, error)
                            continue
                        archive.writestr(f'page{index + 1}_img{number}.{extension}', data)
                        count += 1
        except BaseException:
            self._discard(archive_path)
            raise
        if self.is_cancelled or not count:
            self._discard(archive_path)
        if self.is_cancelled:
            return None
        if not count:
            raise ConversionError('No images found in this PDF', code='err_pdf_no_images')
        return archive_path

    @staticmethod
    def _image_bytes(doc, image):
        import pymupdf
        xref, mask = image[0], image[1]
        if mask:
            with contextlib.suppress(Exception):
                picture = pymupdf.Pixmap(doc, xref)
                if picture.colorspace and picture.colorspace.n > 3:
                    picture = pymupdf.Pixmap(pymupdf.csRGB, picture)
                if picture.alpha:
                    picture = pymupdf.Pixmap(picture, 0)
                return 'png', pymupdf.Pixmap(picture, pymupdf.Pixmap(doc, mask)).tobytes('png')
        data = doc.extract_image(xref)
        return data['ext'], data['image']

    def _tables(self, input_path, options) -> Optional[List[list]]:
        import pdfplumber
        with self._open_pdf(input_path, options):
            pass
        tables: List[list] = []
        with pdfplumber.open(input_path, password=options.get('password')) as pdf:
            total = len(pdf.pages)
            for index, page in enumerate(pdf.pages):
                if self.is_cancelled:
                    return None
                tables.extend(table for table in page.extract_tables() if any(any(row) for row in table))
                page.close()
                self.report_progress(5 + int((index + 1) / total * 85))
        if not tables:
            raise ConversionError('No tables found in this PDF', code='err_pdf_no_tables')
        return tables

    def _pdf_to_csv(self, input_path, output_path, options):
        tables = self._tables(input_path, options)
        if tables is None:
            return None
        with open(output_path, 'w', newline='', encoding='utf-8-sig') as handle:
            writer = csv.writer(handle)
            for table in tables:
                writer.writerows([csv_cell(cell) for cell in row] for row in table)
        return output_path

    def _pdf_to_xlsx(self, input_path, output_path, options):
        import openpyxl
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
        tables = self._tables(input_path, options)
        if tables is None:
            return None
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        row_index = 1
        for table in tables:
            for row in table:
                for column, value in enumerate(row, 1):
                    if value:
                        cell = sheet.cell(row=row_index, column=column)
                        cell.value = ILLEGAL_CHARACTERS_RE.sub('', str(value))
                        cell.data_type = 's'
                row_index += 1
            row_index += 2
        workbook.save(output_path)
        return output_path

    def _pdf_to_epub(self, input_path, output_path, options):
        from ebooklib import epub
        book = epub.EpubBook()
        chapters = []
        with self._open_pdf(input_path, options) as doc:
            self._check_text(doc)
            meta = doc.metadata or {}
            sample = ' '.join(doc[index].get_text() for index in range(min(5, doc.page_count)))
            language = guess_language(sample, (doc.language or 'und').split('-')[0])
            outline = [(title, page) for _, title, page in doc.get_toc() if 0 < page <= doc.page_count and title.strip()]
            book.set_identifier(f'id_{os.path.basename(input_path)}')
            book.set_title((meta.get('title') or '').strip() or self._title(output_path, options))
            book.set_language(language)
            if (meta.get('author') or '').strip():
                book.add_author(meta['author'].strip())
            for index, page in self._pages(doc):
                title = f'{PAGE_NAMES.get(language, "")} {index + 1}'.strip()
                chapter = epub.EpubHtml(title=title, file_name=f'page_{index + 1}.xhtml', lang=language)
                chapter.content = page.get_text('html')
                book.add_item(chapter)
                chapters.append(chapter)
        if self.is_cancelled:
            return None
        links = [(title, chapters[page - 1]) for title, page in outline] or [(chapter.title, chapter) for chapter in chapters]
        book.toc = tuple(epub.Link(chapter.file_name, title, f'entry_{n}') for n, (title, chapter) in enumerate(links, 1))
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = ['nav'] + chapters
        epub.write_epub(output_path, book, {})
        return output_path

    def _pdf_to_cbz(self, input_path, output_path, options):
        import pymupdf
        with self._open_pdf(input_path, options) as doc, zipfile.ZipFile(output_path, 'w', zipfile.ZIP_STORED) as archive:
            for index, page in self._pages(doc):
                archive.writestr(f'{index:04d}.jpg', page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes('jpg'))
        return None if self.is_cancelled else output_path

    def _md_to_pdf(self, input_path, output_path, options):
        body = markdown_doc.render(markdown_doc.read_markdown(input_path))
        self.note('note_images_missing', markdown_doc.missing_images(body))
        return story_pdf.write_pdf(body, output_path, lambda: self.is_cancelled)

    def _md_to_docx(self, input_path, output_path, options):
        self.note('note_images_missing', markdown_doc.write_docx(markdown_doc.read_markdown(input_path), output_path))
        return output_path

    def _md_to_html(self, input_path, output_path, options):
        body = markdown_doc.render(markdown_doc.read_markdown(input_path))
        self.note('note_images_missing', markdown_doc.missing_images(body, online=True))
        self._write(output_path, markdown_doc.page_of(body, self._title(output_path, options)))
        return output_path

    def _md_to_epub(self, input_path, output_path, options):
        text = markdown_doc.read_markdown(input_path)
        heading = next((title for level, title in markdown_doc.outline(text)['headings'] if level == 1), None)
        markdown_doc.write_epub(text, output_path, heading or self._title(output_path, options))
        self.note('note_images_missing', markdown_doc.missing_images(markdown_doc.render(text)))
        return output_path

    def _md_to_text(self, input_path, output_path, options):
        with open(output_path, 'w', encoding='utf-8') as handle:
            handle.write(markdown_doc.plain_text(markdown_doc.read_markdown(input_path)))
        return output_path

    @staticmethod
    def get_supported_input_formats() -> set:
        return {extension for group in DOCUMENT_GROUPS for extension in INPUTS[group]}

    @staticmethod
    def get_supported_output_formats() -> set:
        return {fmt for group in DOCUMENT_GROUPS for fmt in OUTPUTS[group] if not split_target(fmt)[0]}
