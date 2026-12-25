from html import escape

SELLER_NIP = '1111111111'
BUYER_NIP = '2222222222'
FACTOR_NIP = '3333333333'
SPACES = {'FA (2)': 'http://crd.gov.pl/wzor/2023/06/29/12648/', 'FA (3)': 'http://crd.gov.pl/wzor/2025/06/25/13775/', 'FA (9)': 'http://crd.gov.pl/wzor/2031/01/01/99999/'}
HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n'


def iban(body, country='PL'):
    rest = int(''.join(str(int(char, 36)) for char in f'{body}{country}00')) % 97
    return f'{country}{98 - rest:02}{body}'


ACCOUNT = iban('999900000000000000000001')[2:]
OTHER_ACCOUNT = iban('999900000000000000000002')[2:]
EURO_ACCOUNT = iban('999900000000001234', 'DE')


def tags(**values):
    return ''.join(f'<{name}>{escape(str(value))}</{name}>' for name, value in values.items() if value not in (None, ''))


def party(tag, nip, name, address='ul. Zmyślona 1', town='00-001 Testowo', more='', ids=''):
    return f'<{tag}><DaneIdentyfikacyjne>{ids or tags(NIP=nip)}{tags(Nazwa=name)}</DaneIdentyfikacyjne><Adres>{tags(KodKraju="PL", AdresL1=address, AdresL2=town)}</Adres>{more}</{tag}>'


def line(number, name='Usługa testowa', quantity='1', price='100.00', net='100.00', rate='23', **more):
    return f'<FaWiersz>{tags(NrWierszaFa=number, P_7=name, P_8A="szt.", P_8B=quantity, P_9A=price, P_11=net, P_12=rate, **more)}</FaWiersz>'


def payment(account=ACCOUNT, due='2026-12-31', inside='', **more):
    return (
        f'<Platnosc>{inside}{f"<TerminPlatnosci>{tags(Termin=due)}</TerminPlatnosci>" if due else ""}{tags(FormaPlatnosci="6", **more)}'
        f'{f"<RachunekBankowy>{tags(NrRB=account, NazwaBanku="Bank Testowy")}</RachunekBankowy>" if account else ""}</Platnosc>')


def invoice_xml(
        number='FV/1/2026', schema='FA (3)', currency='PLN', issued='2026-12-01', kind='VAT', sums=None, total='123.00', lines=None, pay=None, seller=None, buyer=None, third='',
        split='2', after='', before_kind='', foot='', head=HEAD, name='Firma Zmyślona Sp. z o.o.', nip=SELLER_NIP):
    sums = {'P_13_1': '100.00', 'P_14_1': '23.00'} if sums is None else sums
    return (
        f'{head}<Faktura xmlns="{SPACES[schema]}"><Naglowek><KodFormularza kodSystemowy="{schema}" wersjaSchemy="1-0E">FA</KodFormularza><WariantFormularza>3</WariantFormularza></Naglowek>'
        f'{seller or party("Podmiot1", nip, name)}{buyer or party("Podmiot2", BUYER_NIP, "Kupujący Testowy S.A.")}{third}'
        f'<Fa>{tags(KodWaluty=currency, P_1=issued, P_1M="Testowo", P_2=number, P_6=issued, **sums, P_15=total)}'
        f'<Adnotacje>{tags(P_16="2", P_17="2", P_18="2", P_18A=split)}<Zwolnienie><P_19N>1</P_19N></Zwolnienie><P_23>2</P_23><PMarzy><P_PMarzyN>1</P_PMarzyN></PMarzy></Adnotacje>'
        f'{before_kind}{tags(RodzajFaktury=kind)}{after}{line(1) if lines is None else lines}{payment() if pay is None else pay}</Fa>{foot}</Faktura>').encode()


def correction_xml():
    changed = '<PrzyczynaKorekty>zły rabat</PrzyczynaKorekty><DaneFaKorygowanej><DataWystFaKorygowanej>2026-11-02</DataWystFaKorygowanej><NrFaKorygowanej>FV/7/2026</NrFaKorygowanej><NrKSeFN>1</NrKSeFN></DaneFaKorygowanej>'
    return invoice_xml(
        'KOR/1/2026', kind='KOR', sums={'P_13_1': '-20.00', 'P_14_1': '-4.60'}, total='-24.60', after=changed,
        lines=line(1, StanPrzed='1') + line(2, price='80.00', net='80.00'), pay='')


