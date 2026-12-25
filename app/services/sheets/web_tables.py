from ..repair.text_encoding import decode
from .delimited import typed
from .model import Book, Cell, Sheet, trimmed

MAX_SPAN = 200


def read_web_tables(path, name):
    from bs4 import BeautifulSoup
    with open(path, 'rb') as handle:
        soup = BeautifulSoup(decode(handle.read())[0], 'lxml')
    for tag in soup(['script', 'style']):
        tag.decompose()
    sheets = []
    for table in soup.find_all('table'):
        if table.find('table'):
            continue
        rows = table_rows(table)
        if any(map(any, rows)):
            sheets.append(Sheet(f'{name} {len(sheets) + 1}' if sheets else name, trimmed(typed(rows, ';'))))
    return Book(sheets or [Sheet(name, [[Cell(line)] for line in soup.get_text('\n').split('\n') if line.strip()])])


def table_rows(table):
    rows, waiting = [], {}
    for line in table.find_all('tr'):
        row, cells = [], iter(line.find_all(['td', 'th'], recursive=False))
        while True:
            if waiting.get(len(row)):
                waiting[len(row)] -= 1
                row.append('')
                continue
            cell = next(cells, None)
            if cell is None:
                break
            tall, wide = (min(MAX_SPAN, int(value)) if str(value).isdigit() and int(value) else 1 for value in (cell.get('rowspan', 1), cell.get('colspan', 1)))
            for offset in range(wide):
                if tall > 1:
                    waiting[len(row)] = tall - 1
                row.append('' if offset else ' '.join(cell.get_text(' ').split()))
        rows.append(row)
    return rows
