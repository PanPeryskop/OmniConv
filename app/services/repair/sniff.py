import re

import olefile

from ..formats import INPUTS

ZEROS = 1024 * 1024
START = 64 * 1024
PICTURES = (
    (b'\xff\xd8\xff', 'jpg'), (b'\x89PNG\r\n\x1a\n', 'png'), (b'GIF87a', 'gif'), (b'GIF89a', 'gif'), (b'II*\0', 'tiff'), (b'MM\0*', 'tiff'),
)
BRANDS = {b'heic': 'heic', b'heix': 'heic', b'mif1': 'heic', b'msf1': 'heic', b'avif': 'avif'}
STREAMS = (('WordDocument', 'doc'), ('PowerPoint Document', 'ppt'), ('Workbook', 'xls'), ('Book', 'xls'))
WEB = re.compile(rb'^\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)?<(?:!doctype\s+html|html|head|body)\b', re.I | re.S)
PDF_BODY = re.compile(rb'\d+\s+\d+\s+obj\b')
IMAGES = ('jpg', 'png', 'gif', 'tiff', 'webp', 'bmp', 'heic', 'avif')
TEXTS = ('txt', 'md', 'markdown', 'csv', 'srt')
MEDIA = tuple(INPUTS['video'] + INPUTS['audio'])


def picture_kind(head):
    if head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        return 'webp'
    if head.startswith(b'BM') and head[6:10] == b'\0\0\0\0':
        return 'bmp'
    if head[4:8] == b'ftyp':
        return BRANDS.get(head[8:12])
    return next((kind for mark, kind in PICTURES if head.startswith(mark)), None)


def old_office(path):
    try:
        with olefile.OleFileIO(path) as file:
            if file.exists('EncryptedPackage'):
                return 'locked'
            return next((kind for stream, kind in STREAMS if file.exists(stream)), 'ole')
    except Exception:
        return 'ole'


def only_zeros(source):
    return not any(source[place:place + ZEROS].strip(b'\0') for place in range(0, len(source), ZEROS))


def is_tar(source):
    return source[257:262] == b'ustar'


def kind_of(path, source, claimed):
    head = source[:START]
    if only_zeros(source):
        return 'zeros', 0
    if head.startswith(olefile.MAGIC):
        return old_office(path), 0
    if b'%PDF-' in head[:1024]:
        return 'pdf', 0
    if head.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        return 'zip', 0
    if picture_kind(head):
        return picture_kind(head), 0
    if head.startswith(b'\x1f\x8b'):
        return 'gz', 0
    if is_tar(source):
        return 'tar', 0
    if head.startswith(b'{\\rtf'):
        return 'rtf', 0
    if claimed not in TEXTS and WEB.match(head):
        return 'web', 0
    if claimed in TEXTS and head.count(b'\0') < len(head) * 0.6:
        return 'text', 0
    if claimed in MEDIA:
        return 'media', 0
    if source.find(b'PK\x03\x04') >= 0 or source.find(b'PK\x01\x02') >= 0:
        return 'zip', 0
    if claimed == 'pdf' and PDF_BODY.search(source) or b'%PDF-' in head:
        return 'pdf', 0
    for mark, kind in PICTURES:
        place = head.find(mark)
        if place > 0 and (kind == 'png' or claimed in IMAGES + ('jpeg',)):
            return kind, place
    return None, 0


def same_kind(kind, claimed):
    aliases = {'jpeg': 'jpg', 'tif': 'tiff', 'heif': 'heic', 'markdown': 'md', 'tgz': 'gz'}
    return aliases.get(kind, kind) == aliases.get(claimed, claimed)
