import email
import email.policy
import io
import posixpath
import re
import struct
import zipfile

import olefile
from bs4 import BeautifulSoup, Comment
from lxml import etree

from ..utils.xml_lock import one_at_a_time

REMOVED = 'removed-link'
ADDRESS_RE = re.compile(r'^\s*(?:[a-z][a-z0-9+.\-]*:|//|\\\\|/\\|\\/)', re.I)
CSS_LINK_RE = re.compile(r'url\s*\([^)]*\)|@import[^;]*;?', re.I)
UPDATE_ATTRIBUTES = (b'dirty', b'updateFields', b'\0')
UNSAFE_TAGS = ('script', 'link', 'iframe', 'frame', 'object', 'embed', 'base', 'xml')
SCHEME_BYTES = (
    (re.compile(rb'(?<=[A-Za-z]{2})://(?=[\w\[])'), b'///'),
    (re.compile(rb'(?<=[A-Za-z]\0[A-Za-z]\0):\0/\0/\0(?=[\w\[]\0)'), b'/\0/\0/\0'),
    (re.compile(rb'\\\0\\\0(?=[\w.\-]\0[\w.\-]\0)'), b'_\0_\0'),
)
KEPT_FIELDS = ('HYPERLINK', 'TOC', 'PAGEREF', 'REF')
FIELD_START, FIELD_SEPARATOR, FIELD_END = '\x13', '\x14', '\x15'
FLAGS_OFFSET, CLX_OFFSET = 0x0A, 0x01A2
ENCRYPTED, SECOND_TABLE = 0x0100, 0x0200
MAX_DEPTH = 3
SLIDES = 'PowerPoint Document'
RECORD_HEAD = 8
OLD_SHEETS = ('Workbook', 'Book')
PASSWORD_RECORD, FIRST_RECORDS = 0x2F, 200
NETWORK_FORMULA = re.compile(rb'<((?:\w+:)?f)\b[^>]*>[^<]*?\b(?:WEBSERVICE|IMAGE|RTD|STOCKHISTORY|CUBE[A-Z]+|CALL|REGISTER(?:\.ID)?)\s*\([^<]*</\1\s*>', re.I)
NETWORK_WORD = re.compile(r'\b(?:WEBSERVICE|IMAGE|RTD|DDE|CUBE[A-Z]+|CALL|REGISTER(?:\.ID)?)\s*\(|[\'"](?:https?|ftp|file):', re.I)
REFRESH = re.compile(rb'\s(?:refreshOnLoad|refreshOnOpen)\s*=\s*(?:"[^"]*"|\'[^\']*\')')
DDE_LINK = re.compile(rb'\b(ddeService|ddeTopic|progId)\s*=\s*(?:"[^"]*"|\'[^\']*\')')
CALCULATION_ORDER = 'calcchain.xml'
ORDER_TYPE = re.compile(rb'<Override\b[^>]*calcChain\.xml[^>]*/>', re.I)
DOCUMENT_RECORD, OBJECT_LIST, TEXT_RECORD, WEB_LINK = 0x03E8, 0x0409, 0x0FBA, 0x0FD7


class UnsafeDocument(ValueError):
    pass


def xml_root(data):
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))


def xml_bytes(root):
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def local_name(name):
    return etree.QName(name).localname


def links_in(root):
    return [item for item in root.iter(etree.Element) if local_name(item) == 'Relationship']


def kind_of(link):
    return (link.get('Type') or '').rsplit('/', 1)[-1]


def clean_links(data):
    root = xml_root(data)
    for link in links_in(root):
        if kind_of(link) == 'calcChain':
            link.getparent().remove(link)
            continue
        outside = (link.get('TargetMode') or '').strip().lower() == 'external' or ADDRESS_RE.match(link.get('Target') or '')
        if outside and kind_of(link) != 'hyperlink':
            link.set('Target', REMOVED)
            link.set('TargetMode', 'External')
    return xml_bytes(root)


def without_updates(data):
    if not any(mark in data for mark in UPDATE_ATTRIBUTES):
        return data
    root = xml_root(data)
    for item in list(root.iter(etree.Element)):
        for name in list(item.attrib):
            if local_name(name) == 'dirty':
                del item.attrib[name]
        if local_name(item) == 'updateFields' and item.getparent() is not None:
            item.getparent().remove(item)
    return xml_bytes(root)


