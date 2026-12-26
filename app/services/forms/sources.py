import csv
import io
import os
import re
import shutil

import numpy
import openpyxl
import pymupdf

from ...utils.exceptions import CodedError
from .. import anki_source
from ..steps.core import Item
from ..steps.documents import as_pdf, read_material, readable_pdf

SHEET_KINDS = ('xlsx', 'csv')
MAX_ROWS = 2000
MAX_SHEET_CHARS = 200000
ZOOM = 1.5
FAINT = 30
TINY = 3
WHITE = 'FFFFFF'


def readable(name):
    extension = os.path.splitext(name)[1].lstrip('.').lower()
    return extension in SHEET_KINDS or extension in anki_source.SUPPORTED_FORMATS


def rows_of_book(path):
    book = openpyxl.load_workbook(path, data_only=True)
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != 'visible':
                continue
            for number, row in enumerate(sheet.iter_rows(max_row=MAX_ROWS), 1):
                if sheet.row_dimensions[number].hidden:
                    continue
                yield [cell_text(cell) for cell in row if not sheet.column_dimensions[cell.column_letter].hidden]
    finally:
        book.close()


def cell_text(cell):
    font, fill = cell.font, cell.fill
    if cell.value is None or font and font.color and str(font.color.rgb).endswith(WHITE) and not (fill and fill.fill_type):
        return ''
    return cell.value.date().isoformat() if hasattr(cell.value, 'hour') and hasattr(cell.value, 'date') else str(cell.value)


def rows_of_csv(path):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_SHEET_CHARS * 4)
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1250', 'replace')
    first = text.partition('\n')[0]
    yield from csv.reader(io.StringIO(text), delimiter=max(',;\t', key=first.count))


def read_sheet(path, name):
    try:
        lines = [' | '.join(' '.join(cell.split()) for cell in row if cell.strip()) for row in (rows_of_book(path) if name.lower().endswith('.xlsx') else rows_of_csv(path))]
    except Exception:
        raise CodedError('err_anki_damaged', 'The file could not be opened') from None
    text = '\n'.join(line for line in lines if line)[:MAX_SHEET_CHARS]
    if not text:
        raise CodedError('err_anki_empty', 'The file has no text', name=name)
    return anki_source.from_text(text)


def hidden_on(page):
    picture = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), colorspace=pymupdf.csGRAY)
    gray = numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.stride)[:, :picture.width]
    found = []
    for block in page.get_text('dict', flags=pymupdf.TEXTFLAGS_TEXT)['blocks']:
        for line in block.get('lines', ()):
            for span in line['spans']:
                if not span['text'].strip():
                    continue
                box = pymupdf.Rect(span['bbox']) * page.rotation_matrix * pymupdf.Matrix(ZOOM, ZOOM)
                part = gray[max(0, int(box.y0)):max(0, int(box.y1) + 1), max(0, int(box.x0)):max(0, int(box.x1) + 1)]
                if span['size'] < TINY or not part.size or int(part.max()) - int(part.min()) < FAINT:
                    found.append(span['text'])
    return found


def hidden_in_pdf(path):
    with pymupdf.open(path) as doc:
        return {page.number + 1: texts for page in doc if (texts := hidden_on(page))}


def hidden_in_docx(path):
    from docx import Document
    from docx.table import Table

    def paragraphs(parent):
        for block in parent.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    for cell in row.cells:
                        yield from paragraphs(cell)
            else:
                yield block
    texts = []
    for paragraph in paragraphs(Document(path)):
        for run in paragraph.runs:
            font = run.font
            white = font.color is not None and font.color.type is not None and str(font.color.rgb) == WHITE
            if run.text.strip() and (font.hidden or white or font.size is not None and font.size.pt < TINY):
                texts.append(run.text)
    return {None: texts} if texts else {}


def without_hidden(material, path):
    extension = os.path.splitext(path)[1].lower()
    hidden = hidden_in_pdf(path) if extension == '.pdf' else hidden_in_docx(path) if extension == '.docx' else {}
    count = 0
    for segment in material['segments']:
        for text in hidden.get(segment.get('page'), ()):
            pattern = r'\s*'.join(re.escape(char) for char in text if not char.isspace())
            segment['text'], removed = re.subn(pattern, ' ', segment['text'], count=1)
            count += removed
    return count


def read_source(file, context):
    name, path = file['name'], file['path']
    if os.path.splitext(name)[1].lstrip('.').lower() in SHEET_KINDS:
        return {**read_sheet(path, name), 'id': file['id'], 'name': name, 'path': path, 'scanned': False, 'hidden': 0}
    opened, material = anki_source.open_source(path, anki_source.source_kind(name))
    scanned = anki_source.status_of(material) in ('needs_ocr', 'partial')
    if scanned:
        draft, opened = context.target('scan.pdf'), context.target('readable.pdf')
        if material['kind'] == 'image':
            as_pdf([path], draft)
        else:
            shutil.copyfile(path, draft)
        readable_pdf(draft, opened, context)
        material = anki_source.extract(opened, 'pdf')
        if not material['segments']:
            raise CodedError('err_ocr_no_text', 'No text was recognized')
        material['missing'] = []
    elif anki_source.status_of(material) == 'empty':
        material = read_material(Item(path, name), context)
    shown = opened if os.path.splitext(opened)[1].lower() == '.pdf' else path
    return {**material, 'id': file['id'], 'name': name, 'path': shown, 'scanned': scanned, 'hidden': without_hidden(material, shown)}
