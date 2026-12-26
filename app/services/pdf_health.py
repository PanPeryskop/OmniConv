import re
import zlib

import pymupdf

JPEG_END = b'\xff\xd9'
MAX_OBJECTS = 1_000_000
ZERO_RUN = bytes(256)
REFERENCE = re.compile(r'(\d+) 0 R')


def is_pdf(path):
    with open(path, 'rb') as handle:
        if b'%PDF-' in handle.read(1024):
            return True
    try:
        with pymupdf.open(path) as doc:
            return doc.is_pdf
    except Exception:
        return True


def inflates(data):
    try:
        reader = zlib.decompressobj(-zlib.MAX_WBITS)
        reader.decompress(data[2:])
        return reader.eof
    except zlib.error:
        return False


def whole(doc, xref, checked):
    if xref not in checked:
        checked[xref] = 0 < xref < doc.xref_length() and doc.xref_is_stream(xref)
        kind = doc.xref_get_key(xref, 'Filter')[1].strip('[] ') if checked[xref] else ''
        if kind == '/FlateDecode':
            checked[xref] = inflates(doc.xref_stream_raw(xref))
        elif kind == '/DCTDecode':
            checked[xref] = JPEG_END in doc.xref_stream_raw(xref)
    return checked[xref]


def page_whole(doc, index, checked):
    try:
        xref = doc.page_xref(index)
        if not 0 < xref < doc.xref_length() or doc.xref_get_key(xref, 'Type')[1] != '/Page':
            return False
        page = doc[index]
        return all(whole(doc, stream, checked) for stream in [*page.get_contents(), *(image[0] for image in page.get_images())])
    except Exception:
        return False


def lost_pages(doc):
    if not doc.is_repaired:
        return 0
    checked = {}
    return sum(not page_whole(doc, index, checked) for index in range(doc.page_count))


def fill_gaps(doc):
    pages = [doc.page_xref(index) for index in range(doc.page_count)]
    kept = [xref for xref in pages if 0 < xref < doc.xref_length() and doc.xref_get_key(xref, 'Type')[1] == '/Page']
    highest = max(int(number) for xref in range(1, doc.xref_length()) for number in ['0', *REFERENCE.findall(doc.xref_object(xref, compressed=True))])
    if highest > MAX_OBJECTS or max(pages) > MAX_OBJECTS or min(pages) < 1:
        return
    while doc.xref_length() <= max(highest, *pages):
        doc.get_new_xref()
    root = doc.xref_get_key(doc.pdf_catalog(), 'Pages')[1]
    size = pymupdf.paper_rect('a4') if not kept else doc[pages.index(kept[0])].mediabox
    for xref in set(pages) - set(kept):
        doc.update_object(xref, f'<</Type/Page/MediaBox[{size.x0} {size.y0} {size.x1} {size.y1}]/Resources<<>>/Parent {root}>>')


def font_streams(doc, page):
    found = []
    for font in page.get_fonts():
        inner = REFERENCE.findall(doc.xref_get_key(font[0], 'DescendantFonts')[1]) or [font[0]]
        keys = [(font[0], 'ToUnicode'), *((int(inner[0]), f'FontDescriptor/FontFile{kind}') for kind in ('', '2', '3'))]
        found += [int(reference[0]) for xref, key in keys for reference in [REFERENCE.findall(doc.xref_get_key(xref, key)[1])] if reference]
    return found


def readable(doc, xref):
    if not 0 < xref < doc.xref_length() or not doc.xref_is_stream(xref):
        return False
    try:
        return bool((doc.xref_stream(xref) or b'').strip())
    except Exception:
        return False


def exact(doc, xref, checked):
    if xref not in checked:
        checked[xref] = True
        kind = doc.xref_get_key(xref, 'Filter')[1].strip('[] ')
        if kind == '/FlateDecode':
            try:
                zlib.decompressobj().decompress(doc.xref_stream_raw(xref))
            except zlib.error:
                checked[xref] = False
        elif kind == '/DCTDecode':
            data = doc.xref_stream_raw(xref)
            checked[xref] = ZERO_RUN not in data[max(data.find(b'\xff\xda'), 0):data.rfind(JPEG_END)]
    return checked[xref]


def page_exact(doc, index, checked, compared):
    page = doc[index]
    fonts = font_streams(doc, page)
    if not all(whole(doc, stream, checked) for stream in fonts):
        return False
    return all(exact(doc, stream, compared) for stream in [*page.get_contents(), *(image[0] for image in page.get_images()), *fonts])


def page_damage(doc):
    checked, compared, damage = {}, {}, {}
    for index in range(doc.page_count):
        if page_whole(doc, index, checked):
            try:
                if not page_exact(doc, index, checked, compared):
                    damage[index] = 'partial'
            except Exception:
                damage[index] = 'partial'
            continue
        try:
            page = doc[index]
            contents = page.get_contents()
            seen = any(readable(doc, stream) for stream in contents) or not contents and any(whole(doc, image[0], checked) for image in page.get_images())
            damage[index] = 'partial' if seen and doc.xref_get_key(doc.page_xref(index), 'Type')[1] == '/Page' else 'lost'
        except Exception:
            damage[index] = 'lost'
    return damage
