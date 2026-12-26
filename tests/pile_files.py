import io
import random
from dataclasses import dataclass

import cv2
import numpy
import pymupdf

A4 = (595, 842)
RECEIPT = (226, 520)
DPI = 200
FILLER = (
    'Strony ustalają zasady współpracy na podstawie wcześniejszych rozmów.', 'Termin wykonania może się zmienić, jeżeli zamawiający nie dostarczy materiałów.',
    'Wszelkie uwagi należy zgłaszać na piśmie w ciągu siedmiu dni.', 'Koszty dojazdu ponosi strona, która prosi o spotkanie.', 'Dokument przechowuje się przez pięć lat od jego podpisania.',
    'W razie sporu strony najpierw próbują się porozumieć.', 'Prace rozpoczynają się po otrzymaniu pierwszej wpłaty.', 'Zamawiający sprawdza wykonane prace i podpisuje protokół.',
)


@dataclass
class Sheet:
    body: str = ''
    head: str = ''
    foot: str = ''
    size: tuple = A4
    turn: int = 0
    blank: str = ''
    document: int = -1


def filler(count, seed=0):
    return ''.join(f'<p>{FILLER[(seed + number) % len(FILLER)]} {FILLER[(seed + 3 * number + 1) % len(FILLER)]}</p>' for number in range(count))


def invoice(number, day, seller, nip, total, pages=1):
    head = f'<p><b>{seller}</b><br>ul. Zmyślona 7, 40-001 Katowice<br>NIP: {nip}</p>'
    first = (
        f'<p style="text-align:right">Data wystawienia: {day}</p><h1>Faktura VAT nr {number}</h1><p>Nabywca: Kawiarnia Pod Zmyślonym Kotem, ul. Testowa 3, Gliwice</p>'
        '<p>1. Papier biurowy A4, 20 ryz</p><p>2. Toner do drukarki, 2 szt.</p>')
    last = f'<p>Razem netto 1 000,00 zł, VAT 230,00 zł</p><p><b>Do zapłaty: {total} zł</b></p><p>Termin płatności: 14 dni</p>'
    if pages == 1:
        return [Sheet(first + last, head)]
    return [Sheet(first + '<p>3. Koperty</p>' * 9, head, f'1/{pages}'), *(Sheet('<p>4. Segregatory</p>' * 5 + last, '', f'{page}/{pages}') for page in range(2, pages + 1))]


def lease():
    sections = [f'<p style="text-align:center">§ {number}</p>{filler(3, number)}' for number in range(1, 11)]
    start = '<h1>Umowa najmu lokalu nr 14/2026</h1><p>zawarta w dniu 3 lutego 2026 r. w Katowicach pomiędzy Janem Testowym a Anną Przykładową.</p>'
    end = '<p>Wynajmujący ........................ &nbsp;&nbsp; Najemca ........................</p>'
    bodies = [''.join(sections[at:at + 2]) for at in range(0, 10, 2)]
    return [Sheet((start if not page else '') + body + (end if page == 4 else ''), '', f'Strona {page + 1} z 5') for page, body in enumerate(bodies)]


def letter():
    head = '<p><b>Urząd Miasta Zmyślonego</b><br>Wydział Komunikacji, ul. Rynkowa 1</p>'
    return [
        Sheet(f'<p style="text-align:right">Zmyślone, 18 marca 2026 r.</p><p>Znak: WK.5410.77.2026</p><h2>Wezwanie do uzupełnienia wniosku</h2><p>Szanowna Pani,</p>{filler(6, 2)}<p>Prosimy o przesłanie brakujących dokumentów, w szczególności kopii dowodu rejestracyjnego oraz</p>', head),
        Sheet(f'<p>potwierdzenia opłaty skarbowej w wysokości 17 zł.</p>{filler(2, 5)}<p>Z poważaniem</p><p>Kierownik Wydziału Komunikacji</p>'),
    ]


def receipt():
    return [Sheet('<p style="font-size:9px;text-align:center"><b>SKLEP ZIELONY LIŚĆ</b><br>ul. Ogrodowa 5, Tychy<br>NIP 5550001122<br>2026-04-09 &nbsp; 17:42<br>PARAGON FISKALNY<br>Chleb 1 x 6,50<br>Masło 1 x 8,20<br>Jabłka 1,2 x 4,00<br><b>SUMA PLN 19,50</b><br>Dziękujemy</p>', size=RECEIPT)]


