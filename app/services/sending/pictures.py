import io
import re
import struct
import zlib

from ...utils.exceptions import CodedError
from ..image import ORIENTATION, eight_bit, open_picture, upright
from .tiff import GPS, INTEROP, Tiff, only_orientation

KINDS = ('metadata', 'gps', 'camera', 'thumbnail', 'extra')
PNG = b'\x89PNG\r\n\x1a\n'
XMP_MARK = b'http://ns.adobe.com/xap/1.0/\0'
MORE_XMP = b'http://ns.adobe.com/xmp/extension/\0'
SEGMENT_END = re.compile(rb'\xff[^\x00\xd0-\xd7\xff]', re.S)
OWNER = {315: 'author', 33432: 'copyright', 270: 'description', 305: 'program', 306: 'date', 0x9C9B: 'title', 0x9C9C: 'description', 0x9C9D: 'author', 0x9C9E: 'keywords', 0x9C9F: 'subject'}
OWNER_EXIF = {0x9286: 'description', 0x9003: 'date', 0x9004: 'date', 0xA430: 'author', 0x9010: 'date', 0x9011: 'date', 0x9012: 'date', 0x9290: 'date', 0x9291: 'date', 0x9292: 'date'}
MAKER = {271: 'camera', 272: 'camera', 316: 'camera'}
MAKER_EXIF = {0xA431: 'serial', 0xA433: 'lens', 0xA434: 'lens', 0xA435: 'serial'}
KEPT_EXIF = {0xA001, INTEROP, 0x9000, 0xA000}
XMP_TAG, IPTC_TAG, PHOTOSHOP_TAG = 700, 33723, 34377
XMP_FIELDS = (
    ('author', r'dc:creator'), ('program', r'xmp:CreatorTool'), ('description', r'dc:description'), ('title', r'dc:title'), ('date', r'(?:xmp:CreateDate|photoshop:DateCreated)'),
    ('copyright', r'dc:rights'),
)
SMALL_THUMB = 64
DIFFERENT = 28
MAX_XMP = 2 * 1024 * 1024