def advance_xml():
    order = '<Zamowienie><WartoscZamowienia>1230.00</WartoscZamowienia><ZamowienieWiersz>' + tags(NrWierszaZam='1', P_7Z='Szafa na wymiar', P_8AZ='szt.', P_8BZ='1', P_9AZ='1000.00', P_11NettoZ='1000.00', P_11VatZ='230.00', P_12Z='23') + '</ZamowienieWiersz></Zamowienie>'
    paid = f'<Platnosc>{tags(Zaplacono="1", DataZaplaty="2026-12-01", FormaPlatnosci="6")}</Platnosc>'
    return invoice_xml('ZAL/1/2026', kind='ZAL', lines='', pay=paid + order)


def foreign_xml():
    return invoice_xml(
        'EX/1/2026', currency='EUR', sums={'P_13_1': '1000.00', 'P_14_1': '230.00', 'P_14_1W': '989.00'}, total='1230.00',
        lines=line(1, price='1000.00', net='1000.00', KursWaluty='4.3000'), pay=payment(iban('999900000000000000000003')))


def paper_text(account=ACCOUNT, extra='', number='FV/12/2026', total='1 230,00'):
    groups = ' '.join([account[:2], *(account[start:start + 4] for start in range(2, 26, 4))])
    return (
        f'Faktura VAT nr {number}\nData wystawienia: 01.12.2026\nData sprzedaży: 30.11.2026\n\nSprzedawca: Firma Zmyślona Sp. z o.o.\nul. Zmyślona 1, 00-001 Testowo\nNIP: 111-111-11-11\n\n'
        f'Nabywca: Kupujący Testowy S.A.\nNIP: 222-222-22-22\n\nUsługa testowa 1 szt. 1 000,00\nNetto: 1 000,00 PLN\nVAT 23%: 230,00 PLN\n{extra}'
        f'Do zapłaty: {total} PLN\nTermin płatności: 15.12.2026\nNumer konta: {groups}\n')


def paper_pdf(text, picture=False, hidden=''):
    import pymupdf

    from tests.form_files import put
    with pymupdf.open() as doc:
        page = doc.new_page()
        for index, words in enumerate(text.split('\n')):
            if words:
                put(page, 50, 60 + index * 16, words, 11)
        if hidden:
            page.insert_text((50, 800), hidden, fontsize=9, color=(1, 1, 1))
        if not picture:
            return doc.tobytes()
        drawn = page.get_pixmap(dpi=150)
        return drawn.tobytes('png')


ANSWERS = {
    'seller_name': ('Firma Zmyślona Sp. z o.o.', 'text', 'Sprzedawca: Firma Zmyślona Sp. z o.o.'), 'seller_nip': ('1111111111', 'text', 'NIP: 111-111-11-11'),
    'buyer_name': ('Kupujący Testowy S.A.', 'text', 'Nabywca: Kupujący Testowy S.A.'), 'buyer_nip': ('2222222222', 'text', 'NIP: 222-222-22-22'),
    'number': ('FV/12/2026', 'text', 'Faktura VAT nr FV/12/2026'), 'issued': ('2026-12-01', 'date', 'Data wystawienia: 01.12.2026'),
    'sold': ('2026-11-30', 'date', 'Data sprzedaży: 30.11.2026'), 'due': ('2026-12-15', 'date', 'Termin płatności: 15.12.2026'),
    'net': ('1000', 'number', 'Netto: 1 000,00 PLN'), 'vat': ('230', 'number', 'VAT 23%: 230,00 PLN'), 'total': ('1230', 'number', 'Do zapłaty: 1 230,00 PLN'),
    'currency': ('PLN', 'text', '1 230,00 PLN'),
}


class FakeReader:
    def __init__(self, **changes):
        self.answers, self.seen = {**ANSWERS, **changes}, ''

    def rows_of(self, source, columns, many, whole=False):
        self.seen = '\n'.join(segment['text'] for segment in source['segments'])
        cells = [{'value': value, 'kind': kind, 'unit': '', 'quote': quote, 'place': None, 'unsure': False} for value, kind, quote in self.answers.values()]
        return {'rows': [cells], 'problem': None, 'lost': 0, 'read': None}
