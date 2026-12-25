import copy

from lxml import etree

from .drawing import a
from .package import local

POINT = 12700
SMALLEST = 12
LEAST = 0.7
STEP = 0.05
LETTER = 0.5
WIDE = 0.62
SLACK = 1.05
AUTOFIT = ('noAutofit', 'normAutofit', 'spAutoFit')
BODIES = {'title': 'titleStyle', 'ctrTitle': 'titleStyle', 'body': 'bodyStyle', 'subTitle': 'bodyStyle', 'obj': 'bodyStyle', None: 'otherStyle'}
SAME = {'ctrTitle': 'title', 'subTitle': 'body', 'obj': 'body'}


def child(node, *names):
    for name in names:
        node = next((item for item in node if local(item) == name), None) if node is not None else None
    return node


def number(node, name, default=None):
    try:
        return float(node.get(name)) if node is not None and node.get(name) is not None else default
    except ValueError:
        return default


def share(value, default=1.0):
    try:
        return default if value is None else float(value[:-1]) / 100 if value.endswith('%') else float(value) / 100000
    except ValueError:
        return default


def placeholder(shape):
    look = child(shape, 'nvSpPr', 'nvPr', 'ph')
    return None if look is None else (look.get('type', 'obj'), look.get('idx', '0'))


def words(node):
    return ''.join('\n' if local(item) == 'br' else item.text or '' for item in node.iter() if local(item) in ('t', 'br'))


def width_of(text, size):
    return sum(WIDE if letter.isupper() or ord(letter) > 0x2e80 else LETTER for letter in text) * size


def lines_in(text, size, width):
    count = 0
    for line in text.split('\n'):
        count += 1
        used = 0
        for word in line.split(' '):
            wide = width_of(word, size)
            if used and used + wide > width:
                count, used = count + 1, 0
            used += wide + LETTER * size / 2
    return count


class Sheet:
    def __init__(self, roots, size):
        self.roots, self.size = roots, size

    def places(self, shape):
        found, mark = [shape], placeholder(shape)
        if mark is None:
            return found
        for root in self.roots[1:]:
            shapes = [(placeholder(node), node) for node in root.iter() if local(node) == 'sp' and placeholder(node)]
            match = next((node for (_kind, index), node in shapes if index == mark[1] and index != '0'), None)
            if match is None:
                kinds = (mark[0], SAME.get(mark[0], mark[0]))
                match = next((node for (kind, _index), node in shapes if kind in kinds or SAME.get(kind) in kinds), None)
            if match is not None:
                found.append(match)
                mark = (placeholder(match)[0], mark[1])
        return found

    def box(self, shape):
        for place in self.places(shape):
            frame = child(place, 'spPr', 'xfrm')
            size, start = child(frame, 'ext') if frame is not None else None, child(frame, 'off') if frame is not None else None
            if size is None:
                continue
            wide, high = number(size, 'cx', 0), number(size, 'cy', 0)
            for group in place.iterancestors():
                outer = child(group, 'grpSpPr', 'xfrm') if local(group) == 'grpSp' else None
                inside, outside = (child(outer, name) if outer is not None else None for name in ('chExt', 'ext'))
                if inside is not None and outside is not None:
                    wide *= number(outside, 'cx', 1) / (number(inside, 'cx', 1) or 1)
                    high *= number(outside, 'cy', 1) / (number(inside, 'cy', 1) or 1)
            return wide / POINT, high / POINT, number(start, 'x', 0) / POINT if start is not None else 0
        return None

    def attribute(self, shape, name, default):
        for place in self.places(shape):
            body = child(place, 'txBody', 'bodyPr')
            if body is not None and body.get(name) is not None:
                return body.get(name)
        return default

    def size_of(self, shape, paragraph):
        look = child(paragraph, 'pPr')
        level = int(number(look, 'lvl', 0) or 0) + 1
        for run in paragraph.iter(a('rPr')):
            if run.get('sz'):
                return number(run, 'sz', 1800) / 100
        given = child(look, 'defRPr') if look is not None else None
        styles = [given, *(child(place, 'txBody', 'lstStyle', f'lvl{level}pPr', 'defRPr') for place in self.places(shape))]
        mark = placeholder(shape)
        if self.roots:
            styles.append(child(self.roots[-1], 'txStyles', BODIES.get(mark[0], 'otherStyle') if mark else 'otherStyle', f'lvl{level}pPr', 'defRPr'))
        return next((number(style, 'sz') / 100 for style in styles if style is not None and number(style, 'sz')), 18)