def kind_of(data):
    head = bytes(data[:16])
    if head[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if head[:8] == PNG:
        return 'png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    if head[:4] in (b'II*\0', b'MM\0*'):
        return 'tiff'
    if head[:4] in (b'II+\0', b'MM\0+'):
        return 'bigtiff'
    if head[:4] == b'GIF8':
        return 'gif'
    return 'heic' if head[4:8] == b'ftyp' else ''


def jpeg_parts(data):
    parts, at, size = [], 2, len(data)
    while at + 2 <= size:
        if data[at] != 0xFF:
            return None
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
            continue
        if mark == 0xD9:
            return [*parts, (mark, at, at + 2)]
        length = int.from_bytes(data[at + 2:at + 4], 'big')
        end = at + 2 + length
        if length < 2 or end > size:
            return None
        if mark == 0xDA:
            found = SEGMENT_END.search(data, end)
            if not found:
                return None
            end = found.start()
        parts.append((mark, at, end))
        at = end
    return None


def png_parts(data):
    parts, at = [], 8
    while at + 12 <= len(data):
        length = struct.unpack_from('>I', data, at)[0]
        end = at + 12 + length
        if end > len(data):
            return None
        name = bytes(data[at + 4:at + 8])
        parts.append((name, at, end))
        at = end
        if name == b'IEND':
            return parts
    return None


def webp_parts(data):
    parts, at = [], 12
    size = min(len(data), struct.unpack_from('<I', data, 4)[0] + 8)
    while at + 8 <= size:
        length = struct.unpack_from('<I', data, at + 4)[0]
        end = at + 8 + length + length % 2
        if at + 8 + length > size:
            return None
        parts.append((bytes(data[at:at + 4]), at, min(end, size)))
        at = end
    return parts


def gif_parts(data):
    def blocks(at):
        while data[at]:
            at += data[at] + 1
        return at + 1
    try:
        flags = data[10]
        at, parts = 13 + (3 << (flags & 7) + 1 if flags & 0x80 else 0), []
        while data[at] != 0x3B:
            start = at
            if data[at] == 0x21:
                name, at = data[at + 1], blocks(at + 2)
                parts.append((name, start, at))
            elif data[at] == 0x2C:
                flags = data[at + 9]
                at = blocks(at + 11 + (3 << (flags & 7) + 1 if flags & 0x80 else 0))
            else:
                return None
        return [*parts, (0x3B, at, at + 1)]
    except IndexError:
        return None


def place_of_gps(tiff):
    found = {}
    for name, reference, number in (('lat', 1, 2), ('lon', 3, 4)):
        tag, side = tiff.find('gps', number), tiff.find('gps', reference)
        if tag and tag.kind in (5, 10) and tag.count >= 3:
            degrees, minutes, seconds = tiff.ratios(tag)[:3]
            sign = -1 if side and tiff.text(side).upper() in ('S', 'W') else 1
            found[name] = sign * (degrees + minutes / 60 + seconds / 3600)
    return f'{found["lat"]:.5f}, {found["lon"]:.5f}' if len(found) == 2 and any(found.values()) else ''


def look_tiff(tiff, found, photo=True, **place):
    names = {**{('main', key): value for key, value in {**OWNER, **MAKER}.items()}, **{('exif', key): value for key, value in {**OWNER_EXIF, **MAKER_EXIF}.items()}}
    seen = set()
    for folder in tiff.folders:
        for tag in folder.tags:
            label = names.get(('main' if folder.name == 'page' else folder.name, tag.number))
            text = tiff.text(tag) if label else ''
            if text and text.strip('0: ') and (label, text) not in seen:
                seen.add((label, text))
                found.add('camera' if label in ('camera', 'lens', 'serial') else 'metadata', text, label=label, secret=label in ('author', 'description', 'serial', 'title'), **place)
    if any(folder.name == 'gps' and any(tag.number for tag in folder.tags) for folder in tiff.folders):
        found.add('gps', place_of_gps(tiff), label='position', secret=False, **place)
    maker = tiff.find('exif', 0x927C)
    if maker and any(tiff.raw(maker)) and 'camera' not in found.kinds:
        found.add('camera', label='maker', **place)
    if photo and tiff.thumbnail():
        found.add('thumbnail', label='thumbnail', **place)


def look_xmp(data, found, **place):
    text = bytes(data[:MAX_XMP]).decode('utf-8', 'replace')
    if re.search(r'GPSLatitude|GPSLongitude', text):
        found.add('gps', label='position', **place)
    known = {item['quote'] for item in found.kinds.get('metadata', {'items': ()})['items']}
    before = len(known)
    for label, name in XMP_FIELDS:
        match = re.search(rf'{name}\s*=\s*"([^"]+)"', text) or re.search(rf'<{name}[^>]*>(.*?)</{name}>', text, re.S)
        value = ' '.join(re.sub(r'<[^>]+>', ' ', match[1]).split()) if match else ''
        if value and value not in known:
            known.add(value)
            found.add('metadata', value, label=label, secret=label in ('author', 'description', 'title'), **place)
    if len(known) == before and not before and re.search(r'<rdf:Description[^>]*?\s(?!xmlns|rdf:about)[\w-]+:[\w-]+\s*=|<rdf:Description[^>]*>\s*<', text):
        found.add('metadata', label='xmp', **place)


def look_iptc(found, **place):
    found.add('metadata', label='iptc', **place)


def exif_of(data, kind, parts):
    if kind == 'jpg':
        return [(start + 10, end) for mark, start, end in parts if mark == 0xE1 and data[start + 4:start + 10] == b'Exif\0\0']
    if kind == 'png':
        return [(start + 8, end - 4) for name, start, end in parts if name == b'eXIf']
    if kind == 'webp':
        return [(start + (14 if data[start + 8:start + 14] == b'Exif\0\0' else 8), end) for name, start, end in parts if name == b'EXIF']
    return []


PARTS = {'jpg': jpeg_parts, 'png': png_parts, 'webp': webp_parts, 'gif': gif_parts}


def split(data):
    kind = kind_of(data)
    if kind not in PARTS:
        return kind, []
    parts = PARTS[kind](data)
    if parts is None or not parts:
        raise CodedError('err_image_damaged', 'The picture is damaged')
    return kind, parts


def png_text(data, start, end):
    name, _, value = bytes(data[start + 8:end - 4]).partition(b'\0')
    try:
        if data[start + 4:start + 8] == b'zTXt':
            value = zlib.decompressobj().decompress(value[1:], MAX_XMP)
        elif data[start + 4:start + 8] == b'iTXt':
            packed, rest = value[:1] == b'\1', value[2:].split(b'\0', 2)[-1]
            value = zlib.decompressobj().decompress(rest, MAX_XMP) if packed else rest
    except zlib.error:
        value = b''
    return name.decode('latin-1'), value


def look(data, found, thumbs=False, **place):
    kind, parts = split(data)
    for start, _end in exif_of(data, kind, parts):
        look_tiff(Tiff(data, start), found, **place)
    if kind == 'jpg':
        for mark, start, end in parts:
            if mark == 0xE1 and data[start + 4:start + 4 + len(XMP_MARK)] == XMP_MARK:
                look_xmp(data[start + 4 + len(XMP_MARK):end], found, **place)
            elif mark == 0xE1 and data[start + 4:start + 4 + len(MORE_XMP)] == MORE_XMP and 'metadata' not in found.kinds:
                found.add('metadata', label='xmp', **place)
            elif mark == 0xED and b'8BIM\x04\x04' in data[start:end]:
                look_iptc(found, **place)
            elif mark == 0xFE and any(data[start + 4:end]):
                found.add('metadata', bytes(data[start + 4:end]).decode('utf-8', 'replace').strip('\0 '), label='description', **place)
            elif mark == 0xEB:
                found.add('metadata', label='origin', **place)
        rest = data[parts[-1][2]:]
        if len(rest) > 16 and any(rest):
            found.add('extra', label='film' if b'ftyp' in rest[:4096] or b'ftyp' in rest[-8 * 1024 * 1024:] else 'behind', size=len(rest), **place)
    elif kind == 'png':
        for name, start, end in parts:
            if name in (b'tEXt', b'zTXt', b'iTXt'):
                label, value = png_text(data, start, end)
                if label == 'XML:com.adobe.xmp':
                    look_xmp(value, found, **place)
                elif value.strip():
                    found.add('metadata', value.decode('utf-8', 'replace'), label={'Author': 'author', 'Software': 'program', 'Title': 'title'}.get(label, 'description'), **place)
            elif name == b'tIME':
                found.add('metadata', '-'.join(f'{part:02d}' for part in struct.unpack_from('>HBB', data, start + 8)), label='date', secret=False, **place)
            elif name == b'caBX':
                found.add('metadata', label='origin', **place)
        rest = data[parts[-1][2]:]
        if len(rest) > 16 and any(rest):
            found.add('extra', label='behind', size=len(rest), **place)
    elif kind == 'webp':
        for name, start, end in parts:
            if name == b'XMP ':
                look_xmp(data[start + 8:end], found, **place)
    elif kind == 'gif':
        for name, start, end in parts:
            if name == 0xFE:
                found.add('metadata', bytes(data[start + 3:end - 1]).decode('utf-8', 'replace'), label='description', **place)
            elif name == 0xFF and data[start + 3:start + 14] == b'XMP DataXMP':
                look_xmp(data[start + 14:end], found, **place)
    elif kind == 'tiff':
        tiff = Tiff(data, 0, photo=False)
        look_tiff(tiff, found, photo=False, **place)
        for folder in tiff.folders:
            for tag in folder.tags:
                if tag.number == XMP_TAG:
                    look_xmp(tiff.raw(tag), found, **place)
                elif tag.number in (IPTC_TAG, PHOTOSHOP_TAG) and 'metadata' not in found.kinds:
                    look_iptc(found, **place)
    elif kind == 'heic':
        exif, xmp = heic_places(data)
        if exif is not None:
            look_tiff(Tiff(data, exif), found, **place)
        if xmp:
            look_xmp(data[xmp[0]:xmp[1]], found, **place)
    elif kind == 'bigtiff':
        found.skip('unseen_picture', **place)
    if thumbs and 'thumbnail' in found.kinds and other_view(data, kind, parts):
        found.tell('thumbnail', warning='thumbnail_other')
    return kind


def heic_places(data):
    try:
        with open_picture(io.BytesIO(bytes(data))) as image:
            blobs = image.info.get('exif') or b'', image.info.get('xmp') or b''
    except (OSError, ValueError, SyntaxError) as error:
        raise CodedError('err_image_damaged', 'The picture is damaged') from error
    exif, xmp = blobs
    begins = [at for at in (exif.find(b'II*\0'), exif.find(b'MM\0*')) if at >= 0]
    start = data.find(exif[min(begins):]) if begins else -1
    place = data.find(xmp) if xmp else -1
    if begins and start < 0 or xmp and place < 0:
        raise CodedError('err_check_picture', 'The details of this picture cannot be read')
    return start if begins else None, (place, place + len(xmp)) if xmp else None


def other_view(data, kind, parts):
    import numpy
    for start, _end in exif_of(data, kind, parts):
        tiff = Tiff(data, start)
        thumbnail = tiff.thumbnail()
        if not thumbnail:
            continue
        try:
            with open_picture(io.BytesIO(bytes(data[start + thumbnail[0]:start + sum(thumbnail)]))) as small, open_picture(io.BytesIO(bytes(data))) as whole:
                whole.draft('RGB', (SMALL_THUMB * 4, SMALL_THUMB * 4))
                sides = small.width / small.height, whole.width / whole.height
                bars = abs(sides[0] - sides[1]) / sides[1] > 0.02
                views = []
                for picture in (small, whole):
                    picture = eight_bit(picture).convert('L')
                    if bars and picture.width / picture.height == sides[0]:
                        inside = min(picture.height, round(picture.width / sides[1])), min(picture.width, round(picture.height * sides[1]))
                        left, top = (picture.width - inside[1]) // 2, (picture.height - inside[0]) // 2
                        picture = picture.crop((left, top, left + inside[1], top + inside[0]))
                    views.append(numpy.asarray(picture.resize((SMALL_THUMB, SMALL_THUMB)), numpy.float32))
        except (OSError, ValueError, SyntaxError, ZeroDivisionError):
            return True
        return float(numpy.abs(views[0] - views[1]).mean()) > DIFFERENT
    return False


def unwanted(kinds, photo=True):
    def check(folder, number):
        if folder == 'gps':
            return 'gps' in kinds
        if number == GPS:
            return 'gps' in kinds
        if folder == 'thumbnail':
            return 'thumbnail' in kinds
        if folder in ('main', 'page'):
            if number in OWNER or number in (XMP_TAG, IPTC_TAG, PHOTOSHOP_TAG):
                return 'metadata' in kinds
            return 'camera' in kinds and number in MAKER
        if folder == 'exif':
            if number in OWNER_EXIF:
                return 'metadata' in kinds
            return 'camera' in kinds and number not in KEPT_EXIF
        return False
    return check


def clean_exif(data, kinds):
    tiff = Tiff(data)
    if not tiff.order:
        return b''
    if {'metadata', 'gps', 'camera', 'thumbnail'} <= set(kinds):
        turn = tiff.find('main', ORIENTATION)
        value = tiff.whole(turn) if turn else 1
        return only_orientation(value) if value in range(2, 9) else b''
    tiff.drop(unwanted(kinds))
    return bytes(tiff.data)


def drops_xmp(data, kinds):
    return 'metadata' in kinds or 'gps' in kinds and b'GPS' in data


def strip(data, kinds):
    kinds = set(kinds)
    kind, parts = split(data)
    work = {'jpg': strip_jpeg, 'png': strip_png, 'webp': strip_webp, 'gif': strip_gif}.get(kind)
    if work:
        return work(data, parts, kinds)
    data = bytearray(data)
    if kind == 'tiff':
        tiff = Tiff(data, 0, photo=False)
        if 'gps' in kinds and 'metadata' not in kinds:
            for folder in tiff.folders:
                for tag in folder.tags:
                    if tag.number == XMP_TAG and b'GPS' in tiff.raw(tag):
                        tiff.blank(tag.place, tag.size)
        tiff.drop(unwanted(kinds, photo=False))
    elif kind == 'heic':
        exif, xmp = heic_places(data)
        if exif is not None:
            Tiff(data, exif).drop(unwanted(kinds))
        if xmp and drops_xmp(data[xmp[0]:xmp[1]], kinds):
            data[xmp[0]:xmp[1]] = b' ' * (xmp[1] - xmp[0])
    return bytes(data)


def strip_jpeg(data, parts, kinds):
    pieces, extra = [b'\xff\xd8'], data[parts[-1][2]:]
    for mark, start, end in parts:
        piece = bytes(data[start:end])
        body = piece[4:]
        if mark == 0xE1 and body.startswith(b'Exif\0\0'):
            cleaned = clean_exif(bytearray(body[6:]), kinds)
            piece = b'\xff\xe1' + struct.pack('>H', len(cleaned) + 8) + b'Exif\0\0' + cleaned if cleaned else b''
        elif mark == 0xE1:
            piece = b'' if drops_xmp(body, kinds) else piece
        elif mark == 0xE2 and body.startswith(b'MPF\0'):
            piece = b'' if 'extra' in kinds else piece
        elif mark in (0xFE, 0xED, 0xEB) or 0xE3 <= mark <= 0xEF and mark != 0xEE:
            piece = b'' if 'metadata' in kinds else piece
        pieces.append(piece)
    if 'extra' not in kinds:
        pieces.append(bytes(extra))
    return b''.join(pieces)


def chunk(name, body):
    return struct.pack('>I', len(body)) + name + body + struct.pack('>I', zlib.crc32(name + body))


def strip_png(data, parts, kinds):
    pieces = [PNG]
    for name, start, end in parts:
        piece = bytes(data[start:end])
        if name == b'eXIf':
            cleaned = clean_exif(bytearray(piece[8:-4]), kinds)
            piece = chunk(name, cleaned) if cleaned else b''
        elif name in (b'tEXt', b'zTXt', b'iTXt'):
            piece = b'' if 'metadata' in kinds or b'xmp' in piece[:40] and drops_xmp(png_text(data, start, end)[1], kinds) else piece
        elif name in (b'tIME', b'caBX'):
            piece = b'' if 'metadata' in kinds else piece
        pieces.append(piece)
    if 'extra' not in kinds:
        pieces.append(bytes(data[parts[-1][2]:]))
    return b''.join(pieces)


def strip_webp(data, parts, kinds):
    pieces, left = [], set()
    for name, start, end in parts:
        piece = bytes(data[start:end])
        if name == b'EXIF':
            head = 6 if piece[8:14] == b'Exif\0\0' else 0
            cleaned = clean_exif(bytearray(piece[8 + head:]), kinds)
            piece = name + struct.pack('<I', len(cleaned)) + cleaned + bytes(len(cleaned) % 2) if cleaned else b''
        elif name == b'XMP ':
            piece = b'' if drops_xmp(piece, kinds) else piece
        if piece:
            left.add(name)
        pieces.append(piece)
    for index, (name, _start, _end) in enumerate(parts):
        if name == b'VP8X':
            flags = pieces[index][8] & ~0x0C | (0x08 if b'EXIF' in left else 0) | (0x04 if b'XMP ' in left else 0)
            pieces[index] = pieces[index][:8] + bytes([flags]) + pieces[index][9:]
    body = b'WEBP' + b''.join(pieces)
    return b'RIFF' + struct.pack('<I', len(body)) + body


def strip_gif(data, parts, kinds):
    if 'metadata' not in kinds:
        return bytes(data)
    pieces, at = [], 0
    for name, start, end in parts:
        if name == 0xFE or name == 0xFF and data[start + 3:start + 14] == b'XMP DataXMP':
            pieces.append(bytes(data[at:start]))
            at = end
    return b''.join([*pieces, bytes(data[at:parts[-1][2]])])


def same_picture(before, after):
    import numpy
    from PIL import ImageSequence
    with open_picture(io.BytesIO(before)) as one, open_picture(io.BytesIO(after)) as two:
        if getattr(one, 'n_frames', 1) != getattr(two, 'n_frames', 1):
            return False
        for first, second in zip(ImageSequence.Iterator(one), ImageSequence.Iterator(two)):
            first, second = upright(first), upright(second)
            if first.size != second.size or first.mode != second.mode or not numpy.array_equal(numpy.asarray(first), numpy.asarray(second)):
                return False
            if getattr(one, 'format', '') in ('MPO', 'JPEG'):
                break
    return True
