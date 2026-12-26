import csv
import io
import re
from collections import Counter
from datetime import datetime

from ..repair.text_encoding import decode
from .model import GENERAL, Book, Cell, Sheet, has_header, trimmed

SEPARATORS = (',', ';', '\t', '|')
SAMPLE_LINES = 300
SAMPLE_CHARS = 400_000
MAX_DIGITS = 15
LONGEST_FIELD = 2 ** 31 - 1
CURRENCIES = {'zł': '"zł"', 'pln': '"PLN"', '€': '"€"', 'eur': '"EUR"', '$': '"$"', 'usd': '"USD"', '£': '"£"', 'gbp': '"GBP"'}
SPACES = '\u00a0\u202f '
AMOUNT = re.compile(r'(?P<sign>[-+−]?)(?P<before>[$€£])?\s?(?P<body>\d[\d.,\u00a0\u202f ]*|[.,]\d+)(?P<power>[eE][+-]\d{1,3})?\s?(?P<after>%|zł|pln|eur|usd|gbp|[€$£])?', re.I)
CODE = re.compile(r'0\d+|\+\d[\d\s-]*')
ISO_DATE = re.compile(r'(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?)?')
OTHER_DATE = re.compile(r'(\d{1,2})([./-])(\d{1,2})\2(\d{4})(?: (\d{1,2}):(\d\d)(?::(\d\d))?)?')
SPLIT_NUMBER = re.compile(r'\d{1,3}(?:[\u00a0\u202f ]\d{3})+(?:[.,]\d+)?')

csv.field_size_limit(LONGEST_FIELD)


def records(text, separator):
    return csv.reader(io.StringIO(text, newline=''), delimiter=separator)


def separator_of(text, tabbed=False):
    named = re.match(r'sep=(.)\r?\n', text)
    if named:
        return named[1], named.end()
    sample, best = text[:SAMPLE_CHARS], (0, None)
    for order, separator in enumerate(SEPARATORS):
        if separator not in sample:
            continue
        sizes = Counter()
        for number, row in enumerate(records(sample, separator)):
            if number >= SAMPLE_LINES:
                break
            if row:
                sizes[len(row)] += 1
        width, count = max(((size, count) for size, count in sizes.items() if size > 1), key=lambda item: (item[1], item[0]), default=(0, 0))
        share = count / max(1, sum(sizes.values()))
        mark = (share + min(width, 20) / 100 + (0.5 if tabbed and separator == '\t' else 0) - order / 1000, separator)
        best = max(best, mark, key=lambda item: item[0])
    return best[1] or ('\t' if tabbed else ','), 0


def split_body(body):
    marks = [letter for letter in body if letter in '.,']
    return body.translate({ord(space): None for space in SPACES}), marks


def evidence(body):
    plain, marks = split_body(body)
    if not marks:
        return None
    last = marks[-1]
    if len(set(marks)) == 2:
        return last if marks.count(last) == 1 else None
    whole, _, rest = plain.rpartition(last)
    if len(marks) > 1:
        return {',': '.', '.': ','}[last] if re.fullmatch(rf'\d{{1,3}}(?:\{last}\d{{3}})+', plain) else None
    return last if len(rest) != 3 or not 1 <= len(whole) <= 3 or whole == '0' else None


def decimal_mark(rows, separator):
    votes = Counter()
    for row in rows:
        for text in row:
            found = AMOUNT.fullmatch(text.strip()) if text and len(text) < 40 else None
            mark = evidence(found['body']) if found else None
            if mark:
                votes[mark] += 1
    if votes:
        return max(votes, key=votes.get), True
    return (',' if separator == ';' else '.'), separator == ','


