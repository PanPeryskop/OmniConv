from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ..forms.checks import full_iban, is_iban, is_nip, solid
from .model import CENT, CORRECTIONS, FINAL, SCAN, XML, ZERO

BAD, LOOK, NOTE = 'bad', 'look', 'note'
RATES = {'1': (23, 22), '2': (8, 7), '3': (5,)}
GROUPS = {
    '23': '1', '22': '1', '8': '2', '7': '2', '5': '3', '4': '4', '3': '4', '0 KR': '6', '0 WDT': '6', '0 EX': '6', '0': '6',
    'zw': '7', 'np I': '8', 'np II': '8', 'np': '8', 'oo': '10',
}
KNOWN_RATES = {
    'FA (2)': {'23', '22', '8', '7', '5', '4', '3', '0', 'zw', 'oo', 'np'},
    'FA (3)': {'23', '22', '8', '7', '5', '4', '3', '0 KR', '0 WDT', '0 EX', 'zw', 'oo', 'np I', 'np II'},
}
NEEDED = ('number', 'seller_nip', 'issued', 'total', 'currency')


def money(value):
    return value.quantize(CENT, ROUND_HALF_UP)


def group_of(bucket):
    return '6' if bucket.startswith('6_') else '8' if bucket == '9' else bucket


def problem(level, code, **details):
    return {'level': level, 'code': code, 'details': details}


def account_right(number):
    return is_iban(number)


def same_account(one, two):
    return full_iban(one) == full_iban(two)


def identity(invoice):
    for party, code in ((invoice.seller, 'seller_nip_wrong'), (invoice.buyer, 'buyer_nip_wrong')):
        if party.nip and not is_nip(party.nip.partition('-')[0]):
            yield problem(BAD, code, nip=party.nip)
    for account in [*invoice.accounts, *invoice.factor]:
        plain = solid(account.number)
        if (plain.isdigit() or plain[:2].isalpha() and plain[2:4].isdigit()) and not account_right(account.number):
            yield problem(BAD, 'account_wrong', account=account.number)


def line_fits(line):
    if line.quantity is None or line.price is None or line.net is None:
        return True
    whole, off = line.quantity * line.price, line.discount or ZERO
    room = CENT + abs(line.quantity) * (CENT / 2 if line.price == money(line.price) else ZERO)
    return any(abs(line.net - value) <= room for value in (whole, whole - off, whole - off * line.quantity, whole + off))


def line_problems(invoice):
    allowed = KNOWN_RATES.get(invoice.schema)
    for number, line in enumerate(invoice.lines, 1):
        name = line.number or str(number)
        if not line_fits(line):
            yield problem(LOOK, 'line_value', line=name, expected=money(line.quantity * line.price - (line.discount or ZERO)), found=line.net)
        if allowed and line.rate and not line.rate.endswith('OSS') and line.rate not in allowed:
            yield problem(LOOK, 'rate_unknown', line=name, rate=line.rate)


def line_sums(invoice):
    sums, gross, unsure = {}, {}, set()
    for line in invoice.lines:
        group = '5' if line.rate.endswith('OSS') else GROUPS.get(line.rate, '')
        sign = -1 if line.before else 1
        if not group or line.net is None and line.gross is None:
            unsure.add(group)
        elif line.net is not None:
            sums.setdefault(group, []).append(sign * line.net)
        else:
            gross.setdefault(group, []).append(sign * line.gross)
    return sums, gross, unsure


def sum_problems(invoice):
    if not invoice.lines or not invoice.parts or invoice.kind in (*FINAL, 'ZAL', 'KOR_ZAL') or 'P_PMarzy' in invoice.marks:
        return
    sums, gross, unsure = line_sums(invoice)
    if '' in unsure:
        return
    stated = {}
    for part in invoice.parts:
        old = stated.get(group_of(part.bucket), (ZERO, ZERO))
        stated[group_of(part.bucket)] = old[0] + part.net, old[1] + (part.vat or ZERO)
    for group in sorted({*stated, *sums, *gross}, key=int):
        net, vat = stated.get(group, (ZERO, ZERO))
        if group in unsure or group in sums and group in gross:
            continue
        found, wanted = (sum(gross[group], ZERO), net + vat) if group in gross else (sum(sums.get(group, ()), ZERO), net)
        count = len(gross.get(group) or sums.get(group) or ())
        if abs(found - wanted) > CENT * max(1, count):
            yield problem(LOOK, 'lines_sum', rate=group, expected=found, found=wanted)


def tax_problems(invoice):
    count = max(2, len(invoice.lines))
    for part in invoice.parts:
        rates = RATES.get(part.bucket)
        if rates and part.vat is not None and not any(abs(part.net * rate / 100 - part.vat) <= CENT * count for rate in rates):
            yield problem(LOOK, 'vat_value', rate=part.bucket, expected=money(part.net * rates[0] / 100), found=part.vat)


def total_problems(invoice):
    net, vat = invoice.net_total(), invoice.vat_total()
    if invoice.total is None or net is None or vat is None or not invoice.known:
        return
    if abs(net + vat - invoice.total) > (CENT if not invoice.lines else CENT * 2):
        yield problem(LOOK, 'total_sum', expected=net + vat, found=invoice.total)


def date_problems(invoice, today):
    due = invoice.last_due()
    if due and invoice.issued and due < invoice.issued:
        yield problem(LOOK, 'due_early', due=due, issued=invoice.issued)
    if invoice.issued and invoice.issued > today:
        yield problem(LOOK, 'issued_later', issued=invoice.issued)


def reading_problems(invoice):
    if not invoice.known:
        yield problem(LOOK, 'schema_unknown', schema=invoice.schema)
    for name, text in invoice.unread[:5]:
        yield problem(LOOK, 'value_unread', name=name, text=text)
    if invoice.source == XML:
        return
    missing = [name for name in NEEDED if not (invoice.seller.nip if name == 'seller_nip' else getattr(invoice, name))]
    if missing:
        yield problem(LOOK, 'fields_missing', fields=missing)
    wrong = invoice.fields.get('account', {}).get('wrong')
    if wrong:
        yield problem(BAD, 'account_wrong', account=wrong)
    if any(field.get('unsure') and field.get('value') for field in invoice.fields.values()):
        yield problem(LOOK, 'fields_unsure')
    if invoice.source == SCAN:
        yield problem(NOTE, 'read_from_scan')
    if invoice.hidden:
        yield problem(LOOK, 'hidden_text', count=invoice.hidden)
    if invoice.commands:
        yield problem(LOOK, 'command_text', count=invoice.commands)


def problems(invoice, today=None):
    today = today or date.today()
    found = [*reading_problems(invoice), *identity(invoice), *line_problems(invoice), *sum_problems(invoice), *tax_problems(invoice), *total_problems(invoice), *date_problems(invoice, today)]
    if invoice.factor:
        found.append(problem(NOTE, 'factor'))
    return found


def key_of(invoice):
    seller = solid(invoice.seller.nip or invoice.seller.tax_id).removeprefix('PL')
    return (seller, ''.join(invoice.number.split()).casefold()) if seller and invoice.number else None


def repeated(invoices):
    first, found = {}, {}
    for index, invoice in enumerate(invoices):
        keys = [key for key in (key_of(invoice), invoice.digest or None, invoice.ksef or None) if key]
        earlier = next((first[key] for key in keys if key in first), None)
        if earlier is not None:
            found[index] = earlier
        for key in keys:
            first.setdefault(key, index)
    return found


def is_correction(invoice):
    return invoice.kind in CORRECTIONS or invoice.total is not None and invoice.total < Decimal(0)
