import io
import struct

import numpy
import pymupdf
from PIL import Image, ImageDraw

from app.services.sending.tiff import EXIF, GPS

SECRET = 'Kowalski'
LINE = 'Pracownik: Jan Kowalski, stanowisko: kierowca.'
FONT = pymupdf.Font('helv')


def photo(size=(400, 300), seed=1):
    noise = numpy.random.default_rng(seed).integers(0, 255, (size[1] // 20, size[0] // 20, 3), numpy.uint8)
    return Image.fromarray(noise).resize(size, Image.Resampling.BICUBIC)


def tiff_block(orientation=6, thumbnail=None, author='Jan Kowalski', order='<'):
    pieces, folders = bytearray(b'II*\0\x08\0\0\0' if order == '<' else b'MM\0*\0\0\0\x08'), []

    def entry(number, kind, values):
        if kind == 2:
            data, count = values.encode('utf-8') + b'\0', len(values.encode('utf-8')) + 1
        elif kind == 5:
            data, count = b''.join(struct.pack(f'{order}II', *pair) for pair in values), len(values)
        elif kind == 7:
            data, count = values, len(values)
        else:
            data, count = struct.pack(f'{order}{"H" if kind == 3 else "I"}', values), 1
        return [number, kind, count, data]

    main = [
        entry(270, 2, 'Wakacje u babci'), entry(271, 2, 'Aparatex'), entry(272, 2, 'Model X100'), entry(274, 3, orientation), entry(305, 2, 'Programik 1.2'),
        entry(306, 2, '2026:12:01 10:20:30'), entry(315, 2, author), entry(EXIF, 4, 0), entry(GPS, 4, 0),
    ]
    detail = [entry(0x9003, 2, '2026:12:01 10:20:30'), entry(0x927C, 7, b'SECRETMAKERNOTE1'), entry(0xA431, 2, 'SN-998877')]
    gps = [entry(1, 2, 'N'), entry(2, 5, [(52, 1), (13, 1), (47, 1)]), entry(3, 2, 'E'), entry(4, 5, [(21, 1), (0, 1), (42, 1)])]
    groups = [main, detail, gps] + ([[entry(0x0103, 3, 6), entry(0x0201, 4, 0), entry(0x0202, 4, len(thumbnail))]] if thumbnail else [])
    place = 8
    for group in groups:
        folders.append(place)
        place += 2 + len(group) * 12 + 4 + sum(len(item[3]) + len(item[3]) % 2 for item in group if len(item[3]) > 4)
    main[7][3], main[8][3] = struct.pack(f'{order}I', folders[1]), struct.pack(f'{order}I', folders[2])
    if thumbnail:
        groups[3][1][3] = struct.pack(f'{order}I', place)
    for number, group in enumerate(groups):
        data_at, extra = folders[number] + 2 + len(group) * 12 + 4, b''
        body = struct.pack(f'{order}H', len(group))
        for tag, kind, count, data in group:
            body += struct.pack(f'{order}HHI', tag, kind, count)
            if len(data) > 4:
                body += struct.pack(f'{order}I', data_at + len(extra))
                extra += data + bytes(len(data) % 2)
            else:
                body += data.ljust(4, b'\0')
        pieces += body + struct.pack(f'{order}I', folders[3] if thumbnail and number == 0 else 0) + extra
    return bytes(pieces + (thumbnail or b''))


def jpeg_bytes(picture, **saving):
    target = io.BytesIO()
    picture.save(target, 'JPEG', quality=88, **saving)
    return target.getvalue()


def jpeg(other_thumbnail=False, behind=b'', xmp=b'', size=(400, 300), **details):
    picture = photo(size)
    small = (photo((160, 120), 9) if other_thumbnail else picture.resize((160, 120)))
    plain = jpeg_bytes(picture)
    exif = b'Exif\0\0' + tiff_block(thumbnail=jpeg_bytes(small), **details)
    parts = b'\xff\xe1' + struct.pack('>H', len(exif) + 2) + exif
    if xmp:
        body = b'http://ns.adobe.com/xap/1.0/\0' + xmp
        parts += b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body
    return plain[:2] + parts + plain[2:] + behind


def put(page, x, y, text, size=11, **more):
    page.insert_text((x, y), text, fontsize=size, **more)


def area(page, text):
    return page.search_for(text)[0]


def saved(doc, **more):
    data = doc.tobytes(garbage=3, deflate=True, **more)
    doc.close()
    return data


def pdf_like_word():
    doc = pymupdf.open()
    for number in range(3):
        page = doc.new_page()
        page.draw_rect((70, 60, 520, 84), fill=(0.15, 0.25, 0.5), color=None)
        put(page, 76, 77, 'Nagłowek na ciemnym tle', 13, color=(1, 1, 1))
        for row in range(30):
            put(page, 72, 110 + row * 15, f'Wiersz {row} strony {number + 1}: {LINE}')
        for row in range(5):
            page.draw_rect((72, 580 + row * 20, 520, 600 + row * 20), fill=(0.93, 0.93, 0.93) if row % 2 else (0.2, 0.2, 0.2), color=(0, 0, 0))
            put(page, 76, 594 + row * 20, f'Komorka {row}', color=(0, 0, 0) if row % 2 else (0.95, 0.95, 0.95))
        page.insert_image((400, 700, 520, 790), stream=jpeg_bytes(photo((240, 180), number)))
        page.insert_link({'kind': pymupdf.LINK_URI, 'from': pymupdf.Rect(72, 700, 200, 715), 'uri': 'https://example.com'})
    doc.set_metadata({'author': 'Jan Kowalski', 'creator': 'Microsoft® Word 2024', 'producer': 'Microsoft® Word 2024', 'creationDate': 'D:20261201102030', 'modDate': 'D:20261201102030'})
    return saved(doc)


def pdf_covered():
    doc = pymupdf.open()
    page = doc.new_page()
    put(page, 72, 88, 'Wiersz nad spodem gjpq gjpq gjpq gjpq gjpq gjpq gjpq')
    put(page, 72, 100, LINE)
    put(page, 72, 112, 'Wiersz pod spodem ABCDEFGH IJKLMNOP RSTUWXYZ')
    page.draw_rect(area(page, SECRET), fill=(0, 0, 0), color=None)
    put(page, 72, 200, 'Konto: 12 3456 7890, bank: Zielony')
    page.insert_image(area(page, '3456') + (-2, -2, 2, 2), stream=jpeg_bytes(photo((60, 30))))
    put(page, 72, 300, 'Adres: Zmyslona 7, Wymyslin')
    note = page.add_rect_annot(area(page, 'Zmyslona'))
    note.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
    note.set_info(title='Anna Recenzentka', content='zakryte przez Anne')
    note.update()
    page.add_highlight_annot(area(page, 'Wymyslin'))
    put(page, 72, 400, 'Kwota: tajna9000 zl')
    page.draw_line(*(pymupdf.Point(x, 396) for x in (area(page, 'tajna9000').x0, area(page, 'tajna9000').x1)), width=16, color=(0, 0, 0))
    return saved(doc)


def pdf_invisible():
    doc = pymupdf.open()
    page = doc.new_page()
    put(page, 72, 100, 'Widoczny tekst umowy')
    put(page, 72, 120, 'bialeslowo na bialym', color=(1, 1, 1))
    put(page, 72, 140, 'trybtrzeci niewidoczny', render_mode=3)
    put(page, 700, 160, 'pozastrona notatka')
    page.draw_rect((72, 200, 300, 230), fill=(0.2, 0.2, 0.2), color=None)
    put(page, 80, 220, 'szarenaszarym', color=(0.2, 0.2, 0.2))
    put(page, 72, 260, 'Koniec umowy')
    page.set_rotation(90)
    return saved(doc)


def scan_picture():
    picture = Image.new('RGB', (1240, 1754), (250, 249, 245))
    draw = ImageDraw.Draw(picture)
    for row in range(40):
        draw.text((120, 120 + row * 36), f'{row}. {LINE}', fill=(20, 20, 20), font_size=26)
    return picture


def pdf_scan(boxed=False, below=False, box=(0.05, 0.05)):
    doc = pymupdf.open()
    page = doc.new_page()

    def words():
        for row in range(40):
            put(page, 120 * 0.48, (143 + row * 36) * 0.48, f'{row}. {LINE}', 12, render_mode=0 if below else 3)
    if below:
        words()
    page.insert_image(page.rect, stream=jpeg_bytes(scan_picture()))
    if not below:
        words()
    if boxed:
        page.draw_rect((150, 200, 300, 214), fill=(0, 0, 0), color=None)
    return saved(doc)


def pdf_layers():
    doc = pymupdf.open()
    page = doc.new_page()
    off, on = doc.add_ocg('Wersja wewnetrzna', on=False), doc.add_ocg('Rysunek', on=True)
    put(page, 72, 100, 'Cena dla klienta: 900')
    put(page, 72, 120, 'marzawewnetrzna 45 procent', oc=off)
    put(page, 72, 140, 'Opis na widocznej warstwie', oc=on)
    page.draw_rect((72, 200, 200, 250), fill=(1, 0, 0), oc=off)
    page.insert_image((300, 200, 400, 280), stream=jpeg_bytes(photo((80, 60), 3)), oc=off)
    page.insert_image((300, 300, 400, 380), stream=jpeg_bytes(photo((80, 60), 4)))
    put(page, 72, 300, 'Koniec')
    return saved(doc)


def pdf_busy():
    doc = pymupdf.open()
    page = doc.new_page()
    put(page, 72, 100, 'Umowa z komentarzem')
    note = page.add_text_annot((300, 90), 'uwagarecenzenta do poprawy')
    note.set_info(title='Anna Recenzentka')
    note.update()
    page.add_highlight_annot(area(page, 'komentarzem'))
    page.add_file_annot((400, 90), b'zawartosczalacznika', 'dopisek.txt')
    doc.embfile_add('kosztorys.txt', b'tajnykosztorys', 'kosztorys.txt')
    page.insert_link({'kind': pymupdf.LINK_LAUNCH, 'from': pymupdf.Rect(72, 200, 200, 215), 'file': 'C:/Windows/notepad.exe'})
    root = doc.pdf_catalog()
    script = doc.get_new_xref()
    doc.update_object(script, '<</S/JavaScript/JS(app.alert\\("czesc"\\);)>>')
    doc.xref_set_key(root, 'OpenAction', f'{script} 0 R')
    page.insert_image((300, 300, 500, 450), stream=jpeg())
    for index, (name, value) in enumerate((('imie', 'Zenobia'), ('miasto', 'Wymyslin'))):
        widget = pymupdf.Widget()
        widget.field_name, widget.field_type, widget.field_value = name, pymupdf.PDF_WIDGET_TYPE_TEXT, value
        widget.rect = pymupdf.Rect(72, 500 + index * 30, 250, 520 + index * 30)
        page.add_widget(widget)
    doc.set_metadata({'author': 'Jan Kowalski', 'title': 'Umowa'})
    doc.set_xml_metadata('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="r"><rdf:Description xmlns:dc="d"><dc:creator><rdf:Seq><rdf:li>Autorka Zxmp</rdf:li></rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>')
    return saved(doc)


def pdf_versions(path):
    with pymupdf.open() as doc:
        page = doc.new_page()
        put(page, 72, 100, 'Cena: 1000 zl')
        put(page, 72, 130, 'poprzedniawersja rabat 40 procent')
        doc.save(path)
    with pymupdf.open(path) as doc:
        page = doc[0]
        page.add_redact_annot(area(page, 'poprzedniawersja rabat 40 procent'), cross_out=False)
        page.apply_redactions()
        doc.saveIncr()