def task_contract():
    bodies = [
        f'<h1>Umowa o dzieło</h1><p>zawarta dnia 22.05.2026 pomiędzy Fundacją Papierowy Smok a Piotrem Wymyślonym.</p><p>1. Przedmiot umowy</p>{filler(6, 1)}',
        f'<p>2. Wynagrodzenie</p>{filler(5, 4)}<p>3. Terminy</p>{filler(4, 6)}', f'<p>4. Postanowienia końcowe</p>{filler(3, 0)}<p>Zamawiający &nbsp;&nbsp;&nbsp; Wykonawca</p><p>.................... &nbsp;&nbsp;&nbsp; ....................</p>',
    ]
    return [Sheet(body, '', f'- {number} -') for number, body in enumerate(bodies, 1)]


def note():
    return [Sheet('<p>Pani Marto, klucze do piwnicy zostawiam u sąsiadki spod czwórki.</p><p>Hydraulik przyjdzie w czwartek po szesnastej, proszę go wpuścić.</p><p>Marek</p>')]


def report(pages=9):
    head = '<p style="font-size:9px">Raport z badania hałasu &nbsp;&nbsp; Pracownia Akustyczna Cisza</p>'
    first = f'<h1>Raport z badania hałasu</h1><p>Pracownia Akustyczna Cisza, czerwiec 2026</p>{filler(3, 3)}'
    return [Sheet(first if page == 1 else f'<h3>{page - 1}. Punkt pomiarowy {page - 1}</h3>{filler(7, page)}', head, f'Strona {page}') for page in range(1, pages + 1)]


def german():
    head = '<p><b>Stadtwerke Beispielstadt GmbH</b><br>Musterweg 4, 12345 Beispielstadt</p>'
    return [
        Sheet('<p style="text-align:right">Beispielstadt, 2. Juli 2026</p><h2>Ihre Jahresabrechnung</h2><p>Sehr geehrte Frau Beispiel,</p>' + '<p>Ihr Verbrauch ist im letzten Jahr leicht gesunken und wir danken Ihnen für Ihr Vertrauen.</p>' * 5, head, 'Seite 1 von 2'),
        Sheet('<p>Die nächste Abschlagszahlung ist am 15. August fällig.</p>' * 4 + '<p>Mit freundlichen Grüßen</p><p>Ihre Stadtwerke</p>', '', 'Seite 2 von 2'),
    ]


def rules(pages=10):
    return [Sheet(('<h1>Regulamin osiedla Słoneczne Wzgórze</h1><p>obowiązuje od 1 września 2026 r.</p>' if not page else '') + ''.join(f'<p style="text-align:center">§ {page * 2 + step}</p>{filler(4, page + step)}' for step in (1, 2))) for page in range(pages)]


def english():
    return [Sheet('<h1>Invoice INV-2026-0881</h1><p>Date: 5 October 2026</p><p>Bill to: Zmyślona Kawiarnia</p><p>Hosting plan, 12 months</p><p><b>Amount due: 295.20 EUR</b></p>', '<p><b>Pretend Hosting Ltd</b><br>1 Made Up Street, Nowhere</p>')]


def drawing():
    return [Sheet('<h1>Plan piwnicy</h1><p>skala 1:50</p><p>rysował: W. Kreska</p>')]


def statement(pages=8):
    head = '<p><b>Bank Wymyślony S.A.</b> &nbsp; Wyciąg z rachunku nr 7/2026</p>'
    rows = ''.join(f'<p>{day:02}.07.2026 &nbsp; Płatność kartą &nbsp; -{day * 3},40 zł</p>' for day in range(1, 19))
    return [Sheet(('<h2>Wyciąg za lipiec 2026</h2>' if page == 1 else '') + rows, head, f'Strona {page}/{pages}') for page in range(1, pages + 1)]


def documents():
    return [
        invoice('FV/101/2026', '12.01.2026', 'Drukarnia Zmyślona Sp. z o.o.', '111-111-11-11', '1 230,00'), invoice('FV/102/2026', '19.01.2026', 'Drukarnia Zmyślona Sp. z o.o.', '111-111-11-11', '615,00'),
        lease(), letter(), receipt(), invoice('88/03/2026', '2026-03-30', 'Hurtownia Pod Wieżą', '222-222-22-22', '4 500,10', 2), task_contract(), note(), report(), german(), rules(), english(), drawing(), statement(),
    ]


BLANKS = {(2, 1): 'white', (2, 3): 'behind', (3, 2): 'behind', (6, 1): 'dirt', (6, 2): 'behind', (7, 1): 'white', (8, 9): 'holes', (9, 1): 'behind', (9, 2): 'white', (10, 4): 'dirt', (10, 10): 'behind', (12, 1): 'holes', (13, 8): 'white'}
TURNS = {(1, 0): 180, (2, 2): 90, (4, 0): 180, (6, 1): 270, (8, 3): 180, (10, 6): 90, (13, 4): 270}


