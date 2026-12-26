import hashlib
import os
import re

from lxml import etree

from ...utils.exceptions import CodedError
from .model import ZERO, Account, Invoice, Line, Part, Party, amount_of, day_of

MAX_BYTES = 20 * 1024 ** 2
MAX_EXTRA = 300
MAX_TEXT = 4000
SCHEMAS = {
    'http://crd.gov.pl/wzor/2023/06/29/12648/': 'FA (2)',
    'http://crd.gov.pl/wzor/2025/06/25/13775/': 'FA (3)',
}
BUCKETS = ('1', '2', '3', '4', '5', '6_1', '6_2', '6_3', '7', '8', '9', '10', '11')
KSEF_RE = re.compile(r'(?<![0-9A-Z])(\d{10}|M\d{9}|[A-Z]{3}\d{7})-(20\d{6})-([0-9A-F]{6})-?([0-9A-F]{6})-([0-9A-F]{2})(?![0-9A-F])', re.I)
NO_FLAGS = {'P_16', 'P_17', 'P_18', 'P_18A', 'P_23', 'P_42_5', 'JST', 'GV'}
ABSENT = {'P_19N', 'P_22N', 'P_PMarzyN', 'UU_ID', 'UU_IDZ', 'PrefiksPodatnika'}
MARKS = ('P_16', 'P_17', 'P_18', 'P_18A', 'P_23', 'P_PMarzy')
LINE_CODES = ('Indeks', 'GTIN', 'PKWiU', 'CN', 'PKOB', 'GTU')


def crc8(text):
    value = 0
    for byte in text.encode('ascii'):
        value ^= byte
        for _bit in range(8):
            value = (value << 1 ^ 0x07 if value & 0x80 else value << 1) & 0xFF
    return value


def ksef_number(text):
    for found in KSEF_RE.finditer(text or ''):
        issuer, day, first, second, check = (part.upper() for part in found.groups())
        body = f'{issuer}-{day}-{first}{second}'
        if day_of(f'{day[:4]}-{day[4:6]}-{day[6:]}') and f'{crc8(body):02X}' == check:
            return f'{body}-{check}'
    return ''


def open_xml(data):
    if len(data) > MAX_BYTES:
        raise CodedError('err_invoice_large', 'The file is too large for an invoice')
    try:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True))
    except (etree.XMLSyntaxError, ValueError):
        raise CodedError('err_invoice_xml', 'This XML file cannot be read') from None
    details = root.getroottree().docinfo
    if details.doctype or details.internalDTD is not None:
        raise CodedError('err_invoice_doctype', 'This XML file has parts that invoices never have')
    return root


def name_of(node):
    return etree.QName(node).localname


class Tree:
    def __init__(self, root):
        self.root = root
        self.used = set()
        self.unread = []

    def nodes(self, node, *path):
        found = [] if node is None else [node]
        for name in path:
            found = [child for parent in found for child in parent if name_of(child) == name]
        return found

    def node(self, node, *path):
        return next(iter(self.nodes(node, *path)), None)

    def value(self, node):
        self.used.add(node)
        return ' '.join(''.join(node.itertext()).split())[:MAX_TEXT]

    def text(self, node, *path):
        found = self.node(node, *path)
        return '' if found is None else self.value(found)

    def texts(self, node, *path):
        return [self.value(found) for found in self.nodes(node, *path)]

    def read(self, node, path, change):
        text = self.text(node, *path)
        value = change(text) if text else None
        if text and value is None:
            self.unread.append((path[-1], text[:60]))
        return value

    def amount(self, node, *path):
        return self.read(node, path, amount_of)

    def day(self, node, *path):
        return self.read(node, path, day_of)

    def flag(self, node, *path):
        return self.text(node, *path) == '1'

    def rest(self):
        found, more = [], 0
        for node in self.root.iter(etree.Element):
            if len(node) or node in self.used:
                continue
            name, value = name_of(node), ' '.join((node.text or '').split())
            if not value or name in ABSENT or name in NO_FLAGS and value == '2':
                continue
            if len(found) >= MAX_EXTRA:
                more += 1
                continue
            above = [name_of(parent) for parent in node.iterancestors()][:-1]
            found.append((' › '.join([*reversed(above[:2]), name]), value[:MAX_TEXT]))
        return found, more


