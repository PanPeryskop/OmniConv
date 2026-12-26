import cv2
import numpy
import pymupdf

PESEL, NIP, IBAN = '44051401458', '5261040828', 'PL61109010140000071219812874'
SPOUSE_PESEL = '02070803628'
ME = {
    'id': 'me', 'relation': 'self', 'details': {
        'first_name': 'Żaneta', 'surname': 'Łącka-Próbna', 'pesel': PESEL, 'nip': NIP, 'iban': IBAN, 'street': 'Zmyślona', 'house': '7a', 'flat': '12',
        'postcode': '00-950', 'town': 'Wymyślin', 'phone': '600 100 200', 'email': 'zaneta@example.com', 'country': 'Polska',
    },
}
SPOUSE = {'id': 'spouse', 'relation': 'spouse', 'details': {'first_name': 'Błażej', 'surname': 'Udawany', 'pesel': SPOUSE_PESEL}}
SECRETS = ['Żaneta', 'Łącka', PESEL, NIP, '10901014', 'Zmyślona', 'Wymyślin', '600 100 200', 'zaneta@example', 'Błażej', 'Udawany', SPOUSE_PESEL]
GRAY = (0.86, 0.86, 0.86)
FONT = pymupdf.Font('helv')
CHECK, COMB = pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_TX_FIELD_IS_COMB

ROWS = (
    ('head', 'C.1. Dane podatnika'), ('row', ('10. Nazwisko', 0), ('11. Pierwsze imię', 0)), ('row', ('12. Data urodzenia (dzień - miesiąc - rok)', 8), ('13. Numer PESEL', 11)),
    ('row', ('14. Ulica', 0), ('15. Numer domu', 0), ('16. Numer lokalu', 0)), ('row', ('17. Miejscowość', 0), ('18. Kod pocztowy', 0)),
    ('head', 'C.2. Dane małżonka'), ('row', ('19. Nazwisko', 0), ('20. Pierwsze imię', 0)), ('row', ('21. Numer PESEL', 11), ('22. Data urodzenia (rrrr-mm-dd)', 0)),
    ('head', 'D. Zwrot nadpłaty'), ('row', ('23. Numer rachunku bankowego', 0),), ('row', ('24. Kwota zwrotu', 0), ('25. Uwagi', 0)),
    ('head', 'E. Oświadczenia i podpis'), ('box', 'Wyrażam zgodę na przetwarzanie danych osobowych'), ('row', ('26. Podpis podatnika', 0), ('27. Data', 0)),
)


def put(page, x, y, text, size=8):
    writer = pymupdf.TextWriter(page.rect)
    writer.append((x, y), text, font=FONT, fontsize=size)
    writer.write_text(page)


def add_field(page, name, rect, kind=pymupdf.PDF_WIDGET_TYPE_TEXT, cells=0, value=None, options=None):
    widget = pymupdf.Widget()
    widget.field_name, widget.rect, widget.field_type, widget.field_value = name, pymupdf.Rect(rect), kind, value
    if cells:
        widget.field_flags, widget.text_maxlen = COMB, cells
    if options:
        widget.choice_values = options
    page.add_widget(widget)


def draw_row(page, y, cells, number, fields):
    width = 500 / len(cells)
    for index, (label, count) in enumerate(cells):
        x = 50 + index * width
        page.draw_rect((x, y, x + width, y + 30))
        put(page, x + 3, y + 8, label, 7)
        area = pymupdf.Rect(x + 4, y + 13, x + 4 + (count * 15 or width - 8), y + 28)
        if count and not fields:
            for step in range(count + 1):
                page.draw_line((area.x0 + step * 15, y + 23), (area.x0 + step * 15, y + 28))
            page.draw_line((area.x0, y + 28), (area.x1, y + 28))
        if fields:
            add_field(page, f'pole{number + index}', area, cells=count)
    return number + len(cells)


def tax_form(path, fields=True, rows=ROWS, rotation=0):
    with pymupdf.open() as doc:
        page = doc.new_page()
        put(page, 50, 50, 'Zeznanie próbne', 16)
        y, number = 70, 1
        for kind, *content in rows:
            if kind == 'head':
                page.draw_rect((50, y, 550, y + 22), color=(0, 0, 0), fill=GRAY)
                put(page, 55, y + 15, content[0], 12)
                y += 22
            elif kind == 'box':
                page.draw_rect((55, y + 6, 67, y + 18))
                put(page, 74, y + 15, content[0], 8)
                if fields:
                    add_field(page, f'pole{number}', (55, y + 6, 67, y + 18), CHECK, value=False)
                number, y = number + 1, y + 24
            else:
                number, y = draw_row(page, y, content, number, fields), y + 30
        if rotation:
            page.set_rotation(rotation)
        doc.save(path)
    return str(path)


