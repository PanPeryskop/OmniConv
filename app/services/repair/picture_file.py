import io
import struct
import zlib

import numpy
from PIL import Image, ImageFile

from ...utils.exceptions import CodedError
from ..image import MAX_PIXELS, open_picture
from ..pdf_health import ZERO_RUN
from .inflate import WRAPPED, inflate

GRAY = 128
JPEG_END = b'\xff\xd9'
AFTER_END = 0.02
SAVED = {'gif': 'GIF', 'tiff': 'TIFF', 'webp': 'WEBP', 'bmp': 'BMP', 'png': 'PNG'}
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def loaded(data, forgiving):
    before, ImageFile.LOAD_TRUNCATED_IMAGES = ImageFile.LOAD_TRUNCATED_IMAGES, forgiving
    try:
        with open_picture(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise CodedError('err_repair_too_large', 'The image is too large')
            frames = getattr(image, 'n_frames', 1)
            for frame in range(frames if not forgiving and frames < 500 else 1):
                image.seek(frame)
                image.load()
            image.seek(0)
            result = image.copy()
            result.format = image.format
            return result
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = before


def empty_rows(image, value):
    pixels = numpy.asarray(image.convert('RGB'))
    same = (numpy.abs(pixels.astype(numpy.int16) - value) <= 1).all(axis=(1, 2))
    full = numpy.flatnonzero(~same)
    return image.height - (int(full[-1]) + 1 if len(full) else 0)


def same_rows(image):
    pixels = numpy.asarray(image.convert('RGB'))
    return max((int((pixels == row[0]).all(axis=(1, 2)).sum()) for row in (pixels[0], pixels[-1]) if (row == row[0]).all()), default=0)


def scan_end(data):
    place = data.find(b'\xff\xda')
    while place >= 0:
        place = data.find(b'\xff', place + 2 if data[place + 1] == 0xDA else place + 1)
        if place < 0 or place + 1 >= len(data):
            return -1
        if data[place + 1] == 0xD9:
            return place + 2
        if data[place + 1] == 0xC4 or data[place + 1] == 0xDA:
            place = data.find(b'\xff\xda', place)
    return -1


def hidden_loss(data, image):
    end = scan_end(data)
    if end < 0 or len(data) - end < len(data) * AFTER_END or data[end:end + 2] == b'\xff\xd8' or b'\xff\xd8\xff' in data[end:]:
        return 0
    return empty_rows(image, GRAY)


def repair_jpeg(data, target, notes):
    image = loaded(data, True)
    lost = empty_rows(image, GRAY)
    if lost >= image.height:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    end = scan_end(data)
    data = data.rstrip(b'\0') if end < 0 else data[:end]
    with open(target, 'wb') as handle:
        handle.write(data + (b'' if data.endswith(JPEG_END) else JPEG_END))
    return image.height, lost, 'jpg'


def png_chunks(data):
    place = 8
    while place + 8 <= len(data):
        size, kind = struct.unpack('>I4s', data[place:place + 8])
        yield kind, data[place + 8:place + 8 + size]
        if place + 12 + size > len(data) or not kind.isalpha():
            return
        place += 12 + size


def sound_chunks(data, packed):
    place, kept = 8, []
    for kind, body in png_chunks(data):
        whole = data[place + 8 + len(body):place + 12 + len(body)] == struct.pack('>I', zlib.crc32(kind + body))
        if kind == b'IDAT':
            if not whole and kept and place + 12 + len(body) < len(data):
                break
            kept.append(body)
        place += 12 + len(body)
    return kept or packed


def repair_png(data, target, notes, budget):
    head, packed, kept, animated = None, [], [], False
    for kind, body in png_chunks(data):
        if kind == b'IHDR' and len(body) == 13:
            head = body
        elif kind == b'IDAT':
            packed.append(body)
        elif kind in (b'PLTE', b'tRNS', b'gAMA', b'cHRM', b'sRGB', b'iCCP', b'pHYs'):
            kept.append((kind, body))
        elif kind == b'acTL':
            animated = True
    if head is None or not packed or animated:
        return None
    packed = sound_chunks(data, packed)
    width, height, depth, color, _packing, _filter, woven = struct.unpack('>IIBBBBB', head)
    if width * height > MAX_PIXELS or color not in CHANNELS:
        raise CodedError('err_repair_too_large', 'The image is too large')
    if woven:
        return None
    stride = 1 + (width * depth * CHANNELS[color] + 7) // 8
    found = inflate(joined := b''.join(packed), 0, len(joined), WRAPPED, budget, stride * height, trim=True)
    rows = min(height, found.size // stride)
    for number in range(rows):
        if found.data[number * stride] > 4:
            rows = number
            break
    if not rows:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    blank = bytes([0]) + bytes([GRAY if color in (0, 2) and depth == 8 else 0]) * (stride - 1)
    body = zlib.compress(found.data[:rows * stride] + blank * (height - rows))
    with open(target, 'wb') as handle:
        handle.write(b'\x89PNG\r\n\x1a\n')
        for kind, content in ((b'IHDR', head), *kept, (b'IDAT', body), (b'IEND', b'')):
            handle.write(struct.pack('>I', len(content)) + kind + content + struct.pack('>I', zlib.crc32(kind + content)))
    return height, height - rows, 'png'


def repair_picture(path, source, kind, place, target, notes, budget):
    data = source[place:]
    try:
        image = loaded(data, False)
        lost = hidden_loss(data, image) if kind == 'jpg' else 0
        if not lost:
            if not place:
                if kind == 'jpg' and ZERO_RUN in data[max(data.find(b'\xff\xda'), 0):data.rfind(JPEG_END)]:
                    notes.add('note_repair_picture_unsure')
                return None
            with open(target, 'wb') as handle:
                handle.write(data)
            notes.add('note_repair_picture_whole')
            return kind
    except CodedError:
        raise
    except Image.DecompressionBombError as error:
        raise CodedError('err_repair_too_large', 'The image is too large') from error
    except Exception:
        lost = 0
    try:
        made = repair_jpeg(data, target, notes) if kind == 'jpg' else repair_png(data, target, notes, budget) if kind == 'png' else None
        if made is None:
            image = loaded(data, True)
            lost = same_rows(image)
            if lost >= image.height:
                raise CodedError('err_repair_nothing', 'Nothing could be recovered')
            image.save(target, SAVED[kind] if kind in SAVED else 'PNG')
            made = image.height, lost, kind if kind in SAVED else 'png'
    except CodedError:
        raise
    except Exception as error:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered') from error
    height, lost, made_kind = made
    share = max(1, min(99, round(lost * 100 / height))) if lost else 0
    notes.add('note_repair_picture_cut' if share else 'note_repair_picture_rough', share or 1)
    return made_kind

