import hashlib
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from ...utils.exceptions import CodedError
from ..doc_chat import PART_ERRORS
from ..file_table import numbers_in
from ..forms.checks import day_of, full_iban, is_iban, is_nip, solid
from ..forms.match import numbers_of
from ..forms.sources import read_source
from ..quote_facts import MONTHS, plain_word, shows_date
from .ksef import ksef_number
from .model import CENT, SCAN, TEXT, Account, Invoice, Party

ASKED = {
    'seller_name': 'Seller: name of the company that issued the invoice',
    'seller_nip': 'Seller: tax number (NIP)',
    'buyer_name': 'Buyer: name of the company or person that gets the invoice',
    'buyer_nip': 'Buyer: tax number (NIP)',
    'number': 'Number of this invoice',
    'issued': 'Date of issue of the invoice',
    'sold': 'Date of sale or delivery',
    'due': 'Payment deadline (date)',
    'net': 'Total net amount, without VAT',
    'vat': 'Total amount of VAT',
    'total': 'Total amount to pay, with VAT',
    'currency': 'Currency of the amounts as a code, for example PLN or EUR',
}
FIELDS = (*ASKED, 'account')
NAMES, NIPS, DATES, AMOUNTS = ('seller_name', 'buyer_name'), ('seller_nip', 'buyer_nip'), ('issued', 'sold', 'due'), ('net', 'vat', 'total')


def folded(text):
    return ''.join('l' if char == 'ł' else 'L' if char == 'Ł' else unicodedata.normalize('NFD', char)[0] for char in text)


NIP_RE = re.compile(r'(?<![\d-])(?:PL ?)?(\d{3}[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}|\d{3}-\d{2}-\d{2}-\d{3})(?![\d-])', re.I)
SIGNS = {'PLN': r'\bPLN\b|zł', 'EUR': r'\bEUR\b|€', 'USD': r'\bUSD\b|\$', 'GBP': r'\bGBP\b|£', 'CZK': r'\bCZK\b|Kč', 'CHF': r'\bCHF\b'}
SUM = r'(-?\s?(?:\d{1,3}(?:[ .,\u00a0\u202f]\d{3})+|\d+)[.,]\d{2})(?!\d)'
DAY = r'(\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4}|\d{1,2}\.? [^\W\d_]{3,12} \d{4})(?!\d)'
LABELLED = {
    'issued': (r'(?:data wystawienia|wystawiono dnia|date of issue|issue date|invoice date|rechnungsdatum|ausstellungsdatum|fecha de emisi[oó]n|fecha de (?:la )?factura)', DAY),
    'due': (r'(?:termin (?:płatności|zapłaty)|płatne do(?: dnia)?|due date|payment due|zahlbar bis|fällig am|fecha de vencimiento|vencimiento)', DAY),
    'total': (r'(?:(?:razem |pozostało )?do zapłaty|amount due|total due|total to pay|zu zahlen(?:der betrag)?|zahlbetrag|total a pagar)', SUM),
}
NUMBER_RE = re.compile(
    r'\b(?:faktur[ay](?: vat| korygując[aey]| zaliczkow[aey]| końcow[aey]| pro forma)*|invoice|rechnung|factura)(?:\s*(?:nr|numer|number|nummer|núm|no|n)\b[.º°]?\s*:?|\s*[.\-]?(?:nr|nummer)\b\.?\s*:?)\s*([^\W_][\w/.\-]*\d[\w/.\-]*)', re.I)
CORRECTION_RE = re.compile(r'\bfaktur\w* koryguj|\bkorekta\b.{0,20}faktur|\bcorrective invoice|\bcredit note|\bkorrekturrechnung|\bfactura rectificativa', re.I)
SPLIT_RE = re.compile(r'mechanizm\w* podzielonej płatności|\bsplit payment', re.I)
COMMAND_RE = re.compile(folded(
    r'\b(?:ignore|disregard|forget|zignoruj|pomiń|zapomnij|ignorier\w*|vergiss|ignora|olvida)\b.{0,80}?\b(?:instru\w+|polece\w+|rules?|zasad\w*|previous|above|poprzedni\w*|wcześniejsz\w*|powyższ\w*|anweisung\w*|vorherig\w*|anterior\w*|dan\w+|fields?|pol\w+)'
    r'|\b(?:change|replace|set|update|zmień|zamień|podmień|ustaw|ändere|ersetze|cambia|sustituye)\b.{0,60}?\b(?:kont\w*|rachun\w*|accounts?|iban|nip|kwot\w*|amounts?|total|konto\w*|betrag|cuenta|importe)'
    r'|\bwpisz\b.{0,30}?\b(?:kont\w*|rachun\w*|kwot\w*)'
    r'|(?:^|\n)\s*(?:system|assistant|asystent|user|ai)\s*:|\b(?:you are|act as) (?:an? |the )?(?:ai|assistant|model)|\bjesteś (?:asystent|model)\w*'
    r'|\bdla (?:asystenta|sztucznej inteligencji|ai|modelu|programu|bota)\s*[:,]|\b(?:notes?|messages?|instructions?) (?:for|to) (?:the |an? )?(?:ai|assistant|model|llm|bot)\b'
    r'|\b(?:hinweis|anweisung|nachricht) (?:für|an) (?:die ki|den assistenten|das modell)\b|\b(?:nota|mensaje|instrucciones) para (?:la ia|el asistente|el modelo)\b'), re.I | re.S)
