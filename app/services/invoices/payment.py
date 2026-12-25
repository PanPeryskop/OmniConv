import base64
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import cv2
import numpy

from ..forms.checks import full_iban, is_iban, is_nip, solid
from .checks import is_correction
from .model import CENT, ZERO

KSEF_IN_TITLE = date(2027, 1, 1)
FACTOR_ROLE = '1'
MAX_ZBP, MAX_ZBP_NAME, MAX_ZBP_TITLE = 160, 20, 32
MAX_EPC, MAX_EPC_NAME, MAX_EPC_TEXT = 331, 70, 140
MOST = Decimal('999999999.99')
FORBIDDEN_RE = re.compile(r'[^\w ,./\\\-@#&*]')
FRAME, DOT = 4, 8
CHECKED_FIELDS = ('total', 'account', 'number', 'currency')


@dataclass
class Transfer:
    name: str = ''
    account: str = ''
    amount: Decimal | None = None
    currency: str = ''
    title: str = ''
    ksef: str = ''
    kind: str = ''
    reason: str = ''
    notes: list = field(default_factory=list)
    code: str = ''


def clean(text):
    return ' '.join(FORBIDDEN_RE.sub(' ', text or '').split())


def receiver(invoice):
    if invoice.factor:
        return next((party.name for party in invoice.others if party.role == FACTOR_ROLE), ''), invoice.factor
    return invoice.seller.name, invoice.accounts


def between_companies(invoice):
    return is_nip(invoice.seller.nip) and is_nip(invoice.buyer.nip)


def refusal(invoice, transfer, accounts):
    if not invoice.known:
        return 'schema'
    if invoice.paid:
        return 'paid'
    if is_correction(invoice):
        return 'correction'
    if invoice.kind == 'ZAL' and not invoice.due:
        return 'advance'
    if any(invoice.fields.get(name, {}).get('unsure') for name in CHECKED_FIELDS):
        return 'check'
    if transfer.amount is None or not ZERO < transfer.amount <= MOST or transfer.amount != transfer.amount.quantize(CENT):
        return 'amount'
    if not accounts:
        return 'no_account'
    if len(accounts) > 1:
        return 'many_accounts'
    if not is_iban(transfer.account):
        return 'account'
    if transfer.currency not in ('PLN', 'EUR') or transfer.currency == 'PLN' and not transfer.account.startswith('PL'):
        return 'currency'
    if not transfer.name or not transfer.title:
        return 'names'
    return 'split' if invoice.split else ''


def zbp_text(nip, transfer):
    grosze = f'{int(transfer.amount * 100):06}'
    return '|'.join((nip, 'PL', transfer.account[2:], grosze, transfer.name, transfer.title, '', '', ''))


def epc_text(transfer):
    said = ' '.join(filter(None, (transfer.title, transfer.ksef)))
    return '\n'.join(('BCD', '002', '1', 'SCT', '', transfer.name, transfer.account, f'EUR{transfer.amount.quantize(CENT):f}', '', '', said))


def zbp(invoice, transfer, today, private):
    if between_companies(invoice) and not private:
        if today >= KSEF_IN_TITLE:
            return 'ksef'
        transfer.notes.append('ksef_soon')
    if len(transfer.title) > MAX_ZBP_TITLE:
        return 'title'
    transfer.name = transfer.name[:MAX_ZBP_NAME].strip()
    nip = '' if invoice.factor or not is_nip(invoice.seller.nip) else solid(invoice.seller.nip).removeprefix('PL')
    transfer.kind, transfer.code = 'zbp', zbp_text(nip, transfer)
    return '' if len(transfer.code) <= MAX_ZBP else 'title'


def epc(invoice, transfer, today, private):
    transfer.name = transfer.name[:MAX_EPC_NAME].strip()
    transfer.kind, transfer.code = 'epc', epc_text(transfer)
    if between_companies(invoice) and not private and not transfer.ksef:
        if today >= KSEF_IN_TITLE:
            return 'ksef'
        transfer.notes.append('ksef_soon')
    return '' if len(transfer.code.split('\n')[-1]) <= MAX_EPC_TEXT and len(transfer.code.encode()) <= MAX_EPC else 'title'


def transfer_of(invoice, today=None, private=False):
    today = today or date.today()
    name, accounts = receiver(invoice)
    numbers = list(dict.fromkeys(full_iban(account.number) for account in accounts))
    transfer = Transfer(clean(name), numbers[0] if len(numbers) == 1 else '', invoice.left(), invoice.currency, clean(invoice.number), invoice.ksef)
    if invoice.factor:
        transfer.notes.append('factor')
    transfer.reason = refusal(invoice, transfer, numbers) or (zbp if transfer.currency == 'PLN' else epc)(invoice, transfer, today, private)
    if transfer.reason:
        transfer.kind = transfer.code = ''
    return transfer


def qr_modules(text, level):
    params = cv2.QRCodeEncoder_Params()
    params.correction_level, params.mode = level, cv2.QRCodeEncoder_MODE_BYTE
    return cv2.QRCodeEncoder_create(params).encode(text)


def qr_png(transfer):
    level = cv2.QRCodeEncoder_CORRECT_LEVEL_L if transfer.kind == 'zbp' else cv2.QRCodeEncoder_CORRECT_LEVEL_M
    modules = qr_modules(transfer.code, level)
    dark = numpy.argwhere(modules == 0)
    (top, left), (bottom, right) = dark.min(axis=0), dark.max(axis=0)
    drawn = numpy.pad(modules[top:bottom + 1, left:right + 1], FRAME, constant_values=255)
    return cv2.imencode('.png', numpy.kron(drawn, numpy.ones((DOT, DOT), numpy.uint8)))[1].tobytes()


def qr_picture(transfer):
    return f'data:image/png;base64,{base64.b64encode(qr_png(transfer)).decode()}'