class Box:
    def __init__(self, sheet, shape):
        self.sheet, self.shape, self.body = sheet, shape, child(shape, 'txBody')
        look = child(self.body, 'bodyPr')
        auto = child(look, 'normAutofit') if look is not None else None
        self.scale = share(auto.get('fontScale') if auto is not None else None)
        self.tight = 1 - share(auto.get('lnSpcReduction') if auto is not None else None, 0.0)
        self.before = self.measure()

    def measure(self):
        return [(words(node), self.sheet.size_of(self.shape, node)) for node in child(self.shape, 'txBody') if local(node) == 'p']

    def height(self, rows, scale, width):
        return sum(lines_in(text, size * scale, width) * size * scale * 1.2 * self.tight for text, size in rows)

    def fit(self):
        box = self.sheet.box(self.shape)
        if not box or not box[0]:
            return True
        after, inset = self.measure(), [float(self.sheet.attribute(self.shape, name, default)) / POINT for name, default in (('lIns', 91440), ('rIns', 91440), ('tIns', 45720), ('bIns', 45720))]
        wide, high = box[:2]
        if self.sheet.attribute(self.shape, 'vert', 'horz') not in ('horz',):
            wide, high = high, wide
        width, height = max(wide - inset[0] - inset[1], 1), max(high - inset[2] - inset[3], 1)
        if self.sheet.attribute(self.shape, 'wrap', 'square') == 'none':
            width = max(width, self.sheet.size[0] / POINT - box[2])
        allowed = max(height, self.height(self.before, self.scale, width)) * SLACK
        if self.height(after, self.scale, width) <= allowed:
            return True
        smallest = min((size for text, size in after if text.strip()), default=SMALLEST)
        least = min(self.scale, max(LEAST, SMALLEST / smallest))
        scale = self.scale
        while scale > least and self.height(after, scale, width) > allowed:
            scale = max(least, scale - STEP)
        self.shrink(scale)
        return self.height(after, scale, width) <= allowed

    def shrink(self, scale):
        if scale >= self.scale:
            return
        look = child(self.body, 'bodyPr')
        if look is None:
            look = etree.Element(a('bodyPr'))
            self.body.insert(0, look)
        old = child(look, 'normAutofit')
        made = copy.deepcopy(old) if old is not None else etree.Element(a('normAutofit'))
        made.set('fontScale', str(round(scale * 100000)))
        for node in list(look):
            if local(node) in AUTOFIT:
                look.remove(node)
        look.insert(1 if len(look) and local(look[0]) == 'prstTxWarp' else 0, made)


class Table:
    def __init__(self, sheet, frame, table):
        self.sheet, self.frame, self.table = sheet, frame, table
        self.before = self.height(1)

    def height(self, scale):
        columns = [number(node, 'w', 0) / POINT for node in child(self.table, 'tblGrid') if local(node) == 'gridCol']
        total = 0
        for row in self.table.findall(a('tr')):
            tall, at = number(row, 'h', 0) / POINT, 0
            for cell in row.findall(a('tc')):
                span = int(number(cell, 'gridSpan', 1))
                width, at = max(sum(columns[at:at + span]) - 14.4, 1), at + 1
                rows = [(words(node), self.sheet.size_of(self.frame, node) * scale) for node in cell.iter(a('p'))]
                if number(cell, 'rowSpan', 1) == 1:
                    tall = max(tall, sum(lines_in(text, size, width) * size * 1.2 for text, size in rows) + 7.2)
            total += tall
        return total

    def fit(self):
        start = child(self.frame, 'xfrm', 'off')
        room = max(self.sheet.size[1] / POINT - (number(start, 'y', 0) / POINT if start is not None else 0), self.before) * SLACK
        if self.height(1) <= room:
            return True
        sizes = [self.sheet.size_of(self.frame, node) for node in self.table.iter(a('p')) if words(node).strip()]
        least, scale = min(1, max(LEAST, SMALLEST / min(sizes, default=SMALLEST))), 1
        while scale > least and self.height(scale) > room:
            scale = max(least, scale - STEP)
        fits = self.height(scale) <= room
        if scale < 1:
            for paragraph in self.table.iter(a('p')):
                size = self.sheet.size_of(self.frame, paragraph)
                for run in paragraph.findall(a('r')):
                    look = child(run, 'rPr')
                    if look is None:
                        look = etree.Element(a('rPr'))
                        run.insert(0, look)
                    look.set('sz', str(round((number(look, 'sz') or size * 100) * scale)))
        return fits


def boxes(root, sheet):
    for node in root.iter():
        name = local(node)
        if name == 'sp' and child(node, 'txBody') is not None:
            yield Box(sheet, node)
        elif name == 'graphicFrame':
            table = child(node, 'graphic', 'graphicData', 'tbl')
            if table is not None and child(table, 'tblGrid') is not None:
                yield Table(sheet, node, table)
