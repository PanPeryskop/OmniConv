import copy
import re
from collections import Counter

from lxml import etree

from .package import local
from .segments import make_segment
from .tagged import Coded, Pair, Single, Text, repair

A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
SILENT = ('lang', 'altLang', 'dirty', 'err', 'smtClean', 'smtId', 'noProof', 'kumimoji', 'bmk')
LINKS = ('hlinkClick', 'hlinkMouseOver')
FILLS = ('noFill', 'solidFill', 'gradFill', 'blipFill', 'pattFill', 'grpFill')
BEFORE_HIGHLIGHT = ('ln', *FILLS, 'effectLst', 'effectDag')
YELLOW = 'FFFF00'


def a(name):
    return f'{{{A}}}{name}'


def style_of(look):
    if look is None:
        return b''
    attributes = '|'.join(f'{name}={value}' for name, value in sorted(look.attrib.items()) if name not in SILENT)
    return b'' if not attributes and not len(look) else attributes.encode() + b''.join(etree.tostring(node, method='c14n', exclusive=True) for node in look)


def linked(look):
    return look is not None and any(local(node) in LINKS for node in look)


class DrawnParagraph:
    def __init__(self, node):
        self.node, self.end = node, [child for child in node if local(child) == 'endParaRPr']
        pieces = self.pieces()
        weight, looks = Counter(), {}
        for kind, value, look in pieces:
            if kind == 'text':
                weight[linked(look), style_of(look)] += len(value.strip())
                looks.setdefault((linked(look), style_of(look)), look)
        ranked = sorted(weight, key=lambda style: (style[0] and any(not other[0] and weight[other] for other in weight), -weight[style]))
        base = ranked[0] if ranked else None
        self.base = looks.get(base)
        nodes = []
        for kind, value, look in pieces:
            if kind == 'object':
                nodes.append(Single(value))
            elif (linked(look), style_of(look)) == base:
                nodes.append(Text(value))
            else:
                nodes.append(Pair(look, [Text(value)], linked(look)))
        self.coded = Coded(nodes)

    def pieces(self):
        found = []
        for child in self.node:
            name = local(child)
            if name in ('pPr', 'endParaRPr', ''):
                continue
            look, text = child.find(a('rPr')), child.find(a('t'))
            if name != 'r':
                found.append(['object', copy.deepcopy(child), None])
                continue
            value = text.text if text is not None else None
            if not value:
                continue
            last = found[-1] if found and found[-1][0] == 'text' else None
            if last and (style_of(look) == style_of(last[2]) or not value.strip() and not linked(last[2])):
                last[1] += value
            elif last and not last[1].strip() and not linked(look):
                last[1], last[2] = last[1] + value, look
            else:
                found.append(['text', value, look])
        return found

    def put(self, text, language=None, marked=False):
        for child in list(self.node):
            if local(child) != 'pPr':
                self.node.remove(child)
        looks = [self.base]
        for kind, value in self.coded.events(text):
            if kind in ('text', 'literal'):
                self.node.append(self.run(value, looks[-1], language, marked))
            elif kind == 'single':
                self.node.append(value)
            elif kind == 'open':
                looks.append(value.payload)
            else:
                looks.pop()
        self.node.extend(self.end)

    @staticmethod
    def run(value, look, language, marked):
        run = etree.Element(a('r'))
        look = etree.Element(a('rPr')) if look is None else copy.deepcopy(look)
        look.attrib.pop('err', None)
        if language:
            look.set('lang', language)
        if marked:
            for old in [node for node in look if local(node) in ('highlight', *FILLS)]:
                look.remove(old)
            fill = etree.Element(a('solidFill'))
            etree.SubElement(fill, a('srgbClr')).set('val', '000000')
            look.insert(1 if len(look) and local(look[0]) == 'ln' else 0, fill)
            highlight = etree.Element(a('highlight'))
            etree.SubElement(highlight, a('srgbClr')).set('val', YELLOW)
            look.insert(max((at + 1 for at, node in enumerate(look) if local(node) in BEFORE_HIGHLIGHT), default=0), highlight)
        run.append(look)
        etree.SubElement(run, a('t')).text = value
        return run


def lettered(coded):
    return any(letter.isalpha() for letter in re.sub(r'<[^>]*>', '', coded.source))


def paragraphs(root, skipped=None):
    for position, node in enumerate(root.iter(a('p'))):
        if skipped and skipped(node):
            continue
        yield position, node


def read(root, part, start=0, skipped=None, **values):
    found = []
    for position, node in paragraphs(root, skipped):
        coded = DrawnParagraph(node).coded
        if lettered(coded):
            kind = 'cell' if any(True for _ in node.iterancestors(a('tc'))) else values.get('kind', 'text')
            found.append(make_segment(part, position, coded, **{**values, 'kind': kind, 'number': start + len(found) + 1}))
    return found


def write(root, part, wanted, language=None, skipped=None):
    done = []
    for position, node in list(paragraphs(root, skipped)):
        paragraph = DrawnParagraph(node)
        segment = wanted.get(make_segment(part, position, paragraph.coded).key)
        if segment is not None:
            paragraph.put(repair(segment.source, segment.target, segment.kept), language, segment.marked)
            done.append(node)
    return done
