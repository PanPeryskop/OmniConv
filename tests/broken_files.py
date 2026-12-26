import functools
import gzip
import io
import random
import re
import subprocess
import tarfile
import zipfile

import av
import numpy
import openpyxl
import pymupdf
from docx import Document
from docx.shared import Cm
from PIL import Image
from pptx import Presentation

from app.services.ffmpeg import ffmpeg_path

WORDS = 'zażółć gęślą jaźń umowa najmu lokal czynsz strona termin zapłaty między pokój książka źródło wynik łączna kwota świadczenie które będą również'.split()
PAGES, LINES = 10, 30
PARAGRAPHS, CELLS, ROWS, SLIDES, CHAPTERS, FILES = 300, 60, 1000, 20, 12, 12
CP1250_TEXT = 'Zażółć gęślą jaźń. Umowa najmu lokalu, płatność do 15 września.\r\nŚwiadczenie zostało wypłacone, łączna kwota: 1200 zł.\r\n'


def sentence(count, seed):
    pick = random.Random(seed)
    return ' '.join(pick.choice(WORDS) for _ in range(count))


def picture(seed, size=(300, 200), kind='JPEG', **options):
    noise = numpy.random.default_rng(seed).integers(60, 200, (size[1] // 4, size[0] // 4, 3), dtype=numpy.uint8)
    stream = io.BytesIO()
    Image.fromarray(noise).resize(size, Image.Resampling.BICUBIC).save(stream, kind, **options)
    return stream.getvalue()


@functools.cache
def pdf(packed=False, fonts=1):
    with pymupdf.open() as doc:
        for number in range(1, PAGES + 1):
            page = doc.new_page()
            for index in range(fonts):
                page.insert_font(f'F{index}', fontbuffer=font_data(index), encoding=0)
                lines = [f'STRONA{number:02d} L{row:02d} {sentence(7, number * 100 + row)}' for row in range(1, LINES + 1) if row % fonts == index]
                page.insert_text((40, 50 + index * 220), lines, fontname=f'F{index}', fontsize=9)
            page.insert_image(pymupdf.Rect(40, 520, 300, 700), stream=picture(number, (900, 700)))
        doc.subset_fonts()
        doc.set_metadata({'title': 'Umowa'})
        return doc.tobytes(garbage=3, deflate=True, use_objstms=int(packed))


@functools.cache
def font_data(index):
    from app.services.font_match import font_dirs
    names = ('arial.ttf', 'times.ttf', 'verdana.ttf')
    for folder in font_dirs():
        if (folder / names[index]).is_file():
            return (folder / names[index]).read_bytes()
    return pymupdf.Font('cjk').buffer


@functools.cache
def docx():
    document = Document()
    for number in range(1, PARAGRAPHS + 1):
        document.add_paragraph(f'AKAPIT{number:03d} {sentence(20, number)}')
        if number % 60 == 0:
            document.add_picture(io.BytesIO(picture(number, (900, 700))), width=Cm(10))
    table = document.add_table(20, 3)
    for row in range(20):
        for column in range(3):
            table.cell(row, column).text = f'KOM{row:02d}{column}'
    return stored(document)


@functools.cache
def xlsx():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Umowy'
    for number in range(1, ROWS + 1):
        sheet.append([number, f'WIERSZ{number:04d}', sentence(3, number), number * 7])
    other = book.create_sheet('Koszty')
    other.append(['RAZEM', 77])
    return with_shared_texts(stored(book))


@functools.cache
def pptx():
    show = Presentation()
    for number in range(1, SLIDES + 1):
        slide = show.slides.add_slide(show.slide_layouts[1])
        slide.shapes.title.text = f'SLAJD{number:02d}'
        slide.placeholders[1].text = sentence(20, number)
        slide.shapes.add_picture(io.BytesIO(picture(number, (500, 400))), 0, 0)
    return stored(show)


@functools.cache
def epub():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as book:
        book.writestr('mimetype', 'application/epub+zip', zipfile.ZIP_STORED)
        book.writestr('META-INF/container.xml', '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        names = [f'r{number:02d}.xhtml' for number in range(1, CHAPTERS + 1)]
        for number, name in enumerate(names, 1):
            text = ''.join(f'<p>{sentence(40, number * 50 + row)}</p>' for row in range(30))
            book.writestr(name, f'<?xml version="1.0" encoding="UTF-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body><h1>CHAPTER{number:02d}</h1>{text}</body></html>')
        items = ''.join(f'<item id="{name[:3]}" href="{name}" media-type="application/xhtml+xml"/>' for name in names)
        order = ''.join(f'<itemref idref="{name[:3]}"/>' for name in names)
        book.writestr('content.opf', f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Umowa</dc:title><dc:language>pl</dc:language><dc:identifier id="i">1</dc:identifier></metadata><manifest>{items}</manifest><spine>{order}</spine></package>')
    return stream.getvalue()


@functools.cache
def archive():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as made:
        for number in range(1, FILES + 1):
            made.writestr(f'dane/plik{number:02d}.txt', f'PLIK{number:02d} ' + sentence(3000, number))
    return stream.getvalue()


@functools.cache
def tarball():
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as made:
        for number in range(1, FILES + 1):
            data = f'PLIK{number:02d} {sentence(3000, number)}'.encode()
            entry = tarfile.TarInfo(f'dane/plik{number:02d}.txt')
            entry.size = len(data)
            made.addfile(entry, io.BytesIO(data))
    return gzip.compress(stream.getvalue())


def stored(document):
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def with_shared_texts(data):
    texts, space = [], 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'

    def shared(match):
        texts.append(match[1])
        return b't="s"><v>%d</v>' % (len(texts) - 1)

    for sheet in ('xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml'):
        data = member(data, sheet, lambda body: re.sub(rb't="inlineStr"><is><t[^>]*>(.*?)</t></is>', shared, body))
    data = member(data, 'xl/_rels/workbook.xml.rels', lambda body: body.replace(b'</Relationships>', b'<Relationship Id="rIdTexts" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>'))
    data = member(data, '[Content_Types].xml', lambda body: body.replace(b'</Types>', b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>'))
    stream = io.BytesIO(data)
    with zipfile.ZipFile(stream, 'a', zipfile.ZIP_DEFLATED) as book:
        book.writestr('xl/sharedStrings.xml', f'<sst xmlns="{space}">'.encode() + b''.join(b'<si><t>%s</t></si>' % text for text in texts) + b'</sst>')
    return stream.getvalue()


def cut(data, share):
    return data[:int(len(data) * share)]


def hole(data, share=0.5, size=4096):
    place = int(len(data) * share)
    return data[:place] + bytes(size) + data[place + size:]


def noise(data, count=40, seed=5):
    pick, changed = random.Random(seed), bytearray(data)
    for _ in range(count):
        changed[pick.randrange(2000, len(data) - 2000)] = pick.randrange(256)
    return bytes(changed)


def without_list(data):
    return data[:data.find(b'PK\x01\x02')]


def lying_sizes(data):
    changed = bytearray(data)
    for mark, place in ((b'PK\x03\x04', 18), (b'PK\x01\x02', 20)):
        for match in re.finditer(re.escape(mark), data):
            changed[match.start() + place:match.start() + place + 4] = (12345).to_bytes(4, 'little')
    return bytes(changed)


def member(data, name, change):
    stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            body = change(source.read(item)) if item.filename == name else source.read(item)
            if body is not None:
                target.writestr(item.filename, body)
    return stream.getvalue()


def flipped(data, name, share=0.5, mask=0xFF):
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        item = source.getinfo(name)
    changed = bytearray(data)
    changed[item.header_offset + 30 + len(name) + int(item.compress_size * share)] ^= mask
    return bytes(changed)


def without_tag(data):
    place = data.find(b'</w:t>', data.find(b'AKAPIT150'))
    return data[:place] + data[place + 6:]


def broken_table(data):
    place = data.rfind(b'xref\n') if data.rfind(b'\nxref') > 0 else data.rfind(b'startxref')
    return data[:place] + random.Random(3).randbytes(len(data) - place)


def early_end(data):
    changed, place = bytearray(data), len(data) // 2
    changed[place:place + 2] = b'\xff\xd9'
    return bytes(changed)


def damaged():
    main, sheet = 'word/document.xml', 'xl/worksheets/sheet1.xml'
    photo, woven, exact = picture(1, (1200, 900), quality=90), picture(1, (1200, 900), quality=90, progressive=True), picture(1, (1200, 900), 'PNG')
    cases = {}
    for name, data in (('pdf', pdf()), ('pdf packed', pdf(True)), ('pdf fonts', pdf(True, 3))):
        for share in (0.3, 0.5, 0.8, 0.99):
            cases[f'{name} cut {share}'] = ('pdf', cut(data, share))
    for name, data in (('pdf', pdf()), ('pdf packed', pdf(True))):
        cases[f'{name} broken table'] = ('pdf', broken_table(data))
        cases[f'{name} hole'] = ('pdf', hole(data))
        cases[f'{name} noise'] = ('pdf', noise(data))
        cases[f'{name} page before'] = ('pdf', b'HTTP/1.1 200 OK\r\n\r\n' * 100 + data)
        cases[f'{name} twice'] = ('pdf', cut(data, 0.6) + data)
    for kind, data in (('docx', docx()), ('xlsx', xlsx()), ('pptx', pptx()), ('epub', epub()), ('zip', archive())):
        for share in (0.3, 0.5, 0.8, 0.98):
            cases[f'{kind} cut {share}'] = (kind, cut(data, share))
        cases[f'{kind} no list'] = (kind, without_list(data))
        cases[f'{kind} wrong sizes'] = (kind, lying_sizes(data))
        cases[f'{kind} hole'] = (kind, hole(data, 0.6))
        cases[f'{kind} twice'] = (kind, cut(data, 0.4) + data)
    cases.update({
        'docx no types': ('docx', member(docx(), '[Content_Types].xml', lambda _data: None)), 'docx no styles': ('docx', member(docx(), 'word/styles.xml', lambda _data: None)),
        'docx lost tag': ('docx', member(docx(), main, without_tag)), 'docx half text': ('docx', member(docx(), main, lambda data: data[:len(data) // 2])),
        'docx forbidden letter': ('docx', member(docx(), main, lambda data: data.replace(b'AKAPIT150', b'AKAPIT150\x0b & <'))),
        'docx no links': ('docx', member(docx(), 'word/_rels/document.xml.rels', lambda _data: None)), 'docx wrong byte': ('docx', flipped(docx(), main)),
        'xlsx wrong byte': ('xlsx', flipped(xlsx(), sheet)), 'xlsx no texts': ('xlsx', member(xlsx(), 'xl/sharedStrings.xml', lambda _data: None)),
        'jpg cut': ('jpg', cut(photo, 0.5)), 'jpg woven cut': ('jpg', cut(woven, 0.5)), 'jpg early end': ('jpg', early_end(photo)), 'jpg text before': ('jpg', b'HTTP/1.1 200 OK\r\n\r\n' + photo),
        'png cut': ('png', cut(exact, 0.5)), 'png hole': ('png', hole(exact, 0.7, 400)), 'gif cut': ('gif', cut(picture(1, (600, 400), 'GIF'), 0.5)), 'bmp cut': ('bmp', cut(picture(1, (600, 400), 'BMP'), 0.5)),
        'gz cut': ('gz', cut(gzip.compress(sentence(9000, 2).encode()), 0.5)), 'tgz cut': ('tgz', cut(tarball(), 0.5)),
        'txt iso': ('txt', CP1250_TEXT.encode('iso8859_2')), 'txt dos': ('txt', CP1250_TEXT.encode('cp852')), 'txt wide': ('txt', CP1250_TEXT.encode('utf-16-le')),
        'txt mixed up': ('txt', CP1250_TEXT.encode('utf-8').decode('cp1252', 'replace').encode('utf-8')), 'txt hole': ('txt', hole(CP1250_TEXT.encode('utf-8') * 40, 0.5, 100)),
    })
    return cases


def healthy():
    return {
        'pdf': pdf(), 'packed.pdf': pdf(True), 'fonts.pdf': pdf(False, 3), 'docx': docx(), 'xlsx': xlsx(), 'pptx': pptx(), 'epub': epub(), 'zip': archive(), 'tgz': tarball(), 'gz': gzip.compress(b'tekst'),
        'jpg': picture(1), 'woven.jpg': picture(2, progressive=True), 'png': picture(3, kind='PNG'), 'gif': picture(4, kind='GIF'), 'bmp': picture(5, kind='BMP'), 'webp': picture(6, kind='WEBP'),
        'tiff': picture(7, kind='TIFF'), 'txt': CP1250_TEXT.encode('utf-8'), 'md': b'# Title\n\nText\n',
    }


def found_pdf(data):
    with pymupdf.open('pdf', data) as doc:
        lines, pictures = set(), 0
        for page in doc:
            lines |= set(re.findall(r'STRONA\d\d\sL\d\d', page.get_text()))
            pictures += len(page.get_images())
        return len(lines), pictures


def found_docx(data):
    document = Document(io.BytesIO(data))
    texts = '\n'.join(item.text for item in document.paragraphs)
    cells = {cell.text for table in document.tables for row in table.rows for cell in row.cells if cell.text.startswith('KOM')}
    return len(set(re.findall(r'AKAPIT\d{3}', texts))), len(cells), len(document.inline_shapes)


def found_xlsx(data):
    book = openpyxl.load_workbook(io.BytesIO(data))
    numbers, texts = 0, 0
    for sheet in book:
        for row in sheet.iter_rows(values_only=True):
            numbers += isinstance(row[0], int)
            texts += len(row) > 1 and str(row[1]).startswith('WIERSZ')
    return numbers, texts


def found_pptx(data):
    show = Presentation(io.BytesIO(data))
    titles, pictures = 0, 0
    for slide in show.slides:
        titles += any(shape.has_text_frame and shape.text_frame.text.startswith('SLAJD') for shape in slide.shapes)
        pictures += sum(shape.shape_type == 13 for shape in slide.shapes)
    return titles, pictures


def found_epub(data, folder):
    from app.services.office_text import book_html
    path = folder / 'found.epub'
    path.write_bytes(data)
    return (len(set(re.findall(r'CHAPTER\d\d', book_html(str(path), images=False)[1]))),)


def found_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as made:
        return (sum(1 for name in made.namelist() if not name.startswith('_incomplete') and made.read(name)),)


def recording(path, *, picture=True, sound=True, size='320x240', seconds=6, order=0, codec='libx264'):
    inputs, codecs = [], []
    if picture:
        inputs += ['-f', 'lavfi', '-i', f'testsrc2=s={size}:r=30:d={seconds}']
        codecs += ['-c:v', codec, '-preset', 'ultrafast', '-g', '30', '-pix_fmt', 'yuv420p', *(['-bf', str(order)] if codec == 'libx264' else ['-x265-params', 'log-level=none'])]
    if sound:
        inputs += ['-f', 'lavfi', '-i', f"aevalsrc='0.3*sin(2*PI*(300+200*sin(t))*t)':s=48000:d={seconds}"]
        codecs += ['-c:a', 'aac', '-ac', '2']
    subprocess.run([ffmpeg_path(), '-v', 'error', '-y', *inputs, *codecs, str(path)], check=True, stdin=subprocess.DEVNULL)
    return path


def interrupted(path, share=0.8):
    with av.open(str(path)) as film:
        streams = [*film.streams.video, *film.streams.audio]
        packets = [(float((packet.dts or 0) * packet.time_base), packet.stream.type, bytes(packet)) for packet in film.demux(streams) if packet.size]
    body = b''.join(data for second in range(-1, 60) for kind in ('video', 'audio') for at, own, data in packets if own == kind and second <= at < second + 1)
    return b'\0\0\0\x18ftypmp42\0\0\0\0mp42isom\0\0\0\x08wide\0\0\0\0mdat' + body[:int(len(body) * share)]
