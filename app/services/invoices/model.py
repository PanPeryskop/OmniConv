import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

XML, TEXT, SCAN = 'xml', 'text', 'scan'
CENT = Decimal('0.01')
ZERO = Decimal(0)
AMOUNT_RE = re.compile(r'-?\d{1,20}(?:\.\d{1,8})?')
CORRECTIONS = ('KOR', 'KOR_ZAL', 'KOR_ROZ')
FINAL = ('ROZ', 'KOR_ROZ')


def amount_of(text):
    if not AMOUNT_RE.fullmatch(text or ''):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def day_of(text):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text or ''):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


@dataclass
class Party:
    nip: str = ''
    tax_id: str = ''
    name: str = ''
    address: list = field(default_factory=list)
    contact: list = field(default_factory=list)
    role: str = ''


@dataclass
class Line:
    number: str = ''
    name: str = ''
    codes: str = ''
    unit: str = ''
    quantity: Decimal | None = None
    price: Decimal | None = None
    price_gross: Decimal | None = None
    discount: Decimal | None = None
    net: Decimal | None = None
    vat: Decimal | None = None
    gross: Decimal | None = None
    rate: str = ''
    before: bool = False


@dataclass
class Part:
    bucket: str
    net: Decimal
    vat: Decimal | None = None
    vat_pln: Decimal | None = None


@dataclass
class Account:
    number: str
    bank: str = ''
    swift: str = ''
    about: str = ''


@dataclass
class Invoice:
    file: str
    source: str = XML
    schema: str = ''
    known: bool = True
    kind: str = ''
    number: str = ''
    ksef: str = ''
    currency: str = ''
    issued: date | None = None
    place: str = ''
    sold: date | None = None
    period: tuple | None = None
    seller: Party = field(default_factory=Party)
    buyer: Party = field(default_factory=Party)
    others: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    order: list = field(default_factory=list)
    order_total: Decimal | None = None
    parts: list = field(default_factory=list)
    net: Decimal | None = None
    vat: Decimal | None = None
    total: Decimal | None = None
    to_pay: Decimal | None = None
    overpaid: Decimal | None = None
    settlement: list = field(default_factory=list)
    rate: Decimal | None = None
    due: list = field(default_factory=list)
    due_text: str = ''
    method: str = ''
    paid: date | bool | None = None
    paid_parts: list = field(default_factory=list)
    accounts: list = field(default_factory=list)
    factor: list = field(default_factory=list)
    corrected: list = field(default_factory=list)
    reason: str = ''
    advances: list = field(default_factory=list)
    marks: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    extra: list = field(default_factory=list)
    more: int = 0
    unread: list = field(default_factory=list)
    split: bool = False
    fields: dict = field(default_factory=dict)
    hidden: int = 0
    commands: int = 0
    pages: str = ''
    digest: str = ''

    def net_total(self):
        return sum((part.net for part in self.parts), ZERO) if self.parts else self.net

    def vat_total(self):
        found = [part.vat for part in self.parts if part.vat is not None]
        return sum(found, ZERO) if found else ZERO if self.parts else self.vat

    def last_due(self):
        return max(self.due, default=None)

    def left(self):
        whole = self.to_pay if self.to_pay is not None else self.total
        if whole is None:
            return None
        return ZERO if self.paid or self.overpaid is not None else whole - sum((amount for _day, amount in self.paid_parts), ZERO)
