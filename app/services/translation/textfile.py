import codecs
import re
from dataclasses import dataclass

from ...utils.exceptions import CodedError
from .segments import make_segment
from .tagged import Coded, Pair, Text, repair

MAX_FILE = 20 * 1024 ** 2
MARKS = ((codecs.BOM_UTF8, 'utf-8'), (codecs.BOM_UTF16_LE, 'utf-16-le'), (codecs.BOM_UTF16_BE, 'utf-16-be'))
SPACES = re.compile(r'[ \t\r\n\f]+')


@dataclass
class Source:
    text: str
    encoding: str = 'utf-8'
    mark: bytes = b''

    def encoded(self, text, errors='strict'):
        return self.mark + text.encode(self.encoding, errors)


@dataclass
class Piece:
    start: int
    end: int
    coded: Coded
    kind: str = 'text'
    write: object = None
    marked: bool = True
    limit: int = None


def decoded(data, declared=None, fallback='cp1250'):
    for mark, encoding in MARKS:
        if data.startswith(mark):
            return Source(data[len(mark):].decode(encoding, 'replace'), encoding, mark)
    for encoding in filter(None, (declared, 'utf-8')):
        try:
            return Source(data.decode(encoding), encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    try:
        return Source(data.decode(fallback), fallback)
    except UnicodeDecodeError:
        return Source(data.decode('latin-1'), 'latin-1')


def read(path, declared=None, fallback='cp1250'):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise CodedError('err_document_too_large', 'The file is too large')
    return decoded(data, declared and declared(data), fallback)


def lettered(coded):
    return any(letter.isalpha() for letter in re.sub(r'<[^>]*>', '', coded.source))


def segments_of(part, pieces, start=0, place=''):
    found = []
    for position, piece in enumerate(pieces):
        if lettered(piece.coded):
            found.append(make_segment(part, position, piece.coded, kind=piece.kind, limit=piece.limit, number=start + len(found) + 1, place=place))
    return found


def replaced(text, part, pieces, wanted):
    out, at = [], 0
    for position, piece in enumerate(pieces):
        segment = wanted.get(make_segment(part, position, piece.coded).key)
        if segment is None or piece.start < at:
            continue
        out += [text[at:piece.start], piece.write(piece.coded, repair(segment.source, segment.target, segment.kept), segment.marked and piece.marked)]
        at = piece.end
    return ''.join([*out, text[at:]])


def merged(nodes):
    found = []
    for node in nodes:
        if isinstance(node, Pair):
            node.children = merged(node.children)
        if isinstance(node, Text) and found and isinstance(found[-1], Text):
            found[-1].value += node.value
        elif not isinstance(node, Text) or node.value:
            found.append(node)
    return found


def spaced(nodes, last=' '):
    for node in nodes:
        if isinstance(node, Text):
            node.value = SPACES.sub(' ', node.value)
            if last == ' ' and node.value.startswith(' '):
                node.value = node.value[1:]
            last = node.value[-1:] or last
        elif isinstance(node, Pair):
            last = spaced(node.children, last)
        else:
            last = ''
    return last
