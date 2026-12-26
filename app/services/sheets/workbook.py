import io
import re
import warnings
import zipfile

from ...utils.exceptions import CodedError
from ...utils.xml_lock import one_at_a_time
from ..office import MAX_TEXT_PART, check_package
from ..sending.sheet_cells import CELL_RE, VALUE_RE, attribute
from ..translation.package import DOCTYPE
from .model import Book, Cell, Sheet, is_empty, on_screen, trimmed

LIGHT_BYTES = 40 * 1024 ** 2
MAX_PICTURE = 8 * 1024 ** 2
WORKSHEET = re.compile(r'xl/worksheets/[^/]+\.xml', re.I)
FORMULA_MARK = re.compile(rb'<(?:\w+:)?f\b')


def inspect(path):
    missing, size = 0, 0
    with zipfile.ZipFile(path) as package:
        for item in package.infolist():
            if not item.filename.lower().endswith(('.xml', '.rels')):
                continue
            if item.file_size > MAX_TEXT_PART:
                raise CodedError('err_document_too_large', 'The file unpacks to too much data')
            data = package.read(item)
            if DOCTYPE.search(data[:4096].replace(b'\0', b'')):
                raise CodedError('err_office_unsafe', 'The file has a part that cannot be read safely')
            if WORKSHEET.fullmatch(item.filename):
                size += len(data)
                missing += without_values(data)
    return missing, size


def without_values(data):
    if not FORMULA_MARK.search(data):
        return 0
    count = 0
    for match in CELL_RE.finditer(data):
        if match[3] and FORMULA_MARK.search(match[3]):
            value = VALUE_RE.search(match[3])
            count += not (value and value[2]) and attribute(match[2], b't') != 'str'
    return count


def pictures_of(sheet):
    found = []
    for picture in getattr(sheet, '_images', ()):
        try:
            data = picture._data()
        except Exception:
            continue
        if len(data) <= MAX_PICTURE:
            found.append(data)
    return found


def cell_of(cell):
    value = cell.value
    if value is None:
        return None
    font = cell.font if cell.has_style else None
    return Cell(value, cell.number_format, bool(font and font.b))


@one_at_a_time
def read_workbook(path, stopped=lambda: False):
    from openpyxl import load_workbook
    from openpyxl.worksheet.worksheet import Worksheet
    check_package(path)
    try:
        missing, size = inspect(path)
        light = size > LIGHT_BYTES
        with warnings.catch_warnings(), open(path, 'rb') as handle:
            warnings.simplefilter('ignore')
            workbook = load_workbook(io.BytesIO(handle.read()), data_only=True, read_only=light)
    except CodedError:
        raise
    except Exception as error:
        raise CodedError('err_office_damaged', 'The file is damaged') from error
    book, hidden, unseen, charts = Book([]), 0, 0, 0
    try:
        for source in workbook.worksheets:
            if source.sheet_state != 'visible':
                hidden += 1
                continue
            rows = []
            for row in source.iter_rows():
                if stopped():
                    return None
                rows.append([cell_of(cell) for cell in row])
            sheet = Sheet(source.title, trimmed(rows))
            if isinstance(source, Worksheet):
                unseen += describe(source, sheet)
                charts += len(source._charts)
            book.sheets.append(sheet)
        book.sheets = [sheet for sheet in book.sheets if not sheet.empty] or book.sheets[:1]
        hidden += len(workbook.chartsheets)
    finally:
        workbook.close()
    book.note('note_formulas_empty', missing)
    book.note('note_sheets_hidden', hidden)
    book.unseen, book.charts = unseen, charts
    return book


def describe(source, sheet):
    from openpyxl.utils import column_index_from_string
    for name, column in source.column_dimensions.items():
        first = column.min or column_index_from_string(name)
        for number in range(first, min(column.max or first, sheet.width) + 1):
            if column.hidden:
                sheet.hidden_columns.add(number - 1)
            elif column.width and column.customWidth:
                sheet.widths[number - 1] = column.width
    sheet.hidden_rows = {number - 1 for number, row in source.row_dimensions.items() if row.hidden and number <= len(sheet.rows)}
    sheet.merged = [(area.min_row - 1, area.min_col - 1, area.max_row - 1, area.max_col - 1) for area in source.merged_cells.ranges if area.min_row <= len(sheet.rows) and area.min_col <= sheet.width]
    sheet.pictures = pictures_of(source)
    rows = sum(any(not is_empty(cell) for cell in sheet.rows[number]) for number in sheet.hidden_rows)
    columns = sum(any(not is_empty(sheet.cell(row, column)) for row in range(len(sheet.rows))) for column in sheet.hidden_columns)
    return rows + columns


def as_seen(book):
    book.sheets = [on_screen(sheet) for sheet in book.sheets]
    book.note('note_cells_hidden', book.unseen)
    return book