def clean_html(data, known=()):
    soup = BeautifulSoup(data, 'html.parser')
    for note in soup.find_all(string=lambda text: isinstance(text, Comment)):
        note.extract()
    for tag in soup.find_all(UNSAFE_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        for name, value in list(tag.attrs.items()):
            text = ' '.join(value) if isinstance(value, list) else str(value or '')
            if name.lower() == 'style':
                tag[name] = CSS_LINK_RE.sub('', text)
            elif ADDRESS_RE.match(text) and text not in known and not text.startswith('data:image/') and (tag.name, name) != ('a', 'href'):
                del tag[name]
        if tag.name == 'img' and not tag.get('src'):
            tag.decompose()
    for style in soup.find_all('style'):
        style.string = CSS_LINK_RE.sub('', style.get_text())
    return str(soup).encode('utf-8')


def clean_web_archive(data):
    message = email.message_from_bytes(data, policy=email.policy.default)
    parts = [part for part in message.walk() if not part.is_multipart()]
    known = {str(part['Content-Location']) for part in parts if part['Content-Location'] and part.get_content_maintype() == 'image'}
    known |= {f"cid:{str(part['Content-ID']).strip('<>')}" for part in parts if part['Content-ID']}
    for part in parts:
        if part.get_content_maintype() == 'image':
            continue
        body = part.get_payload(decode=True) or b''
        html = clean_html(body, known) if part.get_content_type() == 'text/html' else b''
        del part['Content-Transfer-Encoding']
        part.set_payload(html.decode('utf-8'), charset='utf-8')
    return message.as_bytes()


def clean_chunk(data, depth):
    head = data[:4000].lstrip()
    if head.startswith(b'PK'):
        return clean_package_bytes(data, depth + 1)
    if head.startswith((b'{\\rt', olefile.MAGIC)):
        raise UnsafeDocument('The file has an attached document that cannot be checked')
    if b'mime-version' in head.lower():
        return clean_web_archive(data)
    return clean_html(data)


def chunk_names(package):
    names = set()
    for item in package.infolist():
        if not item.filename.lower().endswith('.rels'):
            continue
        folder = posixpath.dirname(posixpath.dirname(item.filename))
        for link in links_in(xml_root(package.read(item))):
            if kind_of(link) == 'aFChunk':
                names.add(posixpath.normpath(posixpath.join('/', folder, link.get('Target') or '')).lstrip('/').lower())
    return names


@one_at_a_time
def clean_package(source, target, depth=0):
    if depth > MAX_DEPTH:
        raise UnsafeDocument('The file has too many documents inside each other')
    try:
        with zipfile.ZipFile(source) as package, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as copy:
            chunks = chunk_names(package)
            for item in package.infolist():
                name, data = item.filename.lower(), package.read(item)
                if name.endswith(CALCULATION_ORDER):
                    continue
                if name == '[content_types].xml':
                    data = ORDER_TYPE.sub(b'', data)
                if name.endswith('.rels'):
                    data = clean_links(data)
                elif name in chunks:
                    data = clean_chunk(data, depth)
                elif name.endswith('.xml') and name.startswith('word/'):
                    data = without_updates(data)
                elif name.endswith('.xml') and name.startswith('xl/'):
                    data = quiet_sheets(name, data)
                copy.writestr(item.filename, data)
    except etree.XMLSyntaxError as error:
        raise UnsafeDocument('The file has a damaged part') from error


def quiet_sheets(name, data):
    if name.startswith('xl/externallinks/'):
        return DDE_LINK.sub(rb'\1="removed"', data)
    if name.startswith('xl/worksheets/'):
        return NETWORK_FORMULA.sub(b'', data)
    return REFRESH.sub(b'', data) if name.startswith(('xl/connections', 'xl/querytables/', 'xl/pivotcache/pivotcachedefinition')) else data


def check_old_sheets(path):
    with olefile.OleFileIO(path) as package:
        name = next((name for name in OLD_SHEETS if package.exists(name)), None)
        if not name:
            raise UnsafeDocument('The file has no sheets')
        data, at = package.openstream(name).read(64 * 1024), 0
    for _ in range(FIRST_RECORDS):
        if at + 4 > len(data):
            return
        kind, size = struct.unpack_from('<HH', data, at)
        if kind == PASSWORD_RECORD:
            raise PermissionError('The file is password protected')
        at += 4 + size


def clean_package_bytes(data, depth):
    target = io.BytesIO()
    clean_package(io.BytesIO(data), target, depth)
    return target.getvalue()


def text_pieces(document, table):
    start, size = struct.unpack_from('<II', document, CLX_OFFSET)
    clx, at = table[start:start + size], 0
    while at < len(clx) and clx[at] == 1:
        at += 3 + struct.unpack_from('<H', clx, at + 1)[0]
    if at >= len(clx) or clx[at] != 2:
        raise UnsafeDocument('The text of the file cannot be checked')
    length = struct.unpack_from('<I', clx, at + 1)[0]
    plan, count = clx[at + 5:at + 5 + length], (length - 4) // 12
    ends = struct.unpack_from(f'<{count + 1}I', plan)
    for number in range(count):
        place = struct.unpack_from('<I', plan, (count + 1) * 4 + number * 8 + 2)[0]
        narrow = bool(place & 0x40000000)
        place &= 0x3FFFFFFF
        yield place // 2 if narrow else place, 1 if narrow else 2, ends[number + 1] - ends[number]


def document_text(document, table):
    letters, places = [], []
    for start, width, count in text_pieces(document, table):
        data = document[start:start + count * width]
        text = data.decode('latin-1') if width == 1 else data[:len(data) // 2 * 2].decode('utf-16-le', 'surrogatepass')
        if len(text) != len(data) // width:
            text = ''.join(chr(value) for value in struct.unpack(f'<{len(data) // 2}H', data[:len(data) // 2 * 2]))
        letters.append(text)
        places.extend((start + index * width, width) for index in range(len(text)))
    return ''.join(letters), places


def field_codes(text):
    opened = []
    for index, letter in enumerate(text):
        if letter == FIELD_START:
            opened.append([])
        elif letter in (FIELD_SEPARATOR, FIELD_END) and opened:
            code = opened[-1]
            if code:
                yield code
            opened[-1] = None
            if letter == FIELD_END:
                opened.pop()
        elif opened and opened[-1] is not None:
            opened[-1].append(index)


def clean_fields(document, table):
    changed = bytearray(document)
    text, places = document_text(document, table)
    for code in field_codes(text):
        words = ''.join(text[index] for index in code)
        if words.strip().upper().startswith(KEPT_FIELDS):
            continue
        for match in re.finditer(r'://|\\\\(?=[\w.])', words):
            for index in code[match.start():match.end()]:
                place, width = places[index]
                changed[place:place + width] = b'_\0'[:width]
    return bytes(changed)


def quiet(data):
    for pattern, replacement in SCHEME_BYTES:
        data = pattern.sub(replacement, data)
    return data


def quiet_links(data, start, end, depth=0):
    pieces, at = [], start
    while at + RECORD_HEAD <= end:
        head, kind, size = struct.unpack_from('<HHI', data, at)
        stop = at + RECORD_HEAD + size
        if stop > end:
            break
        body = data[at + RECORD_HEAD:stop]
        if kind == TEXT_RECORD:
            body = quiet(body)
        elif head & 0xF == 0xF and kind != WEB_LINK and depth < 8:
            body = quiet_links(data, at + RECORD_HEAD, stop, depth + 1)
        pieces.append(data[at:at + RECORD_HEAD] + body)
        at = stop
    return b''.join(pieces) + data[at:end]


def clean_slides(path):
    with olefile.OleFileIO(path, write_mode=True) as package:
        if not package.exists(SLIDES):
            raise UnsafeDocument('The file has no slides')
        data = package.openstream(SLIDES).read()
        pieces, at = [], 0
        while at + RECORD_HEAD <= len(data):
            _head, kind, size = struct.unpack_from('<HHI', data, at)
            stop = at + RECORD_HEAD + size
            if stop > len(data):
                break
            if kind == DOCUMENT_RECORD:
                pieces.append(data[at:at + RECORD_HEAD] + quiet_objects(data, at + RECORD_HEAD, stop))
            else:
                pieces.append(data[at:stop])
            at = stop
        cleaned = b''.join(pieces) + data[at:]
        if cleaned != data:
            package.write_stream(SLIDES, cleaned)


def quiet_objects(data, start, end):
    pieces, at = [], start
    while at + RECORD_HEAD <= end:
        _head, kind, size = struct.unpack_from('<HHI', data, at)
        stop = at + RECORD_HEAD + size
        if stop > end:
            break
        body = data[at + RECORD_HEAD:stop]
        pieces.append(data[at:at + RECORD_HEAD] + (quiet_links(data, at + RECORD_HEAD, stop) if kind == OBJECT_LIST else body))
        at = stop
    return b''.join(pieces) + data[at:end]


def clean_streams(path):
    with olefile.OleFileIO(path, write_mode=True) as package:
        if not package.exists('WordDocument'):
            raise UnsafeDocument('The file has no text')
        document = package.openstream('WordDocument').read()
        flags = struct.unpack_from('<H', document, FLAGS_OFFSET)[0]
        if flags & ENCRYPTED:
            raise PermissionError('The file is password protected')
        table = package.openstream('1Table' if flags & SECOND_TABLE else '0Table').read()
        package.write_stream('WordDocument', clean_fields(document, table))
        for name in package.listdir(streams=True, storages=False):
            if name == ['WordDocument']:
                continue
            data = package.openstream(name).read()
            cleaned = quiet(data)
            if cleaned != data:
                package.write_stream(name, cleaned)
