import re
import zipfile

from lxml import etree

from app.services.translation import word_changes
from app.services.translation.tagged import TAG
from app.services.translation.word_parts import q, style_of

PARTS = re.compile(r'word/(document|header\d*|footer\d*|footnotes|comments)\.xml$')
OBJECTS = (
    'footnoteReference', 'drawing', 'fldChar', 'tab', 'bookmarkStart', 'bookmarkEnd', 'commentRangeStart', 'commentRangeEnd', 'commentReference', 'instrText', 'sdt', 'pict',
    'hyperlink', 'fldSimple', 'footnoteRef', 'annotationRef',
)


def upper(text):
    return ''.join(piece if piece.startswith('<') else piece.upper() for piece in re.split(r'(<[^>]*>)', text))


def longer(text):
    return upper(text) + ' lorem' * (len(text) // 15)


def moved(text):
    if re.search(r'<\d+>[^<]*<\d+>', text):
        return text
    return ' '.join(reversed(re.findall(r'(?:<\d+>[^<]*</\d+>|<\d+/>|[^\s<]+)', text)))


def lost(text):
    return TAG.sub('', upper(text))


def broken(text):
    return re.sub(r'</\d+>', '', upper(text), count=1) + '<99>'


def letters(path):
    found = {}
    with zipfile.ZipFile(path) as package:
        for name in filter(PARTS.search, package.namelist()):
            root = etree.fromstring(package.read(name))
            word_changes.settle(root)
            for number, paragraph in enumerate(root.iter(q('p'))):
                row = []
                for node in paragraph.iter(q('t')):
                    link = next((owner.get(q('anchor')) or sorted(owner.attrib.values())[0] for owner in node.iterancestors(q('hyperlink'))), None)
                    row += [(letter, style_of(node.getparent().find(q('rPr'))), link) for letter in node.text or '']
                found[name, number] = row
    return found


def objects(path):
    found = []
    with zipfile.ZipFile(path) as package:
        for name in filter(PARTS.search, package.namelist()):
            root = etree.fromstring(package.read(name))
            word_changes.settle(root)
            found += [(name, etree.QName(node).localname, node.get(q('id')) or node.get(q('fldCharType')) or node.text) for node in root.iter(*map(q, OBJECTS))]
    return sorted(found, key=str)
