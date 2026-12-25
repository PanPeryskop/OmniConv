import logging
import os
import shutil
import tempfile

import olefile
from lxml import etree

from ...utils.exceptions import CodedError
from .. import office
from ..office_links import UnsafeDocument
from ..open_docs.odf import read_open_sheets
from ..repair import sniff
from . import page_setup, printing, writing
from .delimited import read_delimited
from .web_tables import read_web_tables
from .workbook import as_seen, read_workbook

logger = logging.getLogger(__name__)

HEAD = 64 * 1024
REPLACEABLE = ('err_office_failed', 'err_office_timeout', 'err_office_missing')
OLD_SHEETS = 'xls'


def kind_of(path):
    with open(path, 'rb') as handle:
        head = handle.read(HEAD)
    if head.startswith(olefile.MAGIC):
        kind = sniff.old_office(path)
        if kind == 'locked':
            raise CodedError('err_office_password', 'The file is password protected')
        if kind != OLD_SHEETS:
            raise CodedError('err_office_damaged', 'The file is damaged')
        return kind
    if head.startswith(b'PK'):
        return 'ods' if head[30:120].startswith(b'mimetypeapplication/vnd.oasis') or office.extension(path) == 'ods' else 'xlsx'
    if office.extension(path) in ('xlsx', 'ods'):
        raise CodedError('err_office_damaged', 'The file is damaged')
    return 'web' if sniff.WEB.match(head) or office.extension(path) == OLD_SHEETS and b'<table' in head.lower() else 'text'


class SheetFile:
    def __init__(self, path, title, folder, stopped):
        self.path, self.title, self.folder, self.stopped = path, title, folder, stopped
        self.kind = kind_of(path)
        self.notes = []

    def modern(self):
        named = os.path.join(self.folder, f'given.{self.kind}')
        shutil.copyfile(self.path, named)
        return office.modern_copy(named, self.folder, self.stopped)

    def book(self, seen=True):
        if self.kind == 'text':
            return read_delimited(self.path, self.title, office.extension(self.path) == 'tsv')
        if self.kind == 'web':
            return read_web_tables(self.path, self.title)
        if self.kind == 'ods' and not office.engine_for('ods'):
            return self.open_book()
        source = self.modern()
        book = source and read_workbook(source, self.stopped)
        if book and any(code == 'note_formulas_empty' for code, _count in book.notes):
            book = self.calculated(source) or book
        return as_seen(book) if book and seen else book

    def open_book(self):
        office.check_size_of(self.path)
        try:
            return read_open_sheets(self.path)
        except PermissionError as error:
            raise CodedError('err_office_password', 'The file is password protected') from error
        except (UnsafeDocument, etree.XMLSyntaxError, KeyError, ValueError) as error:
            raise CodedError('err_office_damaged', 'The file is damaged') from error

    def calculated(self, source):
        if not office.engine_for('xlsx'):
            return None
        try:
            made = office.OFFICE.convert(source, os.path.join(self.folder, 'calculated.xlsx'), self.stopped)
            return made and read_workbook(made, self.stopped)
        except (CodedError, office.OfficeError) as error:
            logger.warning('Formulas without values could not be calculated: %s', error.code)
            return None

    def with_program(self, target):
        source = self.modern()
        if not source or self.stopped():
            return None
        ready = os.path.join(self.folder, 'ready.xlsx')
        hidden = page_setup.prepare(source, ready)
        made = office.to_pdf(ready, target, self.stopped)
        if made:
            page_setup.real_paper(target)
            self.notes += [('note_sheets_hidden', hidden)] if hidden else []
        return made

    def convert(self, target, output_format, options):
        workbook = self.kind not in ('text', 'web')
        if workbook and output_format == 'xlsx' and (self.kind != 'ods' or office.engine_for('ods')):
            source = self.modern()
            return source and shutil.copyfile(source, target)
        if workbook and output_format == 'pdf' and office.engine_for('xlsx'):
            try:
                return self.with_program(target)
            except (CodedError, office.OfficeError) as error:
                if error.code not in REPLACEABLE:
                    raise
                logger.warning('A sheet was printed without its program: %s', error.code)
        book = self.book(seen=output_format != 'csv')
        if not book or self.stopped():
            return None
        if all(sheet.empty for sheet in book.sheets):
            raise CodedError('err_document_empty', 'The document has no text')
        made = self.write(book, target, output_format, options)
        if workbook and output_format == 'pdf':
            book.note('note_sheet_layout')
        elif output_format in ('html', 'md'):
            book.note('note_charts', book.charts)
        self.notes += book.notes
        return made

    def write(self, book, target, output_format, options):
        language = options.get('language') or 'en'
        if output_format == 'csv':
            return writing.write_csv(book, target, (options.get('csv_style') or ('standard' if language == 'en' else 'local')) == 'local', self.stopped)
        if output_format == 'xlsx':
            return writing.write_xlsx(book, target, self.stopped)
        if output_format == 'pdf':
            return printing.write_pdf(book, target, self.title, language, self.stopped)
        if output_format == 'md':
            return writing.write_markdown(book, target, language)
        return writing.write_html(book, target, self.title, language)


def convert_sheet(path, target, output_format, options, stopped):
    title = options.get('title') or os.path.splitext(os.path.basename(target))[0]
    with tempfile.TemporaryDirectory(prefix='omniconv_sheet_', ignore_cleanup_errors=True) as folder:
        file = SheetFile(path, title, folder, stopped)
        return file.convert(target, output_format, options), file.notes
