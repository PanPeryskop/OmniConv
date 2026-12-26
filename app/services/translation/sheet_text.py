import copy
import re

from lxml import etree

from .drawing import add_text, coded_of
from .package import SPACE, local

S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
ESCAPED = re.compile(r'(_x[0-9A-Fa-f]{4}_)')
CELL = re.compile(r'\$?([A-Z]{1,3})\$?(\d+)')
CODE = re.compile(r'(&"[^"]*"|&K[0-9A-Fa-f]{6}|&K\d\d[+-]\d{3}|&\d+|&[A-Za-z]|&&)')
SECTION = re.compile(r'(&[LCR])')
STRING = re.compile(r'"((?:[^"]|"")*)"')
SEARCHED = re.compile(r'\b(?:SEARCH|FIND|SEARCHB|FINDB)\(\s*"((?:[^"]|"")*)"', re.I)
COLUMN = re.compile(r'\[@?\[?((?:[^\[\]\']|\'.)+)\]')
YELLOW = 'FFFFFF00'
BLACK = 'FF000000'


def q(name):
    return f'{{{S}}}{name}'


def column_number(letters):
    value = 0
    for letter in letters:
        value = value * 26 + ord(letter) - 64
    return value


def area(reference):
    found = [(int(row), column_number(column)) for column, row in CELL.findall((reference or '').upper())]
    return (*found[0], *found[-1]) if found else None


class SheetText:
    def __init__(self, node):
        self.node = node
        pieces = []
        for child in node:
            text = child if local(child) == 't' else child.find(q('t')) if local(child) == 'r' else None
            for number, piece in enumerate(ESCAPED.split(text.text or '') if text is not None else ()):
                if number % 2:
                    pieces.append(['object', piece, None])
                elif piece:
                    add_text(pieces, piece, child.find(q('rPr')) if local(child) == 'r' else None)
        self.coded, self.base = coded_of(pieces)

    def put(self, text):
        runs, looks = [], [self.base]
        for kind, value in self.coded.events(text):
            if kind == 'open':
                looks.append(value.payload)
            elif kind == 'close':
                looks.pop()
            elif runs and runs[-1][1] is looks[-1]:
                runs[-1][0] += value
            else:
                runs.append([value, looks[-1]])
        for child in list(self.node):
            self.node.remove(child)
        for value, look in runs:
            holder = self.node
            if len(runs) > 1 or look is not None:
                holder = etree.SubElement(self.node, q('r'))
                if look is not None:
                    holder.append(copy.deepcopy(look))
            made = etree.SubElement(holder, q('t'))
            made.text = value
            made.set(SPACE, 'preserve')


def text_of(node):
    return ''.join(item.text or '' for item in node.iter(q('t')) if local(item.getparent()) != 'rPh')


def pattern_of(text):
    return re.compile(''.join('.*' if letter == '*' else '.' if letter == '?' else re.escape(letter) for letter in text), re.S)


class Frozen:
    def __init__(self):
        self.exact, self.inside, self.patterns = set(), set(), []

    def add(self, text):
        text = text.strip().casefold()
        if not any(letter.isalpha() for letter in text):
            return
        self.exact.add(text)
        if '*' in text or '?' in text:
            self.patterns.append(pattern_of(text))

    def add_formula(self, formula):
        if not formula or '"' not in formula and '[' not in formula:
            return
        for text in STRING.findall(formula):
            self.add(text.replace('""', '"'))
        for text in SEARCHED.findall(formula):
            self.add_inside(text.replace('""', '"'))
        for name in COLUMN.findall(formula):
            self.add(re.sub(r"'(.)", r'\1', name))

    def add_inside(self, text):
        if any(letter.isalpha() for letter in text):
            self.inside.add(text.strip().casefold())

    def __contains__(self, text):
        text = text.strip().casefold()
        return text in self.exact or any(piece in text for piece in self.inside) or any(pattern.fullmatch(text) for pattern in self.patterns)


class Styles:
    def __init__(self, root):
        self.root, self.made, self.yellow = root, {}, None
        self.formats, self.fonts, self.fills = (root.find(q(name)) for name in ('cellXfs', 'fonts', 'fills'))

    def look(self, number):
        try:
            return self.formats[int(number or 0)]
        except (IndexError, ValueError, TypeError):
            return None

    def font(self, number):
        look = self.look(number)
        try:
            return self.fonts[int(look.get('fontId', 0))]
        except (IndexError, ValueError, TypeError, AttributeError):
            return None

    def size(self, number):
        font = self.font(number)
        size = font.find(q('sz')) if font is not None else None
        return float(size.get('val', 11)) if size is not None else 11

    def wraps(self, number):
        look = self.look(number)
        place = look.find(q('alignment')) if look is not None else None
        return place is not None and place.get('wrapText') in ('1', 'true')

    def changed(self, number, wrap=False, marked=False):
        key = (number or '0', wrap, marked)
        look = self.look(number)
        if look is None:
            return number
        if key not in self.made:
            made = copy.deepcopy(look)
            if wrap:
                place = made.find(q('alignment'))
                if place is None:
                    place = etree.Element(q('alignment'))
                    made.insert(0, place)
                place.set('wrapText', '1')
                made.set('applyAlignment', '1')
            if marked:
                made.set('fillId', self.fill())
                made.set('applyFill', '1')
                made.set('fontId', self.black(number) or made.get('fontId', '0'))
                made.set('applyFont', '1')
            self.made[key] = self.add(self.formats, made)
        return self.made[key]

    def fill(self):
        if self.yellow is None:
            fill = etree.Element(q('fill'))
            pattern = etree.SubElement(fill, q('patternFill'))
            pattern.set('patternType', 'solid')
            etree.SubElement(pattern, q('fgColor')).set('rgb', YELLOW)
            etree.SubElement(pattern, q('bgColor')).set('indexed', '64')
            self.yellow = self.add(self.fills, fill)
        return self.yellow

    def black(self, number):
        font = self.font(number)
        color = font.find(q('color')) if font is not None else None
        if color is None:
            return None
        font = copy.deepcopy(font)
        color = font.find(q('color'))
        color.attrib.clear()
        color.set('rgb', BLACK)
        return self.add(self.fonts, font)

    @staticmethod
    def add(holder, node):
        holder.append(node)
        holder.set('count', str(len(holder)))
        return str(len(holder) - 1)
