import re

from .checks import day_of, full_iban, solid
from .meaning import folded

ORDERS = (
    ('ymd', re.compile(r'r{4}\W{0,3}m{2}|y{4}\W{0,3}m{2}|j{4}\W{0,3}m{2}|a{4}\W{0,3}m{2}|\brok\W+miesiac|\byear\W+month')),
    ('mdy', re.compile(r'm{2}\W{0,3}d{2}\W{0,3}y{4}|month\W+day')),
)
MARKS_RE = re.compile(r'[\s\u00a0./-]+')
DATE_WORDS_RE = re.compile(r'\bdat[aey]\b|\bdatum\b|\bdate\b|\bfecha\b|dzien|\bdd\b')
CAPITALS_RE = re.compile(r'(?:wielkimi|duzymi|drukowanymi)\b.{0,30}liter|(?:capital|block) letters|(?:grossbuchstaben|blockschrift|druckbuchstaben)|(?:mayusculas)')


def date_order(field):
    about = folded(f'{field.label} {field.help}')
    return next((order for order, pattern in ORDERS if pattern.search(about)), 'dmy')


def shown_date(day, field):
    order = date_order(field)
    if order == 'ymd':
        return day.isoformat()
    return f'{day.month:02}/{day.day:02}/{day.year}' if order == 'mdy' else f'{day.day:02}.{day.month:02}.{day.year}'


def in_groups(iban):
    if iban.startswith('PL'):
        body = iban[2:]
        return 'PL' + ' '.join([body[:2], *(body[start:start + 4] for start in range(2, len(body), 4))])
    return ' '.join(iban[start:start + 4] for start in range(0, len(iban), 4))


def shown(field, key, value):
    if key == 'birth_date' or key == 'date':
        day = day_of(value)
        return shown_date(day, field) if day else value
    if key == 'iban':
        iban = full_iban(value)
        if field.cells == 26 or 'pl' in folded(field.label).split():
            iban = iban.removeprefix('PL')
        return iban if field.cells else in_groups(iban)
    if key in ('nip', 'pesel', 'regon', 'krs', 'id_card'):
        return solid(value)
    return value


def for_field(field, value, kind='text', quote=''):
    if kind == 'number' and re.fullmatch(r'-?\d+(?:\.\d+)?', value) and not field.cells:
        whole, _, part = value.partition('.')
        in_source = part and re.search(rf'(?<![\d.,]){re.escape(whole)}[.,]{part}0*(?![\d.,]*\d)', quote)
        if in_source:
            return in_source[0]
        return f'{whole},{part.ljust(2, "0")}' if part else whole
    if kind == 'date':
        return shown(field, 'date', value)
    return value


def written(field, value):
    value = value.replace('\r', '')
    if not field.multiline:
        value = ' '.join(value.split())
    if not field.cells:
        return value
    bare = MARKS_RE.sub('', value)
    if len(value) > field.cells or bare.isdigit() and (len(bare) == field.cells or day_of(value)):
        if len(bare) == field.cells + 2 and field.cells == 26:
            bare = bare.removeprefix('PL')
        return bare if any(char.isdigit() for char in bare) or len(bare) <= field.cells else value
    return value


def wants_capitals(texts):
    return any(CAPITALS_RE.search(folded(text)) for text in texts)