def party_of(tree, node):
    if node is None:
        return Party()
    own = tree.node(node, 'DaneIdentyfikacyjne')
    vat, other = tree.text(own, 'NrVatUE'), tree.text(own, 'NrID')
    tax_id = f'{tree.text(own, "KodUE")}{vat}' if vat else ' '.join(filter(None, (tree.text(own, 'KodKraju'), other)))
    tree.text(own, 'BrakID')
    address = [text for name in ('AdresL1', 'AdresL2') if (text := tree.text(node, 'Adres', name))]
    country = tree.text(node, 'Adres', 'KodKraju')
    contact = [text for item in tree.nodes(node, 'DaneKontaktowe') for name in ('Email', 'Telefon', 'EmailPU', 'TelefonPU') if (text := tree.text(item, name))]
    return Party(
        tree.text(own, 'NIP') or tree.text(own, 'IDWew'), tax_id, tree.text(own, 'Nazwa'), address + ([country] if country and country != 'PL' else []), contact,
        tree.text(node, 'Rola') or tree.text(node, 'OpisRoli'))


def line_of(tree, node, end=''):
    codes = [f'{name}: {text}' for name in LINE_CODES if (text := tree.text(node, name + end))]
    rate = tree.text(node, f'P_12{end}')
    special = tree.text(node, f'P_12{end}_XII')
    amounts = {'net': f'P_11{"Netto" if end else ""}{end}', 'vat': 'P_11VatZ' if end else 'P_11Vat', 'gross': '' if end else 'P_11A', 'price': f'P_9A{end}', 'price_gross': '' if end else 'P_9B', 'discount': '' if end else 'P_10'}
    return Line(
        tree.text(node, 'NrWierszaZam' if end else 'NrWierszaFa'), tree.text(node, f'P_7{end}'), ', '.join(codes), tree.text(node, f'P_8A{end}'), tree.amount(node, f'P_8B{end}'),
        **{key: tree.amount(node, name) for key, name in amounts.items() if name}, rate=rate or (f'{special} OSS' if special else ''), before=tree.flag(node, f'StanPrzed{end}'))


def account_of(tree, node):
    return Account(tree.text(node, 'NrRB'), tree.text(node, 'NazwaBanku'), tree.text(node, 'SWIFT'), tree.text(node, 'OpisRachunku'))


def read_payment(tree, invoice, node):
    if node is None:
        return
    whole = tree.text(node, 'ZnacznikZaplatyCzesciowej') == '2'
    day = tree.day(node, 'DataZaplaty')
    invoice.paid = day or True if tree.flag(node, 'Zaplacono') or whole else None
    invoice.paid_parts = [(tree.day(item, 'DataZaplatyCzesciowej'), tree.amount(item, 'KwotaZaplatyCzesciowej') or ZERO) for item in tree.nodes(node, 'ZaplataCzesciowa')]
    invoice.due = [day for item in tree.nodes(node, 'TerminPlatnosci') if (day := tree.day(item, 'Termin'))]
    described = [' '.join(tree.texts(item)) or tree.value(item) for item in tree.nodes(node, 'TerminPlatnosci', 'TerminOpis') if not len(item)]
    described += [' '.join(tree.value(part) for part in item) for item in tree.nodes(node, 'TerminPlatnosci', 'TerminOpis') if len(item)]
    invoice.due_text = '; '.join(described)
    invoice.method = tree.text(node, 'FormaPlatnosci') or tree.text(node, 'OpisPlatnosci')
    tree.text(node, 'PlatnoscInna')
    invoice.accounts = [account_of(tree, item) for item in tree.nodes(node, 'RachunekBankowy')]
    invoice.factor = [account_of(tree, item) for item in tree.nodes(node, 'RachunekBankowyFaktora')]


def read_notes(tree, invoice, main):
    notes = tree.node(main, 'Adnotacje')
    for name in MARKS:
        if tree.flag(notes, *(('PMarzy', name) if name == 'P_PMarzy' else (name,))):
            invoice.marks.append(name)
    invoice.split = 'P_18A' in invoice.marks
    if tree.flag(notes, 'Zwolnienie', 'P_19'):
        invoice.marks.append('P_19')
        invoice.notes += [text for name in ('P_19A', 'P_19B', 'P_19C') if (text := tree.text(notes, 'Zwolnienie', name))]
    invoice.notes += [f'{tree.text(item, "Klucz")}: {tree.text(item, "Wartosc")}' for item in tree.nodes(main, 'DodatkowyOpis') if not tree.text(item, 'NrWiersza')]
    invoice.notes += tree.texts(tree.root, 'Stopka', 'Informacje', 'StopkaFaktury')


