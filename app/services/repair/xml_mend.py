import re
from dataclasses import dataclass, field

from lxml import etree

from . import limits

TOKEN = re.compile(rb'<(/?)([A-Za-z_][\w:.-]*)((?:\s+[\w:.-]+\s*=\s*(?:"[^"<]*"|\'[^\'<]*\'))*)\s*(/?)>|<\?[^>]*\?>|<!--.*?-->|<![^>]*>', re.S)
FORBIDDEN = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')
BARE_AND = re.compile(r'&(?!(?:amp|lt|gt|quot|apos|#\d{1,7}|#x[0-9a-fA-F]{1,6});)')
UNFINISHED = re.compile(rb'(?:<[^<>]*|&#?\w{0,8})$')
ATTRIBUTE = re.compile(rb'\s+([\w:.-]+)\s*=\s*("[^"<]*"|\'[^\'<]*\')')
DECLARED = re.compile(rb'<!DOCTYPE|<!ENTITY', re.I)

BLOCK_PLACES = {b'w:body', b'w:tc', b'w:txbxContent', b'w:sdtContent', b'w:hdr', b'w:ftr', b'w:footnote', b'w:endnote', b'w:comment', b'w:ins', b'w:del', b'w:moveTo', b'w:moveFrom', b'w:customXml', b'w:docPartBody'}
RUN_PLACES = {b'w:p', b'w:hyperlink', b'w:ins', b'w:del', b'w:moveTo', b'w:moveFrom', b'w:smartTag', b'w:customXml', b'w:sdtContent', b'w:fldSimple', b'w:dir', b'w:bdo', b'w:rt', b'w:rubyBase'}
SHAPE_PLACES = {b'p:spTree', b'p:grpSp', b'mc:Choice', b'mc:Fallback'}
PLACES = {
    b'w:p': BLOCK_PLACES, b'w:tbl': BLOCK_PLACES, b'w:r': RUN_PLACES, b'w:t': {b'w:r'},
    b'w:tr': {b'w:tbl', b'w:sdtContent', b'w:customXml', b'w:ins', b'w:del'}, b'w:tc': {b'w:tr', b'w:sdtContent', b'w:customXml'}, b'w:sectPr': {b'w:body', b'w:pPr'},
    b'p:sp': SHAPE_PLACES, b'p:pic': SHAPE_PLACES, b'p:graphicFrame': SHAPE_PLACES, b'p:cxnSp': SHAPE_PLACES, b'p:grpSp': SHAPE_PLACES,
    b'a:p': {b'p:txBody', b'a:txBody', b'a:lstStyle'}, b'a:r': {b'a:p'}, b'a:t': {b'a:r', b'a:fld'}, b'a:tr': {b'a:tbl'}, b'a:tc': {b'a:tr'},
    b'row': {b'sheetData'}, b'c': {b'row'}, b'v': {b'c'}, b'si': {b'sst'}, b't': {b'si', b'r', b'is', b'rPh'}, b'r': {b'si', b'is'},
}
OPENED = {b'w:r': b'w:p', b'w:t': b'w:r', b'a:r': b'a:p', b'a:t': b'a:r', b'c': b'row'}
TEXT_ONLY = {b'w': {b'w:t', b'w:delText', b'w:instrText', b'w:delInstrText'}, b'a': {b'a:t'}, b'p': {b'p:text'}}
COMMON = {*PLACES, *(name for names in PLACES.values() for name in names), *(name for names in TEXT_ONLY.values() for name in names), b'w:pPr', b'w:rPr', b'w:tcPr', b'w:tblPr', b'w:tblGrid', b'w:gridCol', b'w:br', b'w:tab', b'f', b'is', b't'}
OFFICE_SPACES = b'http://schemas.openxmlformats.org/'
SPACES = {
    b'w': OFFICE_SPACES + b'wordprocessingml/2006/main', b'p': OFFICE_SPACES + b'presentationml/2006/main', b'a': OFFICE_SPACES + b'drawingml/2006/main',
    b'r': OFFICE_SPACES + b'officeDocument/2006/relationships', b'pic': OFFICE_SPACES + b'drawingml/2006/picture',
    b'wp': OFFICE_SPACES + b'drawingml/2006/wordprocessingDrawing', b'c': OFFICE_SPACES + b'drawingml/2006/chart',
}
BARE_PLACES = {b'worksheet', b'sheetData', b'row', b'c', b'sst', b'si', b'workbook', b'sheets', b'Types', b'Relationships'}


@dataclass
class Mended:
    root: object = None
    fixes: int = 0
    first: int | None = None
    tail: list = field(default_factory=list)


def plain(raw):
    text = FORBIDDEN.sub('', raw.decode('utf-8', 'replace'))
    return BARE_AND.sub('&amp;', text).replace('<', '&lt;').encode('utf-8')


def holds_text(name):
    prefix = name.partition(b':')[0]
    return name in TEXT_ONLY[prefix] if prefix in TEXT_ONLY and b':' in name else name not in BARE_PLACES


