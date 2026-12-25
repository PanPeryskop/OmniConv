import re

from ..forms.checks import is_iban, is_nip, is_pesel
from ..pdf_search import PATTERNS, PLAIN_SIGNS, digits

ACCOUNT_RE = re.compile(r'(?<![\dA-Z])(?:[A-Z]{2} ?)?\d{2}(?: ?\d{4}){6}(?!\d)')
PHONE_WORD_RE = re.compile(r'(?:tel|kom|fon|phone|mobil|handy|móvil)\w*\.?:?\s*$', re.I)
SHOWN = 5
MAX_CHARS = 20_000_000
SEARCHES = (
    ('iban', PATTERNS['iban'][0], is_iban), ('iban', ACCOUNT_RE, is_iban), ('pesel', PATTERNS['pesel'][0], is_pesel), ('nip', PATTERNS['nip'][0], is_nip),
    ('email', PATTERNS['email'][0], None), ('date', PATTERNS['date'][0], None), ('phone', PATTERNS['phone'][0], PATTERNS['phone'][1]),
)
INFORMED = ('pesel', 'nip', 'iban', 'phone', 'email')


def is_phone(text, match):
    value = match[0].strip()
    if value.startswith('+') or PHONE_WORD_RE.search(text[max(0, match.start() - 14):match.start()]):
        return True
    return bool(re.fullmatch(r'\(?\d{2,3}\)?[ -]\d{3}[ -]\d{2,3}(?:[ -]\d{2})?', value)) and len(digits(value)) == 9


def numbers_in(texts, paged=False):
    found, size = {}, 0
    for place, text in enumerate(texts):
        size += len(text)
        if size > MAX_CHARS:
            break
        text, taken = text.translate(PLAIN_SIGNS), []
        for kind, pattern, check in SEARCHES:
            for match in pattern.finditer(text):
                value = match[0].strip()
                if check and not check(value) or kind == 'phone' and not is_phone(text, match) or any(a < match.end() and match.start() < b for a, b in taken):
                    continue
                taken.append(match.span())
                if kind in INFORMED:
                    entry = found.setdefault(kind, {'kind': kind, 'values': {}})
                    entry['values'].setdefault(' '.join(value.split()), place)
    return [
        {'kind': kind, 'count': len(found[kind]['values']), 'items': [{'quote': value, **({'page': place} if paged else {})} for value, place in list(found[kind]['values'].items())[:SHOWN]]}
        for kind in INFORMED if kind in found
    ]


def really_there(phrases, texts):
    whole = ' '.join(' '.join(text.translate(PLAIN_SIGNS).split()) for text in texts).casefold()
    return [(kind, phrase) for kind, phrase in phrases if ' '.join(phrase.translate(PLAIN_SIGNS).split()).casefold() in whole]