def photo(source, path, turn=0.8, dpi=200):
    with pymupdf.open(source) as doc:
        page = doc[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    gray = numpy.frombuffer(page.samples, numpy.uint8).reshape(page.height, page.stride)[:, :page.width]
    middle = (page.width / 2, page.height / 2)
    turned = cv2.warpAffine(gray, cv2.getRotationMatrix2D(middle, turn, 1), (page.width, page.height), borderValue=255)
    noise = numpy.random.default_rng(1).normal(0, 6, turned.shape)
    data = cv2.imencode('.jpg', numpy.clip(turned * 0.95 + noise, 0, 255).astype(numpy.uint8), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
    if str(path).endswith('.pdf'):
        with pymupdf.open() as doc:
            sheet = doc.new_page()
            sheet.insert_image(sheet.rect, stream=data)
            doc.save(path)
    else:
        with open(path, 'wb') as handle:
            handle.write(data)
    return str(path)


def text_in(path, page=0):
    with pymupdf.open(path) as doc:
        doc.bake()
        return doc[page].get_text()


def ink_in(path, rect, page=0):
    with pymupdf.open(path) as doc:
        picture = doc[page].get_pixmap(clip=pymupdf.Rect(rect) + (1, 1, -1, -1), dpi=100, colorspace=pymupdf.csGRAY)
        return sum(value < 128 for value in picture.samples)


def sideways(source, path):
    with pymupdf.open(source) as doc:
        page = doc[0]
        page.set_rotation(270)
        page.remove_rotation()
        page = doc.reload_page(page)
        for widget in page.widgets():
            doc.xref_set_key(widget.xref, 'MK/R', '90')
        page.set_rotation(90)
        doc.save(path)
    return str(path)


WORD = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
CONTROLS = {
    'text': f'<w:sdt {WORD}><w:sdtPr><w:alias w:val="Miejscowość"/><w:showingPlcHdr/><w:text/></w:sdtPr><w:sdtContent><w:r><w:t>Kliknij tutaj</w:t></w:r></w:sdtContent></w:sdt>',
    'choice': f'<w:sdt {WORD}><w:sdtPr><w:showingPlcHdr/><w:dropDownList><w:listItem w:displayText="osobiście" w:value="1"/><w:listItem w:displayText="pocztą" w:value="2"/></w:dropDownList></w:sdtPr>'
              '<w:sdtContent><w:r><w:t>Wybierz</w:t></w:r></w:sdtContent></w:sdt>',
    'check': f'<w:sdt {WORD}><w:sdtPr><w14:checkbox><w14:checked w14:val="0"/></w14:checkbox></w:sdtPr><w:sdtContent><w:r><w:t>☐</w:t></w:r></w:sdtContent></w:sdt>',
}
LEGACY = (
    '<w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="woj"/><w:enabled/><w:textInput><w:maxLength w:val="10"/></w:textInput></w:ffData></w:fldChar>',
    '<w:instrText xml:space="preserve"> FORMTEXT </w:instrText>', '<w:fldChar w:fldCharType="separate"/>', '<w:t>     </w:t>', '<w:fldChar w:fldCharType="end"/>',
)


def word_form(path):
    from docx import Document
    from docx.oxml import parse_xml
    doc = Document()

    def line(*parts):
        paragraph = doc.add_paragraph()
        for text, bold in parts:
            paragraph.add_run(text).bold = bold
        return paragraph

    def control(label, *nodes):
        paragraph = line((label, False))
        for node in nodes:
            paragraph._p.append(parse_xml(node))
        return paragraph
    doc.add_heading('Wniosek o wydanie zaświadczenia', 1)
    line(('Dane wnioskodawcy', True))
    line(('Imię i ', False), ('nazwisko: ', True), ('.....', False), ('.................', False), ('...', True))
    line(('PESEL: ', False), ('_' * 22, False), ('  Telefon: ', False), ('……………………', False))
    line(('Zgodnie z umową... wynajmuję lokal itd. ... od dawna.', False))
    table = doc.add_table(rows=3, cols=2)
    for row, label in enumerate(('Adres e-mail', 'Numer rachunku bankowego', 'Uwagi')):
        table.cell(row, 0).text = label
    line(('Dane psa:', False))
    line(('Imię: ......................', False))
    goods = doc.add_table(rows=3, cols=3)
    for column, label in enumerate(('Lp.', 'Nazwa towaru', 'Kwota')):
        goods.cell(0, column).text = label
    goods.cell(1, 0).text, goods.cell(2, 0).text = '1', '2'
    line(('Sposób odbioru:', True))
    line(('☐ odbiór osobisty   ☐ wysyłka pocztą', False))
    line(('Dane wnioskodawcy cd.', True))
    control('Miejscowość: ', CONTROLS['text'])
    control('Dostawa: ', CONTROLS['choice'])
    control('', CONTROLS['check']).add_run(' Wyrażam zgodę na przetwarzanie danych')
    control('Województwo: ', *(f'<w:r {WORD}>{node}</w:r>' for node in LEGACY))
    line(('.....................          .....................', False))
    line(('(data)          (podpis wnioskodawcy)', False))
    doc.save(path)
    return str(path)
