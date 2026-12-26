import io
import struct

A4 = (595.0, 842.0)
SCREEN_POINT = 72 / 96
TALL = 3
LONGEST_PAGE = 14400
JPEG_QUALITY = 90
LOSSLESS_SOURCES = {'PNG', 'BMP', 'TIFF', 'GIF', 'ICO'}
SAME_SIZE = 1.1
TURNS = {1: 0, 3: 180, 6: 270, 8: 90}
KEPT_MARKERS = {0xE0, 0xE2, 0xEE}
PNG_COLORS = {0: 1, 2: 3}


def plain_jpeg(data):
    if data[:2] != b'\xff\xd8':
        return None
    result, position = [b'\xff\xd8'], 2
    while position + 4 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        if marker == 0xFF:
            position += 1
            continue
        end = position + 2 + struct.unpack('>H', data[position + 2:position + 4])[0]
        segment = data[position:end]
        if marker == 0xDA:
            finish = data.find(b'\xff\xd9', end)
            return b''.join([*result, data[position:finish + 2] if finish > 0 else data[position:]])
        if not (0xE0 <= marker <= 0xEF or marker == 0xFE) or marker in KEPT_MARKERS and not segment[4:].startswith(b'MPF'):
            result.append(segment)
        position = end
    return None


def encoded(image, kind, **options):
    target = io.BytesIO()
    image.save(target, kind, **options)
    return target.getvalue()


def packed(image, source_format, budget, profile=None):
    options = {'icc_profile': profile} if profile else {}
    if image.mode == '1':
        return encoded(image, 'PNG')
    photo = encoded(image, 'JPEG', quality=JPEG_QUALITY, **options)
    if source_format not in LOSSLESS_SOURCES:
        return photo
    exact = encoded(image, 'PNG', **options)
    return exact if len(exact) <= max(len(photo), budget * SAME_SIZE) else photo


def place(width, height):
    if height > width * TALL:
        return (A4[0], min(LONGEST_PAGE, A4[0] * height / width)), None
    sheet = A4 if height >= width else A4[::-1]
    scale = min(sheet[0] / width, sheet[1] / height, SCREEN_POINT)
    left, top = (sheet[0] - width * scale) / 2, (sheet[1] - height * scale) / 2
    return sheet, (left, top, left + width * scale, top + height * scale)


def png_chunks(data):
    position = 8
    while position < len(data):
        length = struct.unpack('>I', data[position:position + 4])[0]
        yield data[position + 4:position + 8], data[position + 8:position + 8 + length]
        position += length + 12


def keep_packed(doc, xref, data):
    chunks = list(png_chunks(data))
    width, _, bits, color = struct.unpack('>IIBB', chunks[0][1][:10])
    if color not in PNG_COLORS:
        return
    doc.update_stream(xref, b''.join(body for name, body in chunks if name == b'IDAT'), compress=False)
    doc.xref_set_key(xref, 'Filter', '/FlateDecode')
    doc.xref_set_key(xref, 'DecodeParms', f'<</Predictor 15/Colors {PNG_COLORS[color]}/BitsPerComponent {bits}/Columns {width}>>')


def add_page(doc, data, size, turn=0):
    import pymupdf
    sheet, box = place(*size)
    page = doc.new_page(width=sheet[0], height=sheet[1])
    xref = page.insert_image(pymupdf.Rect(box) if box else page.rect, stream=data, rotate=turn)
    if data.startswith(b'\x89PNG'):
        keep_packed(doc, xref, data)


def original(path, image, orientation):
    if image.format not in ('JPEG', 'MPO') or image.mode not in ('RGB', 'L') or orientation not in TURNS:
        return None
    with open(path, 'rb') as handle:
        return plain_jpeg(handle.read())
