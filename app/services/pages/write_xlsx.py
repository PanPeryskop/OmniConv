import re

from .text import clean

AMOUNT = re.compile(r'(?P<before>[€$£]\s?)?(?P<number>-?\d[\d.,\s]*)(?P<after>\s?(?:%|zł|€|\$|£|EUR|PLN|USD|GBP|CHF))?')
GROUPED = (
    (re.compile(r'-?\d{1,3}(?: \d{3})+(?:,\d+)?|-?(?:0|[1-9]\d*)(?:,(?:\d{1,2}|\d{4,}))'), ' ', ','),
    (re.compile(r'-?\d{1,3}(?:\.\d{3})+,\d+'), '.', ','),
    (re.compile(r'-?\d{1,3}(?:,\d{3})+\.\d+|-?(?:0|[1-9]\d*)(?:\.(?:\d{1,2}|\d{4,}))'), ',', '.'),
    (re.compile(r'-?(?:0|[1-9]\d{0,14})'), '', '.'),
)
WIDEST = 60


def amount(text):
    found = AMOUNT.fullmatch(' '.join(text.split()))
    if not found:
        return None
    number = found['number'].strip()
    for pattern, group, point in GROUPED:
        if pattern.fullmatch(number):
            digits = number.replace(group, '') if group else number
            decimals = len(digits.partition(point)[2])
            value = float(digits.replace(point, '.')) if decimals else int(digits)
            shape = ('#,##0' if group and group in number else '0') + ('.' + '0' * decimals if decimals else '')
            before, after = (found['before'] or '').strip(), (found['after'] or '').strip()
            if after == '%':
                return round(value / 100, decimals + 2), f'{shape}%'
            return value, (f'"{before}"' if before else '') + shape + (f' "{after}"' if after else '')
    return None


def write_xlsx(document, path):
    import openpyxl
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    tables = [(page, block) for page, block in document.blocks() if block.cells]
    if not tables:
        return 0
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    line = Border(*(Side(style='thin', color='999999'),) * 4)
    for index, (page, block) in enumerate(tables, 1):
        sheet = workbook.create_sheet(f'{index} ({page.number})')
        widths = {}
        for cell in block.cells:
            place = sheet.cell(cell.row + 1, cell.column + 1)
            text = ILLEGAL_CHARACTERS_RE.sub('', clean(cell.text)).strip()
            found = None if cell.header else amount(text)
            if found:
                place.value, place.number_format = found
            elif text:
                place.value = text
                place.data_type = 's'
            place.font = Font(bold=cell.header)
            if any(span.doubt for inner in cell.blocks for span in inner.spans):
                place.fill = PatternFill('solid', fgColor='FFFF00')
            place.alignment = Alignment(wrap_text='\n' in text or len(text) > WIDEST, vertical='top', horizontal='center' if cell.column_span > 1 else None)
            if cell.column_span == 1:
                widths[cell.column] = max(widths.get(cell.column, 8), min(WIDEST, max(map(len, text.split('\n'))) + 2))
            if cell.row_span > 1 or cell.column_span > 1:
                sheet.merge_cells(start_row=cell.row + 1, start_column=cell.column + 1, end_row=cell.row + cell.row_span, end_column=cell.column + cell.column_span)
        for row in sheet.iter_rows(max_row=block.shape[0], max_col=block.shape[1]):
            for place in row:
                place.border = line
        for column, width in widths.items():
            sheet.column_dimensions[get_column_letter(column + 1)].width = width
        header = sum(1 for row in block.rows() if all(cell.header for cell in row))
        if 0 < header < block.shape[0]:
            sheet.freeze_panes = f'A{header + 1}'
    workbook.save(path)
    return len(tables)
