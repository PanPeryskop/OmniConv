import pymupdf

from . import texts
from .pages import Sample, Sheet, Truth

SERIF = pymupdf.Font('tiro')
ITALIC = pymupdf.Font('tiit')
WHISKY = [
    ('Bunnahabhain', '', 'złoty; pewny, średni, jasny; słodkie, owocowe, czyste; świeży, morski'),
    ('Glenglassaugh', '0,643', 'złoty; twardy, lekki, gładki; słodkie, trawiaste; świeży, trawiasty'),
    ('Tullibardine', '0,647', 'złoty; pewny, średni, gładki; słodkie, owocowe, pełne, trawiaste, czyste; słodki; duży, aromatyczny, słodki'),
    ('Ardberg', '0,667', 'sherry; pewny, średni, pełny, jasny; słodkie; suchy, torfowy, morski'),
    ('Bruichladdich', '0,668', 'jasny; twardy, lekki, gładki; suche, słodkie, dymne, czyste'),
    ('Glenmorangie', '0,669', 'jasnozłoty; średni, tłusty, jasny; słodkie, trawiaste, korzenne; słodki, pikantny, trawiasty, morski, świeży'),
]
GOODS = ['Chleb żytni', 'Masło extra', 'Mleko 3,2%', 'Ser gouda', 'Jabłka', 'Pomidory', 'Ryż biały', 'Kawa ziarnista', 'Herbata', 'Miód lipowy', 'Woda gazowana', 'Sok pomarańczowy']


def tall(height, width=595):
    sheet = Sheet()
    sheet.page.set_mediabox(pymupdf.Rect(0, 0, width, height))
    return sheet


def long_page(language):
    sheet, words, contract = tall(3300), texts.REPORT[language], texts.CONTRACT[language]
    left, right, y = 60, 535, 50
    for part in range(3):
        y = sheet.heading((left, y, right), f'{part + 1}. {words["one"]}', 1, 17) + 8
        for text in (words['intro'], words['text'], contract['opening'], contract['scope'], contract['rent']):
            y = sheet.paragraph((left, y, right), text, 10.5) + 10
        y = sheet.items((left, y, right), contract['things'], 10.5) + 14
        rows = [[(column, f'{name} {part + 1}', 1, 1) for column, name in enumerate(('A', 'B', 'C', 'D'))]]
        rows += [[(0, f'{GOODS[row % len(GOODS)]}', 1, 1), *((column, f'{part + 1}{row:02},{column}5', 1, 1) for column in range(1, 4))] for row in range(1, 25)]
        y = sheet.table((left, y), (175, 100, 100, 100), rows, True, 10) + 20
    sheet.page.set_cropbox(pymupdf.Rect(0, 0, 595, y + 40))
    return sheet


def receipt(language):
    sheet = tall(1500, 226)
    y = sheet.line('paragraph', (12, 20, 214), 'SKLEP POD LIPĄ', 13, 0, 'font-weight:bold;text-align:center') + 4
    y = sheet.lines((12, y, 214), ['ul. Polna 14, 30-001 Kraków', 'NIP 526-000-12-46'], 9, 'text-align:center') + 12
    for number in range(66):
        name, price = f'{GOODS[number % len(GOODS)]} {number + 1}', f'{number * 7 % 40 + 3},{number * 13 % 90 + 10}'
        sheet.paragraph((12, y, 150), name, 9)
        sheet.paragraph((150, y, 214), price, 9, 'text-align:right')
        y += 17
    y = sheet.line('paragraph', (12, y + 8, 214), 'SUMA PLN 1 482,37', 13, 0, 'font-weight:bold') + 20
    sheet.page.set_cropbox(pymupdf.Rect(0, 0, 226, y))
    return sheet


def small_print(language):
    sheet, words, contract = Sheet(serif=True), texts.REPORT[language], texts.CONTRACT[language]
    y = sheet.heading((50, 40, 545), words['one'], 1, 12) + 6
    for _ in range(4):
        for text in (words['intro'], contract['opening'], words['text'], contract['scope'], contract['rent'], words['end']):
            y = sheet.paragraph((50, y, 545), text, 6) + 4
    return sheet


def open_table(language):
    sheet = Sheet()
    y = sheet.heading((50, 50, 545), 'Podobne gatunki', 1, 16) + 8
    y = sheet.paragraph((50, y, 545), texts.REPORT['pl']['intro'], 10.5) + 14
    sheet.page.draw_rect(pymupdf.Rect(50, y, 545, y + 20), fill=(0.15, 0.15, 0.15), color=None)
    columns, cells = ((56, 140), (145, 200), (215, 540)), []
    for number, ((x0, x1), text) in enumerate(zip(columns, ('Whisky', 'Odległość', 'Deskryptory'))):
        sheet.place((x0, y + 4, x1), f'<p style="font-size:9pt;color:white;font-weight:bold">{text}</p>')
        cells.append((0, number, 1, 1, text))
    y += 25
    for row, values in enumerate(WHISKY, 1):
        bottom = y
        for number, ((x0, x1), text) in enumerate(zip(columns, values)):
            cells.append((row, number, 1, 1, text))
            if text:
                bottom = max(bottom, sheet.place((x0, y, x1), f'<p style="font-size:9pt">{text}</p>'))
        y = bottom + 4
    sheet.page.draw_line((50, y + 2), (545, y + 2), width=0.8)
    sheet.blocks.append(Truth('table', cells=cells))
    sheet.paragraph((50, y + 24, 545), texts.REPORT['pl']['end'], 10.5)
    return sheet


