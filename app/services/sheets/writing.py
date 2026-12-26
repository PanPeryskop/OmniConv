import base64
import csv
import html
import io
import os
import re
import zipfile
from datetime import date, datetime, time, timedelta

from ...utils.file_handler import clean_filename
from .model import GENERAL, has_header, is_empty
from .numbers import raw, shown

MAX_ROWS, MAX_COLUMNS = 1_048_576, 16_384
MAX_CELL = 32_767
FORBIDDEN_NAME = re.compile(r"[\\/*?:\[\]]")
MARKS = ((b'\x89PNG', 'png'), (b'\xff\xd8', 'jpeg'), (b'GIF8', 'gif'), (b'RIFF', 'webp'))
FORMULA_START = ('=', '+', '-', '@', '\t', '\r')
PLAIN_NUMBER = re.compile(r'[+-]?[\d\s.,\u00a0]*\d[\d\s.,\u00a0]*\s*[%\w€$£]{0,4}')
PLAIN_FORMAT = re.compile(r'(?:#,##)?0(?:\.0+)?')
CSS = (
    'body { font-family: "Segoe UI", system-ui, sans-serif; font-size: 14px; margin: 24px; color: #1b1b1f; } h2 { font-size: 18px; margin: 32px 0 12px; }'
    '.sheet { overflow-x: auto; } table { border-collapse: collapse; } th, td { border: 1px solid #d0d3da; padding: 4px 8px; text-align: left; vertical-align: top; white-space: pre-line; }'
    'th { background: #f1f3f7; } .number { text-align: right; white-space: nowrap; } img { max-width: 100%; margin-top: 12px; } nav a { margin-right: 14px; }'
)
NUMERIC = (int, float, datetime, date, time, timedelta)


def csv_cell(value) -> str:
    text = '' if value is None else str(value)
    if text.startswith(FORMULA_START) and any(map(str.isalnum, text)) and not PLAIN_NUMBER.fullmatch(text):
        return f"'{text}"
    return text


def is_number(cell):
    return isinstance(cell.value, NUMERIC) and not isinstance(cell.value, bool)


def bare_number(cell):
    places = len(cell.format.partition('.')[2]) if PLAIN_FORMAT.fullmatch(cell.format) else 0
    return f'{cell.value:.{places}f}' if places else raw(cell.value)


def csv_value(cell, local):
    if is_empty(cell):
        return ''
    if cell.text is not None and is_number(cell) and (cell.format == GENERAL or PLAIN_FORMAT.fullmatch(cell.format)):
        text = bare_number(cell)
        return text.replace('.', ',') if local else text
    if cell.text is not None or isinstance(cell.value, str):
        text = cell.value if cell.text is None else cell.text
        return text if is_number(cell) else csv_cell(text)
    text = raw(cell.value)
    return text.replace('.', ',') if local and isinstance(cell.value, float) else text


def write_sheet(sheet, handle, local):
    writer, width = csv.writer(handle, delimiter=';' if local else ','), sheet.width
    for row in sheet.rows:
        writer.writerow([csv_value(cell, local) for cell in row] + [''] * (width - len(row)))


def free_path(path):
    base, extension = os.path.splitext(path)
    number = 2
    while os.path.exists(path):
        path, number = f'{base}_{number}{extension}', number + 1
    return path


def write_csv(book, target, local=False, stopped=lambda: False):
    if len(book.sheets) == 1:
        with open(target, 'w', newline='', encoding='utf-8-sig') as handle:
            write_sheet(book.sheets[0], handle, local)
        return target
    target, seen = free_path(f'{os.path.splitext(target)[0]}.zip'), set()
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for number, sheet in enumerate(book.sheets, 1):
            if stopped():
                break
            stem = clean_filename(f'{sheet.name}.csv', f'sheet_{number}')[:-4]
            name = stem if stem.lower() not in seen else f'{stem}_{number}'
            seen.add(name.lower())
            with archive.open(f'{name}.csv', 'w', force_zip64=True) as stream, io.TextIOWrapper(stream, encoding='utf-8-sig', newline='') as handle:
                write_sheet(sheet, handle, local)
    if stopped():
        os.remove(target)
        return None
    return target


def sheet_name(name, taken):
    base = FORBIDDEN_NAME.sub(' ', name).strip(" '")[:31] or 'Sheet'
    found, number = base, 2
    while found.lower() in taken:
        ending = f' {number}'
        found, number = base[:31 - len(ending)] + ending, number + 1
    taken.add(found.lower())
    return found


def text_width(text):
    return max(map(len, text.split('\n')), default=0)


def widths_of(sheet, language='en'):
    found = {}
    for row in sheet.rows[:500]:
        for column, cell in enumerate(row):
            if not is_empty(cell):
                found[column] = max(found.get(column, 0), text_width(shown(cell, language)))
    return {column: sheet.widths.get(column) or min(60, max(8.5, width + 2)) for column, width in found.items()}