def pile(parts=None, blanks=None, turns=None):
    sheets, blanks, turns = [], BLANKS if blanks is None else blanks, TURNS if turns is None else turns
    for number, part in enumerate(documents() if parts is None else parts):
        for at, sheet in enumerate(part):
            sheet.document, sheet.turn = number, turns.get((number, at), 0)
            sheets.append(sheet)
            if (number, at + 1) in blanks:
                sheets.append(Sheet(blank=blanks[number, at + 1]))
    return sheets


def written(sheet):
    doc = pymupdf.open()
    width, height = sheet.size
    page = doc.new_page(width=width, height=height)
    side = 14 if width < 300 else 56
    style = '* {font-family: sans-serif; font-size: 11px; line-height: 1.35} h1 {font-size: 19px} h2 {font-size: 16px} h3 {font-size: 13px}'
    if sheet.head:
        page.insert_htmlbox(pymupdf.Rect(side, 30, width - side, 90), sheet.head, css=style)
    page.insert_htmlbox(pymupdf.Rect(side, 20 if width < 300 else 105, width - side, height - 60), sheet.body or '&nbsp;', css=style)
    if sheet.foot:
        page.insert_htmlbox(pymupdf.Rect(side, height - 45, width - side, height - 20), f'<p style="text-align:center;font-size:9px">{sheet.foot}</p>', css=style)
    return doc