def narrow_numbers(language):
    sheet = Sheet()
    y = 50
    for part, height in enumerate((13.5, 17)):
        y = sheet.heading((50, y, 545), f'Podziały {part + 1}', 2, 13) + 8
        rows = [('ID', 'Atrybut', 'Lewe', 'Wynik'), *((str(row), GOODS[row % len(GOODS)].split()[0], 'Tak' if row % 3 else 'Nie', f'0,{row * 37 % 900 + 100}') for row in range(1, 13))]
        cells, edges = [], (50, 160, 270, 380, 490)
        for number, row in enumerate(rows):
            top = y + number * height
            for column, text in enumerate(row):
                box = pymupdf.Rect(edges[column], top, edges[column + 1], top + height)
                sheet.page.draw_rect(box, color=(0.88, 0.88, 0.88) if not part else (0, 0, 0), fill=(1, 1, 0) if number in (4, 5, 9) and not part else None, width=1.6 if not part else 0.9)
                align = 'center' if not number else 'right' if column in (0, 3) else 'left'
                sheet.place((box.x0 + 1.5, top + (height - 13) / 2, box.x1 - 1.5), f'<p style="font-size:10pt;text-align:{align};{"font-weight:bold" if not number else ""}">{text}</p>')
                cells.append((number, column, 1, 1, text))
        sheet.blocks.append(Truth('table', cells=cells))
        y += len(rows) * height + 30
    sheet.paragraph((50, y, 545), texts.REPORT['pl']['end'], 10.5)
    return sheet


def diagram(language):
    sheet = Sheet()
    page, y = sheet.page, 60
    page.draw_oval(pymupdf.Rect(240, y, 355, y + 32), width=0.8)
    for x0, x1, top, bottom in ((290, 225, 92, 150), (298, 298, 92, 210), (306, 380, 92, 150)):
        page.draw_line((x0, top), (x1, bottom), width=0.8)
    for x0, x1, value in ((180, 270, 'wysokie'), (335, 425, 'niskie')):
        page.draw_rect(pymupdf.Rect(x0, 150, x1, 180), width=0.8)
        sheet.place((x0, 152, x1), f'<p style="font-size:8pt;text-align:center;font-weight:bold">Ryzyko kredytowe=<br>{value}</p>')
    for x, top, text in ((255, 70, 'Oszczędności'), (215, 112, 'małe'), (352, 108, 'duże'), (301, 132, 'średnie'), (215, 214, 'Ryzyko=wysokie'), (305, 214, 'Ryzyko=niskie'), (215, 232, '2 obserwacje'), (305, 232, '3 obserwacje')):
        sheet.place((x, top, x + 100), f'<p style="font-size:8pt;font-weight:bold">{text}</p>')
    sheet.blocks.append(Truth('picture'))
    y = sheet.line('caption', (60, 268, 535), 'Rysunek 4: Drzewo decyzyjne etap 1', 10, 0, 'text-align:center') + 16
    for text in (texts.REPORT['pl']['intro'], texts.REPORT['pl']['text'], texts.REPORT['pl']['end']):
        y = sheet.paragraph((60, y, 535), text, 10.5) + 10
    return sheet


def formula(sheet, y, parts, size=12):
    x, drawn = 0, []
    for part in parts:
        if isinstance(part, tuple):
            widths = [SERIF.text_length(value, size) for value in part]
            wide = max(widths) + 4
            drawn += [(x + (wide - widths[0]) / 2, -size * 0.7, part[0], SERIF), (x + (wide - widths[1]) / 2, size * 0.75, part[1], SERIF), (x, x + wide)]
            x += wide + 3
        else:
            font = ITALIC if part[0].isalpha() else SERIF
            drawn.append((x, 0, part, font))
            x += font.text_length(part, size) + 3
    left, writer = (595 - x) / 2, pymupdf.TextWriter(sheet.page.rect)
    for piece in drawn:
        if len(piece) == 2:
            sheet.page.draw_line((left + piece[0], y - size * 0.3), (left + piece[1], y - size * 0.3), width=0.7)
        else:
            writer.append((left + piece[0], y + piece[1]), piece[2], font=piece[3], fontsize=size)
    writer.write_text(sheet.page)
    sheet.blocks.append(Truth('formula', ' '.join('/'.join(value if value.isalnum() else f'({value})' for value in part) if isinstance(part, tuple) else part for part in parts)))


FORMULAS = (
    ('P(wysokie)', '=', ('4', '8'), '=', '0,5'),
    ('P(x)', '=', ('1', '4'), '·', ('2', '4'), '=', '0,125'),
    ('G(S)', '=', ('3', '7'), '·', ('12', '25'), '+', ('4', '7'), '·', '0,5', '=', '0,491'),
    ('m', '=', ('a + b', '2'), '=', ('1700 + 2000', '2'), '=', '1850'),
)


def formulas(language):
    sheet = Sheet(serif=True)
    y = sheet.heading((60, 50, 535), 'Prawdopodobieństwo', 1, 16) + 10
    for number, parts in enumerate(FORMULAS):
        y = sheet.paragraph((60, y, 535), texts.CONTRACT['pl'][('opening', 'scope', 'rent', 'end')[number]], 11) + 26
        formula(sheet, y, parts)
        y += 24
    return sheet


MAKERS = {'long': (long_page, 200), 'receipt': (receipt, 200), 'small': (small_print, 300), 'open': (open_table, 170), 'narrow': (narrow_numbers, 170), 'diagram': (diagram, 170), 'formulas': (formulas, 170)}
LANGUAGES = {'long': texts.LANGUAGES, 'small': texts.LANGUAGES}


def names():
    return [f'{kind}-{language}' for kind in MAKERS for language in LANGUAGES.get(kind, ('pl',))]


def dots(name):
    return MAKERS[name.split('-')[0]][1]


def sample(name):
    kind, language = name.split('-')
    sheet = MAKERS[kind][0](language)
    return Sample(name, language, sheet.document, sheet.blocks)
