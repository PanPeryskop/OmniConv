import copy
from dataclasses import dataclass, field
from functools import lru_cache

import pymupdf

FONT = 'C:/Windows/Fonts/arial.ttf'
FACE = pymupdf.Font(fontfile=FONT)

SUBJECTS = (
    'dostawa urządzeń pomiarowych', 'serwis instalacji grzewczej', 'przegląd kotłowni gazowej', 'montaż paneli dachowych', 'nadzór nad budową hali', 'wynajem wózków widłowych', 'utrzymanie sieci biurowej',
    'szkolenie pracowników magazynu', 'odbiór odpadów metalowych', 'transport materiałów sypkich', 'ochrona placu budowy', 'projekt linii pakującej', 'remont dachu magazynu', 'badanie gruntu pod fundament',
)
PLACES = ('Gliwicach', 'Rybniku', 'Zabrzu', 'Opolu', 'Tychach', 'Bytomiu', 'Żorach', 'Mikołowie', 'Raciborzu', 'Chorzowie', 'Bielsku', 'Cieszynie', 'Lublińcu')
PEOPLE = ('Anna Wrona', 'Piotr Zięba', 'Ewa Malinowska', 'Tomasz Górka', 'Julia Czajka', 'Marek Sobota', 'Irena Lis', 'Paweł Kania')
MONTHS = ('stycznia', 'lutego', 'marca', 'kwietnia', 'maja', 'czerwca', 'lipca', 'sierpnia', 'września', 'października', 'listopada', 'grudnia')
SENTENCES = (
    'Wykonawca przekaże dokumentację, której dotyczy {subject}, w terminie {days} dni od podpisania protokołu w {place}.',
    'Za wykonanie prac obejmujących temat: {subject}, Zamawiający zapłaci kwotę {money} zł brutto na podstawie faktury.',
    'Osobą do kontaktu w sprawie: {subject}, jest {person}, a spotkania odbywają się w {place} co {days} dni.',
    'Zamawiający może odmówić odbioru, jeżeli {subject} nie spełnia wymagań z załącznika numer {number}.',
    'Kara umowna za opóźnienie, gdy chodzi o {subject}, wynosi {percent}% wartości etapu za każdy dzień zwłoki.',
    'Odbiór częściowy, który obejmuje {subject}, odbędzie się dnia {day} {month} 2026 r. w siedzibie w {place}.',
    'Strony ustalają, że {subject} będzie rozliczana według stawki {money} zł za godzinę pracy zespołu w {place}.',
    'Wykonawca odpowiada za szkody powstałe, gdy {subject} odbywa się bez nadzoru osoby {person}.',
    'Zmiana zakresu, jakim jest {subject}, wymaga zgody obu stron wyrażonej na piśmie do dnia {day}.{digit}.2027 r.',
    'Gwarancja na {subject} trwa {months} miesięcy i obejmuje również części zamienne z magazynu w {place}.',
)
TITLES = ('Przedmiot umowy', 'Wynagrodzenie', 'Terminy', 'Odbiór prac', 'Kary umowne', 'Gwarancja', 'Osoby do kontaktu', 'Zmiany umowy', 'Odpowiedzialność', 'Poufność', 'Rozliczenia', 'Dokumentacja')
TABLE = (('Lp.', 'Usługa', 'Ilość', 'Cena netto'), ('1', 'Przegląd pompy', '12', '1 250,50 zł'), ('2', 'Wymiana filtra', '48', '89,90 zł'), ('3', 'Dojazd serwisu', '6', '310,00 zł'), ('4', 'Raport końcowy', '1', '2 400,00 zł'))
FIXED = (
    'Kara umowna wynosi 5% wartości zamówienia za każdy rozpoczęty tydzień opóźnienia.',
    'Łączna wysokość kar nie przekroczy 20% wynagrodzenia netto określonego w umowie.',
    'Wynagrodzenie ryczałtowe wynosi 48 500,00 zł i zostanie wypłacone w dwóch częściach.',
    'Zaliczka w kwocie 7 300 zł jest płatna przelewem po podpisaniu umowy.',
    'Koszt dojazdu ponad limit wynosi 3,20 zł za każdy kilometr trasy.',
    'Abonament za opiekę telefoniczną to 640 zł miesięcznie, płatny z góry.',
    'Rabat dla stałych odbiorców wynosi 8% ceny katalogowej towaru.',
    'Umowa zostaje zawarta na czas określony do 31 grudnia 2027 r. dla wszystkich lokalizacji.',
    'Pierwszy odbiór zaplanowano na 14.03.2026 w obecności przedstawicieli obu firm.',
    'Harmonogram prac wchodzi w życie 1 lutego 2026 r. po akceptacji inspektora.',
    'Faktura jest płatna w terminie 14 dni od jej doręczenia na adres siedziby.',
    'Okres wypowiedzenia wynosi 3 miesiące ze skutkiem na koniec kwartału.',
    'Reklamacje należy zgłaszać w ciągu 7 dni roboczych od wykrycia wady.',
    'Płatność nastąpi na rachunek 61 1090 1014 0000 0712 1981 2874 prowadzony w banku.',
    'Szczegółowy opis zakresu znajduje się w § 12 oraz w załączniku technicznym.',
    'Wykonawca odpowiada za opóźnienia wywołane przez swoich podwykonawców.',
    'Zamawiający nie pokrywa kosztów noclegu pracowników skierowanych do prac.',
    'Rozpoczęcie prac bez pisemnej zgody inspektora jest niedopuszczalne.',
    'Wykonawca może powierzyć część prac innej firmie z branży.',
    'Spory rozstrzyga wyłącznie sąd właściwy dla siedziby pozwanego.',
    'Za sprawy techniczne po stronie dostawcy odpowiada Karol Nowicki z działu realizacji.',
    'Koszty badań laboratoryjnych ponosi Zamawiający na podstawie odrębnego rachunku.',
    'Dokumenty przekazuje się pocztą elektroniczną na adres sekretariatu.',
    'Spotkania robocze odbywają się w siedzibie projektanta przy głównej ulicy.',
    'Protokół podpisuje kierownik zmiany obecny podczas odbioru końcowego.',
    'Wykonawca ubezpieczy sprzęt od kradzieży i zalania na cały okres realizacji.',
    'Informacje o cenach zakupu materiałów pozostają poufne także po zakończeniu współpracy.',
)
ADDED = 'Zamawiający potrąci z wynagrodzenia koszty magazynowania powstałe z winy przewoźnika.'
CHANGES = (
    ('percent', 'important', '5% wartości zamówienia', '15% wartości zamówienia'), ('limit', 'important', 'przekroczy 20%', 'przekroczy 40%'), ('fee', 'important', '48 500,00 zł', '46 500,00 zł'),
    ('advance', 'important', '7 300 zł', '9 300 zł'), ('travel', 'important', '3,20 zł', '4,20 zł'), ('monthly', 'important', 'to 640 zł', 'to 690 zł'), ('discount', 'important', 'wynosi 8% ceny', 'wynosi 3% ceny'),
    ('until', 'important', '31 grudnia 2027', '31 grudnia 2029'), ('first', 'important', '14.03.2026', '14.05.2026'), ('start', 'important', '1 lutego 2026', '1 marca 2026'), ('payment', 'important', 'terminie 14 dni', 'terminie 60 dni'),
    ('notice', 'important', 'wynosi 3 miesiące', 'wynosi 6 miesięcy'), ('complaint', 'important', '7 dni roboczych', '7 dni kalendarzowych'), ('account', 'important', '0712 1981 2874', '0712 1981 2574'), ('clause', 'important', '§ 12 oraz', '§ 15 oraz'),
    ('not_added', 'important', 'Wykonawca odpowiada za opóźnienia', 'Wykonawca nie odpowiada za opóźnienia'), ('not_removed', 'important', 'Zamawiający nie pokrywa', 'Zamawiający pokrywa'),
    ('without', 'important', 'bez pisemnej zgody', 'po pisemnej zgodzie'), ('must', 'important', 'Wykonawca może powierzyć', 'Wykonawca musi powierzyć'), ('only', 'important', 'rozstrzyga wyłącznie sąd', 'rozstrzyga sąd'),
    ('person', 'important', 'Karol Nowicki', 'Adam Wilk'), ('side', 'important', 'laboratoryjnych ponosi Zamawiający', 'laboratoryjnych ponosi Wykonawca'),
    ('mail', 'words', 'pocztą elektroniczną na adres', 'listem poleconym na adres'), ('place', 'words', 'siedzibie projektanta', 'biurze projektanta'), ('signs', 'words', 'kierownik zmiany', 'brygadzista zmiany'),
)
PLANTED = [name for name, *_about in CHANGES] + ['cell_price', 'cell_count', 'added', 'removed', 'moved']
IMPORTANT = {name for name, group, *_about in CHANGES if group == 'important'} | {'cell_price', 'cell_count', 'added', 'removed'}


