import base64
import math
import re

from ...utils.exceptions import ConversionError
from ...utils.xml_lock import one_at_a_time
from . import browser

MAX_FILE = 60 * 1024 * 1024
UNITS = {'': 1, 'px': 1, 'pt': 96 / 72, 'pc': 16, 'mm': 96 / 25.4, 'cm': 96 / 2.54, 'in': 96, 'q': 96 / 101.6, 'em': 16, 'rem': 16, 'ex': 8}
LENGTH = re.compile(r'\s*\+?(\d*\.?\d+(?:e[+-]?\d+)?)\s*([a-z]*)\s*', re.I)
ROOT = re.compile(r'<(?:\w+:)?svg\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.S)
ATTRIBUTE = re.compile(r'\s(width|height|viewBox)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
COMMENT = re.compile(r'<!--.*?-->', re.S)
PROLOG = re.compile(r'<\?xml\b.*?\?>', re.S)
DOCTYPE = re.compile(r'<!DOCTYPE\b[^\[>]*(?:\[.*?\]\s*)?>', re.S)
ENTITY = re.compile(r'<!ENTITY\s+([\w.-]+)\s+(?:"([^"&%]{0,300})"|\'([^\'&%]{0,300})\')\s*>')
REFERENCE = re.compile(r'&([\w.-]+);')
OUTSIDE_IMAGE = re.compile(r'<(?:\w+:)?(?:image|feImage)\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.S)
ADDRESS = re.compile(r'\s(?:xlink:)?href\s*=\s*(?:"\s*(?!data:|#)[^"]*"|\'\s*(?!data:|#)[^\']*\')', re.I)
DEFAULT_SIZE = (300, 150)
SHORTEST, LONGEST = 480, 14000
SIDES = {'small': 1024, 'medium': 2048, 'large': 4096}


def read_drawing(path):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ConversionError('The drawing is too large', code='err_document_too_large')
    if data.startswith(b'\x1f\x8b'):
        import zlib
        reader = zlib.decompressobj(31)
        data = reader.decompress(data, MAX_FILE)
        if reader.unconsumed_tail:
            raise ConversionError('The drawing is too large', code='err_document_too_large')
    return data


def as_text(data):
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16', 'replace')
    named = re.match(rb'[^>]*?encoding\s*=\s*["\']([\w.-]+)', data[:200])
    try:
        return data.decode(named[1].decode() if named else 'utf-8')
    except (LookupError, UnicodeDecodeError):
        return data.decode('utf-8', 'replace')


def alone(text):
    declared = DOCTYPE.search(text)
    text = DOCTYPE.sub('', PROLOG.sub('', text), count=1)
    if declared:
        values = {name: first or second for name, first, second in ENTITY.findall(declared[0])}
        if sum(len(values.get(name, '')) for name in REFERENCE.findall(text)) > MAX_FILE:
            raise ConversionError('The drawing is too large', code='err_document_too_large')
        text = REFERENCE.sub(lambda found: values.get(found[1], found[0]), text)
    outside = 0

    def quiet(found):
        nonlocal outside
        made, count = ADDRESS.subn('', found[0])
        outside += bool(count)
        return made

    return OUTSIDE_IMAGE.sub(quiet, text), outside


def length(text):
    found = LENGTH.fullmatch(text or '')
    value = float(found[1]) * UNITS.get(found[2].lower(), 0) if found else 0
    return value if math.isfinite(value) else 0


def natural_size(text):
    root = ROOT.search(COMMENT.sub('', text))
    if not root:
        raise ConversionError('This is not an SVG drawing', code='err_drawing_damaged')
    given = {name: first or second for name, first, second in ATTRIBUTE.findall(root[0])}
    width, height = length(given.get('width')), length(given.get('height'))
    box = [float(part) for part in re.split(r'[\s,]+', (given.get('viewBox') or '').strip()) if re.fullmatch(r'[+-]?\d*\.?\d+(?:e[+-]?\d+)?', part, re.I)]
    ratio = box[2] / box[3] if len(box) == 4 and box[2] > 0 and box[3] > 0 else 0
    if width and height:
        return width, height
    if ratio:
        return (width, width / ratio) if width else (height * ratio, height) if height else (box[2], box[3])
    return width or DEFAULT_SIZE[0], height or DEFAULT_SIZE[1]


def page_of(data, width, height):
    zoom = max(1, SHORTEST / max(width, height)) if max(width, height) <= LONGEST else LONGEST / max(width, height)
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'\">"
        f'<style>@page {{ size: {width * zoom:.3f}px {height * zoom:.3f}px; margin: 0; }} html, body {{ margin: 0; padding: 0; overflow: hidden; }}'
        f'img {{ display: block; width: {width:.3f}px; height: {height:.3f}px; zoom: {zoom:.6f}; break-inside: avoid; }}</style></head>'
        f'<body><img src="data:image/svg+xml;base64,{base64.b64encode(data).decode()}"></body></html>'
    )


def printed(data, size, target, stopped):
    import pymupdf
    done = browser.print_page(page_of(data, *size), target, stopped)
    if not done:
        return done
    with pymupdf.open(target) as doc:
        if doc.page_count > 1:
            doc.select([0])
            doc.saveIncr()
        return bool(doc[0].get_drawings() or doc[0].get_images() or doc[0].get_text().strip() or not blank(doc[0]))


def blank(page):
    return not any(page.get_pixmap(dpi=20, alpha=True).samples)


@one_at_a_time
def simple_print(data, target):
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype='svg') as drawing:
            made = drawing.convert_to_pdf()
    except Exception as error:
        raise ConversionError('The drawing could not be read', code='err_drawing_damaged') from error
    with pymupdf.open('pdf', made) as doc:
        if blank(doc[0]):
            raise ConversionError('The drawing is empty', code='err_drawing_damaged')
        doc.save(target, garbage=3, deflate=True)


def convert(path, target, output_format, options, folder, stopped=lambda: False):
    import pymupdf
    from PIL import Image

    from ..image import MAX_PIXELS, ImageConverter
    text, outside = alone(as_text(read_drawing(path)))
    size, data = natural_size(text), text.encode('utf-8', 'replace')
    sheet = target if output_format == 'pdf' else str(folder / 'drawing.pdf')
    done = printed(data, size, sheet, stopped)
    if done is None:
        return None, False, 0
    if not done:
        simple_print(data, sheet)
    if output_format == 'pdf':
        return target, not done, outside
    with pymupdf.open(sheet) as doc:
        page = doc[0]
        longest = SIDES.get(options.get('drawing_size'), SIDES['medium'])
        scale = min(longest / max(page.rect.width, page.rect.height), math.sqrt(MAX_PIXELS / (page.rect.width * page.rect.height)))
        pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True)
        picture = str(folder / 'drawing.png')
        pixels.save(picture)
    if stopped():
        return None, False, 0
    if output_format == 'png':
        with Image.open(picture) as image:
            image.save(target, optimize=True)
        return target, not done, outside
    return ImageConverter().convert(picture, target, output_format), not done, outside