def drawn(doc, dpi=DPI):
    found = doc[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return numpy.frombuffer(found.samples, numpy.uint8).reshape(found.height, found.stride)[:, :found.width].copy()


def dirtied(picture, kind, chance):
    height, width = picture.shape
    if kind == 'dirt':
        for _ in range(35):
            cv2.circle(picture, (chance.randrange(width), chance.randrange(height)), chance.choice((1, 1, 2)), chance.randrange(60, 170), -1)
        picture[:, width - 9:] = 120
    if kind == 'holes':
        for y in (0.4, 0.6):
            cv2.circle(picture, (int(width * 0.045), int(height * y)), int(width * 0.013), 50, -1)
    return picture


def scanned(sheet, behind, chance, dpi=DPI):
    if sheet.blank:
        paper = numpy.full((round(A4[1] * dpi / 72), round(A4[0] * dpi / 72)), 250, numpy.uint8)
        if sheet.blank == 'behind' and behind is not None:
            other = cv2.GaussianBlur(cv2.resize(cv2.flip(behind, 1), paper.shape[::-1]), (0, 0), 2).astype(numpy.float32)
            paper = numpy.clip(250 - (255 - other) * 0.16, 0, 255).astype(numpy.uint8)
        picture = dirtied(paper, sheet.blank, chance)
    else:
        picture = drawn(written(sheet), dpi)
        if sheet.body.startswith('<h1>Plan'):
            cv2.rectangle(picture, (300, 700), (1300, 1600), 40, 4)
            cv2.line(picture, (800, 700), (800, 1600), 40, 4)
    noise = numpy.random.default_rng(chance.randrange(10 ** 6)).normal(0, 4, picture.shape)
    picture = numpy.clip(cv2.GaussianBlur(picture, (0, 0), 0.6) * 0.95 + 8 + noise, 0, 255).astype(numpy.uint8)
    return numpy.rot90(picture, -sheet.turn // 90).copy() if sheet.turn else picture


def scan_pdf(sheets, dpi=DPI, seed=5):
    chance, behind = random.Random(seed), None
    with pymupdf.open() as doc:
        for sheet in sheets:
            picture = scanned(sheet, behind, chance, dpi)
            behind = None if sheet.blank else picture if not sheet.turn else numpy.rot90(picture, sheet.turn // 90)
            data = cv2.imencode('.jpg', picture, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
            height, width = picture.shape
            doc.new_page(width=width * 72 / dpi, height=height * 72 / dpi).insert_image(pymupdf.Rect(0, 0, width * 72 / dpi, height * 72 / dpi), stream=data)
        return doc.tobytes()


def text_pdf(sheets):
    with pymupdf.open() as doc:
        for sheet in sheets:
            with written(sheet) if not sheet.blank else pymupdf.open() as one:
                if sheet.blank:
                    one.new_page(width=A4[0], height=A4[1])
                elif sheet.turn:
                    one[0].set_rotation(sheet.turn)
                doc.insert_pdf(one)
        doc.subset_fonts()
        return doc.tobytes(garbage=3, deflate=True)


def truth(sheets):
    groups = {}
    for number, sheet in enumerate(sheets):
        if not sheet.blank:
            groups.setdefault(sheet.document, []).append(number)
    return list(groups.values())


def photo(sheet, dpi=100):
    return cv2.imencode('.jpg', scanned(sheet, None, random.Random(1), dpi))[1].tobytes()


def text_of(data):
    with pymupdf.open(stream=io.BytesIO(data)) as doc:
        return [page.get_text() for page in doc]


def other_documents():
    phone = '<p><b>Telefonia Szept S.A.</b><br>Skrytka pocztowa 12, 00-950 Warszawa</p>'
    clinic = '<p>Przychodnia Pod Lipą &nbsp; tel. 32 555 01 02</p>'
    long = '<p>{}</p>'
    return [
        [Sheet('<p>Warszawa, 4 maja 2026 r.</p><p>Dotyczy: zmiana cennika</p><p>Szanowny Kliencie,</p>' + filler(5, 1) + '<p>Pozdrawiamy</p><p>Zespół Telefonii Szept</p>', phone)],
        [Sheet('<p>Warszawa, 11 maja 2026 r.</p><p>Dotyczy: przypomnienie o płatności</p><p>Szanowny Kliencie,</p>' + filler(4, 4) + '<p>Pozdrawiamy</p><p>Zespół Telefonii Szept</p>', phone)],
        [Sheet('<h1>Maria Przykładna</h1><p>maria@example.com, 600 000 000</p><h3>Doświadczenie</h3>' + filler(8, 2)), Sheet('<h3>Wykształcenie</h3>' + filler(3, 5) + '<h3>Języki</h3><p>polski, angielski, niemiecki</p>')],
        [Sheet('<h2>Wynik badania krwi</h2><p>Pacjent: Adam Fikcyjny</p><p>Data pobrania: 6.06.2026</p>' + '<p>Hemoglobina 14,1 g/dl</p>' * 12, clinic), Sheet('<p>Glukoza 88 mg/dl</p>' * 6 + '<p>Wynik zatwierdził: dr Test</p>', clinic)],
        [Sheet('<h2>Wynik badania moczu</h2><p>Pacjent: Adam Fikcyjny</p><p>Data pobrania: 6.06.2026</p>' + '<p>pH 6,0</p>' * 5, clinic)],
        [Sheet('<p style="font-size:9px;text-align:center"><b>PIEKARNIA RANO</b><br>2026-06-08 07:12<br>PARAGON FISKALNY<br>Bułka 4 x 1,10<br><b>SUMA PLN 4,40</b></p>', size=RECEIPT)],
        [Sheet('<p style="font-size:9px;text-align:center"><b>STACJA PALIW ISKRA</b><br>2026-06-09 18:30<br>PARAGON FISKALNY<br>Pb95 30 l x 6,40<br><b>SUMA PLN 192,00</b></p>', size=RECEIPT)],
        [
            Sheet('<h1>Contrato de alquiler</h1><p>En Sevilla, a 3 de julio de 2026.</p>' + long.format('El arrendador cede la vivienda al arrendatario por un año y recibe una renta mensual.') * 7),
            Sheet(long.format('La fianza se devuelve al terminar el contrato si la vivienda está en buen estado.') * 8), Sheet(long.format('Las partes aceptan todas las condiciones de este documento.') * 3 + '<p>Firma del arrendador &nbsp; Firma del arrendatario</p>'),
        ],
        [Sheet('<h1>Instrukcja obsługi ekspresu</h1>' + filler(5, 6), '', '1'), Sheet('<h2>Czyszczenie</h2>' + filler(6, 3), '', '2'), Sheet('<h2>Usuwanie usterek</h2>' + filler(6, 0), '', '3'), Sheet('<h2>Gwarancja</h2>' + filler(3, 2), '', '4')],
        [Sheet('<h2>Protokół zebrania wspólnoty</h2><p>z dnia 14 września 2026 r.</p>' + filler(8, 5)), Sheet(filler(9, 7)), Sheet('<h3>Lista obecności</h3>' + '<p>Jan Testowy ............ &nbsp; Ewa Zmyślona ............</p>' * 8)],
        [Sheet('<p>Kochana Babciu,</p><p>dziękuję za konfitury. U nas wszystko dobrze, Tosia poszła do przedszkola.</p>' + filler(3, 1) + '<p>Całuję, Ola</p>')],
        [Sheet('<h2>Quote Q-2026/55</h2><p>12 October 2026</p><p>Garden Fiction Ltd</p>' + '<p>Trees and shrubs, delivery included</p>' * 6, '', 'Page 1 of 3'), Sheet('<p>Paths and lawn</p>' * 14, '', 'Page 2 of 3'), Sheet('<p>Total: 4,200.00 GBP</p><p>Yours sincerely</p><p>Garden Fiction Ltd</p>', '', 'Page 3 of 3')],
    ]


OTHER_BLANKS = {(2, 1): 'behind', (7, 2): 'white', (9, 3): 'behind', (10, 1): 'dirt'}
OTHER_TURNS = {(3, 1): 180, (8, 2): 90, (11, 1): 180}


def other_pile():
    return pile(other_documents(), OTHER_BLANKS, OTHER_TURNS)
