import re
from datetime import date

from ..pdf_search import digits, valid_iban, valid_id_card, valid_nip, valid_pesel, valid_regon

CENTURIES = {0: 1900, 20: 2000, 40: 2100, 60: 2200, 80: 1800}
PLAIN_ACCOUNT = 26
SPACES_RE = re.compile(r'[\s\u00a0-]+')


def solid(value):
    return SPACES_RE.sub('', value or '').upper()


def date_of_pesel(value):
    numbers = digits(value)
    if len(numbers) != 11:
        return None
    month = numbers[2] * 10 + numbers[3]
    century = month // 20 * 20
    try:
        return date(CENTURIES[century] + numbers[0] * 10 + numbers[1], month - century, numbers[4] * 10 + numbers[5])
    except ValueError:
        return None


def full_iban(value):
    compact = solid(value)
    return f'PL{compact}' if len(compact) == PLAIN_ACCOUNT and compact.isdigit() else compact


def is_iban(value):
    compact = full_iban(value)
    return bool(re.fullmatch(r'[A-Z]{2}\d{2}[A-Z0-9]{11,30}', compact)) and (not compact.startswith('PL') or len(compact) == 28) and valid_iban(compact)


def is_pesel(value):
    return solid(value).isdigit() and valid_pesel(value) and date_of_pesel(value) is not None


def is_nip(value):
    return bool(re.fullmatch(r'(?:PL)?\d{10}', solid(value))) and valid_nip(value)


def is_date(value):
    return day_of(value) is not None


def day_of(value):
    text = (value or '').strip()
    found = re.fullmatch(r'(\d{4})\D(\d{1,2})\D(\d{1,2})', text) or re.fullmatch(r'(\d{1,2})\D(\d{1,2})\D(\d{4})', text)
    if not found:
        return None
    parts = [int(part) for part in found.groups()]
    try:
        return date(*parts) if parts[0] > 31 else date(*reversed(parts))
    except ValueError:
        return None


CHECKS = {
    'pesel': is_pesel,
    'nip': is_nip,
    'regon': lambda value: solid(value).isdigit() and valid_regon(value),
    'iban': is_iban,
    'id_card': lambda value: valid_id_card(solid(value)),
    'postcode': lambda value: bool(re.fullmatch(r'\d{2}-?\d{3}|\d{5}|[A-Za-z0-9][A-Za-z0-9 -]{2,9}', value.strip())),
    'email': lambda value: bool(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value.strip())),
    'birth_date': is_date,
}
UNIQUE = ('pesel', 'nip', 'regon', 'iban', 'id_card')


def fits(key, value):
    check = CHECKS.get(key)
    return not check or check(value)


def same(key, one, two):
    if key == 'iban':
        return full_iban(one) == full_iban(two)
    if key == 'birth_date':
        return day_of(one) is not None and day_of(one) == day_of(two)
    if key == 'nip':
        return digits(one) == digits(two)
    return re.sub(r'\W+', '', one or '').casefold() == re.sub(r'\W+', '', two or '').casefold()