def read_corrections(tree, invoice, main):
    invoice.reason = tree.text(main, 'PrzyczynaKorekty')
    for item in tree.nodes(main, 'DaneFaKorygowanej'):
        tree.text(item, 'NrKSeF')
        tree.text(item, 'NrKSeFN')
        invoice.corrected.append((tree.text(item, 'NrFaKorygowanej'), tree.day(item, 'DataWystFaKorygowanej'), tree.text(item, 'NrKSeFFaKorygowanej')))
    for item in tree.nodes(main, 'FakturaZaliczkowa'):
        tree.text(item, 'NrKSeFZN')
        invoice.advances.append(tree.text(item, 'NrFaZaliczkowej') or tree.text(item, 'NrKSeFFaZaliczkowej'))


def read_settlement(tree, invoice, node):
    for name, sign in (('Obciazenia', 1), ('Odliczenia', -1)):
        for item in tree.nodes(node, name):
            invoice.settlement.append((tree.text(item, 'Powod'), sign * (tree.amount(item, 'Kwota') or ZERO)))
    tree.text(node, 'SumaObciazen')
    tree.text(node, 'SumaOdliczen')
    invoice.to_pay, invoice.overpaid = tree.amount(node, 'DoZaplaty'), tree.amount(node, 'DoRozliczenia')


def read_invoice(data, file):
    root = open_xml(data)
    tree = Tree(root)
    main = tree.node(root, 'Fa')
    if name_of(root) != 'Faktura' or main is None:
        raise CodedError('err_invoice_kind', 'This XML file is not an invoice from KSeF')
    code = tree.node(root, 'Naglowek', 'KodFormularza')
    space = etree.QName(root).namespace or ''
    schema = SCHEMAS.get(space, '')
    invoice = Invoice(file, schema=schema or (code.get('kodSystemowy') if code is not None else '') or space, known=bool(schema), digest=hashlib.sha256(data).hexdigest())
    for name in ('KodFormularza', 'WariantFormularza', 'DataWytworzeniaFa', 'SystemInfo'):
        tree.text(root, 'Naglowek', name)
    invoice.seller, invoice.buyer = party_of(tree, tree.node(root, 'Podmiot1')), party_of(tree, tree.node(root, 'Podmiot2'))
    invoice.others = [party_of(tree, node) for node in tree.nodes(root, 'Podmiot3')]
    invoice.kind, invoice.number, invoice.currency = tree.text(main, 'RodzajFaktury'), tree.text(main, 'P_2'), tree.text(main, 'KodWaluty')
    invoice.issued, invoice.place, invoice.sold = tree.day(main, 'P_1'), tree.text(main, 'P_1M'), tree.day(main, 'P_6')
    period = tree.day(main, 'OkresFa', 'P_6_Od'), tree.day(main, 'OkresFa', 'P_6_Do')
    invoice.period = period if any(period) else None
    for bucket in BUCKETS:
        net = tree.amount(main, f'P_13_{bucket}')
        vat, converted = tree.amount(main, f'P_14_{bucket}'), tree.amount(main, f'P_14_{bucket}W')
        if net is not None or vat is not None:
            invoice.parts.append(Part(bucket, net or ZERO, vat, converted))
    invoice.total, invoice.rate = tree.amount(main, 'P_15'), tree.amount(main, 'KursWalutyZ')
    invoice.lines = [line_of(tree, node) for node in tree.nodes(main, 'FaWiersz')]
    ordered = tree.node(main, 'Zamowienie')
    invoice.order_total = tree.amount(ordered, 'WartoscZamowienia')
    invoice.order = [line_of(tree, node, 'Z') for node in tree.nodes(ordered, 'ZamowienieWiersz')]
    read_corrections(tree, invoice, main)
    read_settlement(tree, invoice, tree.node(main, 'Rozliczenie'))
    read_payment(tree, invoice, tree.node(main, 'Platnosc'))
    read_notes(tree, invoice, main)
    if not invoice.known and not (invoice.number and invoice.total is not None):
        raise CodedError('err_invoice_kind', 'This XML file is not an invoice from KSeF')
    invoice.extra, invoice.more = tree.rest()
    invoice.unread = tree.unread
    invoice.ksef = ksef_number(os.path.basename(file))
    return invoice