def amount(text, decimal, sure):
    found = AMOUNT.fullmatch(text)
    if not found or found['before'] and found['after']:
        return None
    body, other = found['body'].strip(SPACES), '.' if decimal == ',' else ','
    if any(space in body for space in SPACES) and not SPLIT_NUMBER.fullmatch(body):
        return None
    plain, marks = split_body(body)
    if marks and not sure:
        return None
    whole, dot, rest = plain.partition(decimal)
    if other in rest or decimal in rest or other in whole and not re.fullmatch(rf'\d{{1,3}}(?:\{other}\d{{3}})+', whole):
        return None
    separated = other in whole or any(space in body for space in SPACES)
    whole = whole.replace(other, '')
    if len((whole + rest).lstrip('0')) > MAX_DIGITS or len(whole) > 1 and whole.startswith('0'):
        return None
    if found['power'] and not (dot or '-' in found['power']):
        return None
    sign = -1 if found['sign'] in ('-', '−') and found['sign'] else 1
    try:
        value = sign * (float(f'{whole or 0}.{rest or 0}{found["power"] or ""}') if dot or found['power'] else int(whole))
    except (ValueError, OverflowError):
        return None
    if value in (float('inf'), float('-inf')):
        return None
    shape = ('#,##0' if separated else '0') + ('.' + '0' * len(rest) if rest else '')
    unit = (found['before'] or found['after'] or '').lower()
    if unit == '%':
        return Cell(float(f'{value}e-2'), f'{shape}%')
    if unit:
        return Cell(value, f'{CURRENCIES[unit]}{shape}' if found['before'] else f'{shape} {CURRENCIES[unit]}')
    return Cell(value, shape if separated or rest.endswith('0') else GENERAL)


def is_code(text):
    digits = text.replace(' ', '')
    return bool(CODE.fullmatch(text)) or digits.isdigit() and len(digits) > MAX_DIGITS


def day_first(values):
    first = second = False
    for text in values:
        found = OTHER_DATE.fullmatch(text)
        if found and found[2] != '.':
            first, second = first or int(found[1]) > 12, second or int(found[3]) > 12
    return True if first and not second else False if second and not first else None


def moment(text, day_leads):
    found = ISO_DATE.fullmatch(text)
    if found:
        year, month, day, *clock = found.groups()
        shape = 'yyyy-mm-dd'
    else:
        found = OTHER_DATE.fullmatch(text)
        if not found or found[2] != '.' and day_leads is None:
            return None
        one, mark, two, year, *clock = found.groups()
        day, month = (one, two) if mark == '.' or day_leads else (two, one)
        names = ('dd', 'mm') if mark == '.' or day_leads else ('mm', 'dd')
        shape = mark.join((*names, 'yyyy')).replace('/', r'\/')
    try:
        value = datetime(int(year), int(month), int(day), *(int(part or 0) for part in clock))
    except ValueError:
        return None
    if value.year < 1901:
        return None
    return Cell(value, shape + (' hh:mm' + (':ss' if clock[2] else '') if clock[0] else ''))


def kind_of_column(values, decimal, sure):
    if any(is_code(text) for text in values):
        return 'text', None
    leads = day_first(values)
    if values and all(moment(text, leads) for text in values):
        return 'date', leads
    parsed = [(text, amount(text, decimal, sure)) for text in values]
    spaced = [text for text, cell in parsed if cell and any(space in text.strip() for space in SPACES) and cell.format.startswith('#,##0') and '.' not in cell.format and cell.format[-1:] == '0']
    short = any(cell and (isinstance(cell.value, float) or abs(cell.value) < 1000 and cell.value) for _text, cell in parsed)
    return ('text', None) if spaced and not short else ('number', None)


def typed(rows, separator):
    width = max(map(len, rows), default=0)
    decimal, sure = decimal_mark(rows, separator)
    headed = has_header([[Cell(text) for text in row] for row in rows[:200]]) and not any(amount(text.strip(), decimal, sure) for text in rows[0])
    columns = [[] for _ in range(width)]
    for row in rows[headed:]:
        for column, text in enumerate(row):
            if text.strip():
                columns[column].append(text.strip())
    kinds = [kind_of_column(values, decimal, sure) for values in columns]
    result = [[Cell(text, bold=True) for text in rows[0]]] if headed else []
    for row in rows[headed:]:
        cells = []
        for column, text in enumerate(row):
            kind, leads = kinds[column]
            plain = text.strip()
            cell = moment(plain, leads) if kind == 'date' else amount(plain, decimal, sure) if kind == 'number' and plain else None
            cells.append(cell._replace(text=text) if cell else Cell(text) if text else None)
        result.append(cells)
    return result


def read_text(path):
    with open(path, 'rb') as handle:
        return decode(handle.read())


def read_delimited(path, name, tabbed=False):
    text, _encoding, sure = read_text(path)
    separator, start = separator_of(text, tabbed)
    rows = list(records(text[start:], separator))
    book = Book([Sheet(name, trimmed(typed(rows, separator)))])
    book.note('note_encoding_guess', not sure)
    return book