class Mender:
    def __init__(self, garbled=False):
        self.root = b''
        self.garbled, self.seen = garbled, set(COMMON)
        self.made, self.open, self.fixes, self.begun = [], [], 0, False
        self.place, self.first = 0, None
        self.spaces, self.scopes = dict(SPACES), {b'xml': 0, b'xmlns': 0}

    def fixed(self):
        self.fixes += 1
        if self.first is None:
            self.first = self.place

    def leave(self):
        name = self.open.pop()
        self.scopes = {prefix: depth for prefix, depth in self.scopes.items() if depth <= len(self.open)}
        return name

    def close_until(self, wanted):
        while self.open and not wanted(self.open[-1]):
            self.made.append(b'</' + self.leave() + b'>')
            self.fixed()

    def make_place(self, name):
        places = PLACES.get(name)
        if not places or not self.open or self.open[-1] in places:
            return
        if any(item in places for item in self.open):
            self.close_until(places.__contains__)
        elif name in OPENED:
            self.make_place(OPENED[name])
            self.made.append(b'<' + OPENED[name] + b'>')
            self.open.append(OPENED[name])
            self.fixed()

    def text(self, gap):
        if not gap.strip():
            if gap and self.open:
                self.made.append(gap)
            return
        clean = plain(gap)
        if self.open and holds_text(self.open[-1]):
            self.made.append(clean)
            if clean != gap:
                self.fixed()
        else:
            self.fixed()

    def close(self, name, token):
        if name in self.open:
            self.close_until(name.__eq__)
            self.leave()
            self.made.append(token)
        else:
            self.fixed()

    def known(self, name, own):
        prefix, _colon, local = name.rpartition(b':')
        return b':' not in prefix and (not prefix or prefix in self.scopes or prefix in own or prefix in self.spaces) and local[:1] not in b'-.0123456789'

    def trusted(self, name):
        if self.first is None:
            self.seen.add(name)
        if self.made and b':' in self.root and b':' not in name and not name.startswith(b'@'):
            return not self.garbled
        return not self.garbled or name in self.seen or name.startswith((b'@r', b'@xml')) and len(name) < 6

    def tidy(self, name, token, single):
        attributes = ATTRIBUTE.findall(token)
        own = {key[6:]: value[1:-1] for key, value in attributes if key.startswith(b'xmlns:')}
        if not self.known(name, own) or not self.trusted(name):
            return None
        kept = {}
        for key, value in attributes:
            if self.known(key, own) and self.trusted(b'@' + key):
                kept.setdefault(key, plain(value))
        same = len(kept) == len(attributes) and all(kept[key] == value for key, value in attributes)
        self.make_place(name)
        if self.first is None and same:
            self.spaces.update(own)
        for prefix in {key.rpartition(b':')[0] for key in (name, *kept)} - {b''} - own.keys() - self.scopes.keys():
            own[prefix] = self.spaces[prefix]
            kept[b'xmlns:' + prefix] = b'"' + self.spaces[prefix] + b'"'
            same = False
        if not single:
            self.scopes.update({prefix: len(self.open) + 1 for prefix in own if prefix not in self.scopes})
        if same:
            return token
        self.fixed()
        return b'<' + name + b''.join(b' %s=%s' % item for item in kept.items()) + (b'/>' if single else b'>')

    def start(self, name, token, single):
        token = None if self.begun and not self.open or len(self.open) >= limits.MAX_DEPTH else self.tidy(name, token, single)
        if token is None:
            self.fixed()
            return
        self.root = self.root or name
        self.begun = True
        self.made.append(token)
        if not single:
            self.open.append(name)


def mended(data, unfinished=False, garbled=False):
    if unfinished:
        data = UNFINISHED.sub(b'', data)
    mender, place = Mender(garbled), 0
    for match in TOKEN.finditer(data):
        mender.place = place
        mender.text(data[place:match.start()])
        mender.place, place = match.start(), match.end()
        name = match[2]
        if name is None:
            if match[0].startswith(b'<!') or match[0].startswith(b'<?xml'):
                continue
            mender.made.append(match[0])
        elif match[1]:
            mender.close(name, match[0])
        else:
            mender.start(name, match[0], bool(match[4]))
    mender.place = place
    mender.text(data[place:])
    mender.place, tail = len(data), list(mender.open)
    mender.close_until(lambda _name: False)
    return b''.join(mender.made), Mended(fixes=mender.fixes, first=None if mender.first == len(data) else mender.first, tail=tail)


def parser(recover=False):
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=recover)


def strict(data):
    if DECLARED.search(data):
        return None
    try:
        return etree.fromstring(data, parser())
    except (etree.XMLSyntaxError, ValueError):
        return None


def rooted(data, unfinished=False, garbled=False):
    root = None if unfinished else strict(data)
    if root is not None:
        return Mended(root)
    fixed, result = mended(data, unfinished, garbled)
    result.root, result.fixes = strict(fixed), max(1, result.fixes)
    if result.root is None and fixed:
        try:
            result.root = etree.fromstring(fixed, parser(recover=True))
            result.root = strict(saved(result.root))
        except (etree.XMLSyntaxError, ValueError, TypeError):
            result.root = None
    return result


def saved(root):
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