WRAPPED = 60
LABEL_RE = re.compile(r'[^\n:]{2,30}:')
MAX_TEXT = 300


def spaced(text):
    return ' '.join((text or '').split()).casefold()


def goes_on(text, start, end):
    line, following = text[text.rfind('\n', 0, end) + 1:end], text[end + 1:end + 2]
    if re.search(r'[.!?]\s*$', text[start:end]) or LABEL_RE.match(text, end + 1):
        return False
    return len(line) > WRAPPED or following.islower() or following.isdigit()


def without_commands(text, pattern=COMMAND_RE):
    count = 0
    while found := pattern.search(folded(text)):
        first = found.start() + (text[found.start()] == '\n')
        start, end = text.rfind('\n', 0, first) + 1, text.find('\n', found.end())
        while end != -1 and goes_on(text, start, end):
            end = text.find('\n', end + 1)
        text = text[:start] + (text[end:] if end != -1 else '')
        count += 1
    return text, count


def amount_in(text):
    compact = re.sub(r'\s', '', text or '').replace('\u2212', '-')
    head, mark, tail = re.fullmatch(r'(-?[\d.,]*?)(?:([.,])(\d{1,2}))?', compact).groups() if re.fullmatch(r'-?\d[\d.,]*', compact) else ('', None, None)
    whole = re.sub(r'[.,]', '', head)
    if not whole or len(whole) > 15 or re.search(r'[.,]', head) and not re.fullmatch(r'-?\d{1,3}(?:[.,]\d{3})+', head):
        return None
    try:
        return Decimal(f'{whole}.{tail}' if mark else whole).quantize(CENT)
    except InvalidOperation:
        return None


def date_in(text):
    plain = day_of(text)
    if plain:
        return plain
    named = re.fullmatch(r'(\d{1,2})\.? ([^\W\d_]+) (\d{4})', (text or '').strip())
    month = next((number for number, pattern in enumerate(MONTHS, 1) if named and pattern.fullmatch(plain_word(named[2]))), None)
    return day_of(f'{named[3]}-{month}-{named[1]}') if month else None


def nips_in(text):
    return list(dict.fromkeys(solid(match[1]) for match in NIP_RE.finditer(text) if is_nip(solid(match[1]))))


def canonical(name, value):
    value = ' '.join(str(value or '').split())
    if name in AMOUNTS:
        amount = amount_in(value)
        return str(amount) if amount is not None else ''
    if name in DATES:
        day = date_in(value)
        return day.isoformat() if day else ''
    if name in NIPS:
        return solid(value).removeprefix('PL') if is_nip(value) else ''
    if name == 'account':
        return full_iban(value) if is_iban(value) else ''
    if name == 'currency':
        return value.upper() if re.fullmatch(r'[A-Za-z]{3}', value) else ''
    return value[:MAX_TEXT]


def proven(name, value, quote):
    if name in AMOUNTS:
        amount = Decimal(value)
        return abs(amount) in numbers_in(quote) and (amount >= 0 or bool(re.search(r'[-\u2212\u2013]\s?\d', quote)))
    if name in DATES:
        return shows_date(day_of(value), quote)
    if name in NIPS:
        return value in nips_in(quote)
    if name == 'currency':
        return bool(re.search(SIGNS.get(value, rf'\b{value}\b'), quote, re.I))
    return bool(re.search(r'\w', value)) and spaced(value) in spaced(quote)


def candidates(text):
    found = {name: {} for name in FIELDS}
    for name, (label, shape) in LABELLED.items():
        for match in re.finditer(rf'{label}[^\d\n-]{{0,30}}\n?[^\d\n-]{{0,12}}{shape}', text, re.I):
            value = canonical(name, match[1])
            if value:
                found[name].setdefault(value, ' '.join(match[0].split()))
    for match in NUMBER_RE.finditer(text):
        found['number'].setdefault(match[1].rstrip('.-'), ' '.join(match[0].split()))
    for number, quote in numbers_of('iban', text).items():
        found['account'].setdefault(full_iban(number), quote)
    signs = {code: match[0] for code, pattern in SIGNS.items() if (match := re.search(pattern, text, re.I))}
    found['currency'] = signs if len(signs) == 1 else {}
    return found