@dataclass
class Contract:
    header: str = 'Umowa ramowa nr 12/2026'
    blocks: list = field(default_factory=list)


def sentence(number):
    return SENTENCES[number % len(SENTENCES)].format(
        subject=SUBJECTS[(number * 5 + number // 14) % len(SUBJECTS)], place=PLACES[(number * 3 + number // 13) % len(PLACES)], person=PEOPLE[(number * 7 + number // 8) % len(PEOPLE)],
        days=3 + number * 7 % 88, money=f'{1 + number * 13 % 97} {100 + number * 37 % 900},{number * 11 % 100:02}', number=1 + number % 40, percent=2 + number * 3 % 29,
        day=1 + number * 5 % 28, month=MONTHS[number * 5 % 12], digit=f'{1 + number * 7 % 12:02}', months=6 + number * 5 % 60)


def contract(clauses=20):
    made = Contract(blocks=[('title', 'Umowa o współpracy'), ('text', 'zawarta w Katowicach pomiędzy firmą Alfa Technika sp. z o.o., zwaną dalej Zamawiającym, a firmą Beta Serwis S.A., zwaną dalej Wykonawcą.')])
    fixed = iter(FIXED)
    for number in range(clauses):
        made.blocks.append(('heading', f'§ {number + 1}. {TITLES[number % len(TITLES)]}'))
        lines = [sentence(number * 4 + step) for step in range(3)] + [text for text in (next(fixed, None), next(fixed, None) if number + 1 < clauses and clauses < len(FIXED) else None) if text]
        made.blocks += [('text', f'{step}. {text}') for step, text in enumerate(lines, 1)]
        if number == 2:
            made.blocks.append(('table', [list(row) for row in TABLE]))
    return made


def replaced(made, before, after):
    for number, (kind, text) in enumerate(made.blocks):
        if kind == 'text' and before in text:
            made.blocks[number] = (kind, text.replace(before, after, 1))
            return
    raise ValueError(before)


def place_of(made, text):
    return next(number for number, (kind, content) in enumerate(made.blocks) if kind == 'text' and text in content)


def changed(made, names=PLANTED):
    result = copy.deepcopy(made)
    for name, _group, before, after in CHANGES:
        if name in names:
            replaced(result, before, after)
    table = next(content for kind, content in result.blocks if kind == 'table')
    if 'cell_price' in names:
        table[2][3] = '98,90 zł'
    if 'cell_count' in names:
        table[3][2] = '9'
    if 'removed' in names:
        del result.blocks[place_of(result, FIXED[25])]
    if 'moved' in names:
        moving = result.blocks.pop(place_of(result, FIXED[26]))
        result.blocks.insert(place_of(result, SENTENCES[0][:20]) + 1, moving)
    if 'added' in names:
        result.blocks.insert(place_of(result, 'Okres wypowiedzenia'), ('text', f'0. {ADDED}'))
    return result


def docx(made, path, size=11, margin=72, font='Calibri', footer=True, split=False):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    document = Document()
    style, section = document.styles['Normal'], document.sections[0]
    style.font.size, style.font.name = Pt(size), font
    section.page_width, section.page_height = Pt(595), Pt(842)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Pt(margin)
    if footer:
        section.header.paragraphs[0].text = made.header
        paragraph = section.footer.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run('Strona ')
        number = OxmlElement('w:fldSimple')
        number.set(qn('w:instr'), 'PAGE')
        paragraph._p.append(number)
    for kind, content in made.blocks:
        if kind == 'table':
            table = document.add_table(rows=len(content), cols=len(content[0]), style='Table Grid')
            for row, values in zip(table.rows, content, strict=True):
                for cell, value in zip(row.cells, values, strict=True):
                    cell.text = value
            document.add_paragraph()
        elif kind == 'text':
            half = content.find(', ', len(content) // 3)
            for part in (content[:half + 1], content[half + 2:]) if split and half > 0 else (content,):
                document.add_paragraph(part)
        else:
            document.add_heading(content, 0 if kind == 'title' else 1)
    document.save(path)
    return path


def scan(source, path, variant='clean', pages=None):
    from tests.ocr_samples import pictures
    with pymupdf.open(source) as document, pymupdf.open() as made:
        for page in document:
            if pages is not None and page.number not in pages:
                continue
            picture = f'{path}.{page.number}.jpg'
            pictures.write(page, variant, picture, page.number)
            sheet = made.new_page(width=page.rect.width, height=page.rect.height)
            sheet.insert_image(sheet.rect, filename=picture)
        made.save(path)
    return path


@lru_cache(maxsize=None)
def length(word):
    return FACE.text_length(word, 1)


class Sheets:
    def __init__(self, header, size, margin):
        self.document, self.header, self.size, self.margin = pymupdf.open(), header, size, margin
        self.font, self.page = FACE, None
        self.turn()

    def turn(self):
        self.finish()
        self.page = self.document.new_page(width=595, height=842)
        self.writer = pymupdf.TextWriter(self.page.rect)
        self.y = self.margin + self.size
        if self.header:
            self.put(self.margin, 40, self.header, 9)
            self.put(280, 815, f'Strona {len(self.document)}', 9)

    def finish(self):
        if self.page:
            self.writer.write_text(self.page)

    def save(self, path):
        self.finish()
        with self.document:
            self.document.save(path, garbage=3)
        return path

    def put(self, x, y, text, size=None):
        self.writer.append((x, y), text, font=self.font, fontsize=size or self.size)

    def room(self, height):
        if self.y + height > 842 - self.margin:
            self.turn()

    def wrapped(self, text, size):
        rows, room = [], 0
        for word in text.split(' '):
            width = (length(word) + length(' ')) * size
            if width > room:
                rows.append([])
                room = 595 - 2 * self.margin
            rows[-1].append(word)
            room -= width
        return [' '.join(row) for row in rows]

    def text(self, text, size=None):
        size = size or self.size
        for row in self.wrapped(text, size):
            self.room(size * 1.3)
            self.put(self.margin, self.y, row, size)
            self.y += size * 1.3
        self.y += size * 0.6

    def table(self, rows):
        height, width = self.size * 2, (595 - 2 * self.margin) / len(rows[0])
        self.room(height * len(rows))
        for row in rows:
            for column, value in enumerate(row):
                box = pymupdf.Rect(self.margin + column * width, self.y - self.size, self.margin + (column + 1) * width, self.y - self.size + height)
                self.page.draw_rect(box, color=(0, 0, 0), width=0.7)
                self.put(box.x0 + 4, self.y + 3, value)
            self.y += height
        self.y += self.size


def pdf(made, path, size=11, margin=72, header=True):
    sheets = Sheets(made.header if header else '', size, margin)
    for kind, content in made.blocks:
        if kind == 'table':
            sheets.table(content)
        else:
            sheets.text(content, {'title': 18, 'heading': 14}.get(kind))
    return sheets.save(path)
