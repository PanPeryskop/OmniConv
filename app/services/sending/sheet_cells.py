import re
from html import unescape

from lxml import etree

from ...utils.exceptions import CodedError
from ..translation.package import DOCTYPE, parse, written

DATA_RE = re.compile(rb'<(?:\w+:)?sheetData\b[^>]*?(?:/>|>)')
DATA_END_RE = re.compile(rb'</(?:\w+:)?sheetData\s*>')
ROW_RE = re.compile(rb'<((?:\w+:)?row)\b((?:[^>"\']|"[^"]*"|\'[^\']*\')*?)(?:/>|>(.*?)</\1\s*>)', re.S)
CELL_RE = re.compile(rb'<((?:\w+:)?c)(\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*?)?(?:/>|>(.*?)</\1\s*>)', re.S)
FORMULA_RE = re.compile(rb'<((?:\w+:)?f)\b([^>]*?)(?:/>|>(.*?)</\1\s*>)', re.S)
VALUE_RE = re.compile(rb'<((?:\w+:)?v)\b[^>]*>(.*?)</\1\s*>', re.S)
STRING_RE = re.compile(rb'<((?:\w+:)?si)\b[^>]*?(?:/>|>(.*?)</\1\s*>)', re.S)
TEXT_RE = re.compile(rb'<((?:\w+:)?t)\b[^>]*?>(.*?)</\1\s*>', re.S)
PHONETIC_RE = re.compile(rb'<((?:\w+:)?rPh)\b.*?</\1\s*>', re.S)
HIDDEN_RE = re.compile(rb'\bhidden\s*=\s*["\'](?:1|true)["\']')
SPLIT_RE = re.compile(r'([A-Z]+)(\d+)')
ODD = (b'<!--', b'<![CDATA[', b'<?')


def attribute(data, name):
    found = re.search(rb'(?:^|\s)' + name + rb'\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', data or b'')
    return (found[1] if found[1] is not None else found[2]).decode('utf-8', 'replace') if found else None


def column_number(letters):
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def column_name(number):
    name = ''
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


def plain(data):
    return unescape(data.decode('utf-8', 'replace'))


def string_text(body):
    if not body:
        return ''
    return plain(b''.join(match[2] for match in TEXT_RE.finditer(PHONETIC_RE.sub(b'', body) if b'rPh' in body else body)))


class Strings:
    def __init__(self, data):
        if DOCTYPE.search(data) or any(sign in data[200:] for sign in ODD):
            raise CodedError('err_office_unsafe', 'The file has a part that cannot be read safely')
        self.data = data
        self.items = [match.span() for match in STRING_RE.finditer(data)]

    def text(self, number):
        if not 0 <= number < len(self.items):
            return ''
        match = STRING_RE.match(self.data, *self.items[number])
        return string_text(match[2])

    def without(self, numbers):
        pieces, at = [], 0
        for number in sorted(numbers):
            start, end = self.items[number]
            pieces += [self.data[at:start], b'<si><t/></si>' if self.data[start:start + 3] == b'<si' else b'<x:si><x:t/></x:si>']
            at = end
        return b''.join([*pieces, self.data[at:]])


class Sheet:
    def __init__(self, data):
        if DOCTYPE.search(data[:4096]):
            raise CodedError('err_office_unsafe', 'The file has a part that cannot be read safely')
        start = DATA_RE.search(data)
        end = DATA_END_RE.search(data, start.end()) if start and not start[0].endswith(b'/>') else None
        self.body, self.begin, self.end = data, 0, 0
        if start and end:
            self.begin, self.end = start.end(), end.start()
            mark = start[0][:-1].rstrip() + b'/>'
            self.tree = parse(data[:start.start()] + mark + data[end.end():])
            if any(data.find(sign, self.begin, self.end) >= 0 for sign in ODD):
                root = etree.fromstring(data[start.start():end.end()].replace(start[0], self.opened(data, start), 1), etree.XMLParser(resolve_entities=False, no_network=True, strip_cdata=True, remove_comments=True, remove_pis=True))
                self.body = etree.tostring(root)
                self.begin, self.end = DATA_RE.search(self.body).end(), self.body.rfind(b'</')
        else:
            self.tree = parse(data)
        self.pieces = None

    @staticmethod
    def opened(data, start):
        spaces = b' '.join(re.findall(rb'xmlns(?::\w+)?\s*=\s*(?:"[^"]*"|\'[^\']*\')', data[:start.start()]))
        return start[0][:-1] + b' ' + spaces + b'>'

    def rows(self):
        number = 0
        for match in ROW_RE.finditer(self.body, self.begin, self.end):
            given = attribute(match[2], b'r')
            number = int(given) if given else number + 1
            yield number, match

    @staticmethod
    def cells(row):
        column = 0
        for match in CELL_RE.finditer(row or b''):
            place = SPLIT_RE.fullmatch((attribute(match[2], b'r') or '').replace('$', ''))
            column = column_number(place[1]) if place else column + 1
            yield column, match

    def hidden_columns(self):
        found = set()
        for node in self.tree.iter('{*}col'):
            if (node.get('hidden') or '').lower() in ('1', 'true'):
                found.update(range(int(node.get('min')), min(int(node.get('max')), 16384) + 1))
        return found

    def rebuilt(self):
        whole = written(self.tree)
        if self.pieces is None and not self.begin:
            return whole
        place = DATA_RE.search(whole)
        name = place[0][1:].split(b'/')[0].split(b'>')[0].split()[0]
        inside = self.pieces if self.pieces is not None else [self.body[self.begin:self.end]]
        end = place.end() if place[0].endswith(b'/>') else DATA_END_RE.search(whole, place.end()).end()
        return b''.join([whole[:place.start()], b'<', name, b'>', *inside, b'</', name, b'>', whole[end:]])