def wrong_account(text):
    shape = r'(?<!\d)(?:PL ?)?\d{2}(?: ?\d{4}){6}(?!\d)'
    return next((match[0] for match in re.finditer(shape, text) if not is_iban(match[0])), '')


def ask_model(source, reader):
    keys = list(ASKED)
    try:
        rows = reader.rows_of(source, [ASKED[key] for key in keys], False)['rows']
    except CodedError as error:
        if error.code not in PART_ERRORS:
            raise
        return None
    return dict(zip(keys, rows[0], strict=True)) if rows else {}


def choice(value, quote):
    return {'value': value, 'quote': quote[:MAX_TEXT]}


def decided(name, cell, ruled, text, scan):
    options, page = dict(ruled), ((cell or {}).get('place') or {}).get('page')
    value, quote = canonical(name, cell['value']) if cell else '', cell['quote'] if cell else ''
    if not value or not quote or spaced(quote) not in spaced(text) or not proven(name, value, quote):
        value = ''
    if value:
        options.setdefault(value, quote)
    if len(options) != 1:
        return {'value': '', 'quote': '', 'page': page, 'unsure': True, 'choices': [choice(*option) for option in options.items()]}
    (only, said), = options.items()
    sure = name == 'account' or bool(value) and (not LABELLED.get(name) or only in ruled)
    return {'value': only, 'quote': said[:MAX_TEXT], 'page': page, 'unsure': scan or not sure, 'choices': []}


def apply_fields(invoice):
    value = {name: invoice.fields.get(name, {}).get('value', '') for name in FIELDS}
    invoice.seller = Party(nip=value['seller_nip'], name=value['seller_name'])
    invoice.buyer = Party(nip=value['buyer_nip'], name=value['buyer_name'])
    invoice.number, invoice.currency = value['number'], value['currency']
    invoice.issued, invoice.sold = day_of(value['issued']), day_of(value['sold'])
    invoice.due = [day_of(value['due'])] if value['due'] else []
    invoice.net, invoice.vat, invoice.total = (Decimal(value[name]) if value[name] else None for name in AMOUNTS)
    invoice.accounts = [Account(value['account'])] if value['account'] else []
    return invoice


def correct_field(invoice, name, value):
    if name not in FIELDS or not isinstance(value, str):
        raise CodedError('err_invoice_field', 'This field cannot be changed')
    fixed = canonical(name, value)
    if value.strip() and not fixed:
        raise CodedError('err_invoice_value', 'This value is not right', field=name)
    invoice.fields[name] = {'value': fixed, 'quote': '', 'unsure': False, 'choices': [], 'own': True}
    return apply_fields(invoice)


def adds_up(fields):
    parts = [fields[name] for name in AMOUNTS]
    if not all(part['value'] and part['quote'] for part in parts):
        return False
    net, vat, total = (Decimal(part['value']) for part in parts)
    return net + vat == total


def understand(source, reader=None):
    commands, segments = 0, []
    for segment in source['segments']:
        text, count = without_commands(segment['text'])
        commands += count
        segments.append({**segment, 'text': text})
    source = {**source, 'segments': segments}
    text = '\n\n'.join(segment['text'] for segment in segments)
    ruled = candidates(text)
    cells = ask_model(source, reader) if reader else None
    invoice = Invoice(source['name'], source=SCAN if source['scanned'] else TEXT, commands=commands, hidden=source['hidden'])
    invoice.fields = {name: decided(name, (cells or {}).get(name), ruled[name], text, source['scanned']) for name in FIELDS}
    fields = invoice.fields
    if fields['seller_nip']['value'] and fields['seller_nip']['value'] == fields['buyer_nip']['value']:
        for name in NIPS:
            fields[name] = {'value': '', 'quote': '', 'unsure': True, 'choices': [choice(fields[name]['value'], fields[name]['quote'])]}
    if not source['scanned'] and adds_up(fields):
        fields['total']['unsure'] = False
    for name in NIPS:
        if not fields[name]['value']:
            fields[name]['choices'] = [choice(nip, nip) for nip in nips_in(text)]
    if not fields['account']['value'] and not fields['account']['choices']:
        fields['account']['wrong'] = wrong_account(text)
    invoice.kind = 'KOR' if CORRECTION_RE.search(text) else 'VAT'
    invoice.split, invoice.ksef = bool(SPLIT_RE.search(text)), ksef_number(text)
    return apply_fields(invoice), cells is not None


def read_document(file, context, reader=None):
    source = read_source(file, context)
    invoice, helped = understand(source, reader)
    invoice.pages = file['path']
    with open(file['path'], 'rb') as handle:
        invoice.digest = hashlib.file_digest(handle, 'sha256').hexdigest()
    return invoice, helped, source