def write_xlsx(book, target, stopped=lambda: False):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    workbook, taken, bold, wrap, cut = Workbook(write_only=True), set(), Font(bold=True), Alignment(wrap_text=True, vertical='top'), 0
    for source in book.sheets or ():
        headed = has_header(source.rows[:200])
        room = MAX_ROWS - headed
        body = source.rows[headed:]
        cut += sum(len(row) > MAX_COLUMNS for row in source.rows)
        for start in range(0, max(1, len(body)), room):
            sheet = workbook.create_sheet(sheet_name(source.name, taken))
            for column, width in widths_of(source).items():
                if column < MAX_COLUMNS:
                    sheet.column_dimensions[get_column_letter(column + 1)].width = width
            if headed:
                sheet.freeze_panes = 'A2'
                sheet.auto_filter.ref = f'A1:{get_column_letter(min(MAX_COLUMNS, len(source.rows[0])))}{min(room, len(body) - start) + 1}'
            for row in [*source.rows[:headed], *body[start:start + room]]:
                if stopped():
                    return None
                line = []
                for item in row[:MAX_COLUMNS]:
                    if is_empty(item):
                        line.append(None)
                        continue
                    value = item.value
                    cell = WriteOnlyCell(sheet)
                    if isinstance(value, str):
                        cut += len(value) > MAX_CELL
                        cell.value = ILLEGAL_CHARACTERS_RE.sub('', value)[:MAX_CELL]
                        cell.data_type = 's'
                        if '\n' in value:
                            cell.alignment = wrap
                    else:
                        cell.value = value
                    if item.format != GENERAL:
                        cell.number_format = item.format
                    if item.bold:
                        cell.font = bold
                    line.append(cell)
                sheet.append(line)
            if len(body) > room:
                book.note('note_sheet_split', start == 0)
    book.note('note_cells_cut', cut)
    workbook.save(target)
    return target


def cover(sheet):
    spans, covered = {}, set()
    for top, left, bottom, right in sheet.merged:
        bottom, right = min(bottom, len(sheet.rows) - 1), min(right, sheet.width - 1)
        if bottom < top or right < left:
            continue
        spans[top, left] = (bottom - top + 1, right - left + 1)
        covered.update((row, column) for row in range(top, bottom + 1) for column in range(left, right + 1) if (row, column) != (top, left))
    return spans, covered


def picture_tag(data):
    kind = next((kind for mark, kind in MARKS if data.startswith(mark)), None)
    return f'<p><img src="data:image/{kind};base64,{base64.b64encode(data).decode()}" alt=""></p>' if kind else ''


def table_html(sheet, language, headed=False):
    spans, covered = cover(sheet)
    lines = []
    for number, row in enumerate(sheet.rows):
        cells, tag = [], 'th' if headed and not number else 'td'
        for column in range(sheet.width):
            if (number, column) in covered:
                continue
            cell = row[column] if column < len(row) else None
            tall, wide = spans.get((number, column), (1, 1))
            extra = (f' rowspan="{tall}"' if tall > 1 else '') + (f' colspan="{wide}"' if wide > 1 else '')
            text = '' if is_empty(cell) else html.escape(shown(cell, language))
            if cell and is_number(cell):
                extra += ' class="number"'
            cells.append(f'<{tag}{extra}>{f"<b>{text}</b>" if text and cell.bold and tag == "td" else text}</{tag}>')
        lines.append(f'<tr>{"".join(cells)}</tr>')
    if headed and lines:
        lines = ['<thead>', lines[0], '</thead><tbody>', *lines[1:], '</tbody>']
    return '<table>' + '\n'.join(lines) + '</table>'


def write_html(book, target, title, language='en'):
    several = len(book.sheets) > 1
    with open(target, 'w', encoding='utf-8') as handle:
        handle.write(f'<!DOCTYPE html><html lang="{language}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(title)}</title><style>{CSS}</style></head><body>')
        if several:
            handle.write('<nav>' + ''.join(f'<a href="#sheet{number}">{html.escape(sheet.name)}</a>' for number, sheet in enumerate(book.sheets, 1)) + '</nav>')
        for number, sheet in enumerate(book.sheets, 1):
            if several:
                handle.write(f'<h2 id="sheet{number}">{html.escape(sheet.name)}</h2>')
            handle.write(f'<div class="sheet">{table_html(sheet, language, has_header(sheet.rows))}</div>' if sheet.rows else '')
            handle.write(''.join(map(picture_tag, sheet.pictures)))
        handle.write('</body></html>')
    return target


def markdown_cell(cell, language):
    if is_empty(cell):
        return ''
    text = re.sub(r'([\\|*`<])', r'\\\1', ' '.join(shown(cell, language).split(' ')).strip())
    return re.sub(r'\s*\n\s*', '<br>', text)


def write_markdown(book, target, language='en'):
    with open(target, 'w', encoding='utf-8') as handle:
        for number, sheet in enumerate(book.sheets):
            if len(book.sheets) > 1:
                handle.write(('\n' if number else '') + f'## {sheet.name}\n\n')
            used = sorted({column for row in sheet.rows for column, cell in enumerate(row) if not is_empty(cell)})
            rows = [[markdown_cell(row[column] if column < len(row) else None, language) for column in used] for row in sheet.rows]
            rows = [row for row in rows if any(row)]
            if not rows:
                continue
            filled = [[row[column] for row in sheet.rows[1:] if column < len(row) and not is_empty(row[column])] for column in used]
            right = [bool(cells) and all(map(is_number, cells)) for cells in filled]
            handle.write(f'| {" | ".join(rows[0])} |\n| {" | ".join("---:" if side else "---" for side in right)} |\n')
            handle.writelines(f'| {" | ".join(row)} |\n' for row in rows[1:])
    book.note('note_images', sum(len(sheet.pictures) for sheet in book.sheets))
    return target
