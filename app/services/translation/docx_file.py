import copy
import re

from lxml import etree

from . import word_changes
from .package import Package, local
from .segments import Content, make_segment, translations
from .tagged import repair
from .word_parts import W, Paragraph, q

BODY = ('document.main+xml', 'document.macroEnabled.main+xml', 'template.main+xml', 'template.macroEnabledTemplate.main+xml')
OTHER = ('.header+xml', '.footer+xml', '.footnotes+xml', '.endnotes+xml')
COMMENTS = '.comments+xml'
STYLES = '.styles+xml'
NUMBERING = '.numbering+xml'
PICTURES = ('drawingml.chart+xml', 'drawingml.diagramData+xml')
DRAWING = 'http://schemas.openxmlformats.org/drawingml/2006/main'
COPY = 'Translation'
UPDATED = re.compile(r'\s*(?:TOC|REF|INDEX)\b', re.I)
TABLE = (
    f'<w:tbl xmlns:w="{W}"><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="0" w:type="dxa"/>'
    '<w:right w:w="200" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid><w:gridCol w:w="4680"/><w:gridCol w:w="4680"/></w:tblGrid></w:tbl>'
)
KINDS = {'.header+xml': 'header', '.footer+xml': 'footer', '.footnotes+xml': 'note', '.endnotes+xml': 'note', COMMENTS: 'comment'}


def settled(options):
    return {'changes': 'accept', 'comments': True, 'form': 'same', **(options or {})}


def text_parts(package, options):
    return package.parts(*BODY, *OTHER, *([COMMENTS] if options['comments'] else []))


def referred(root):
    text = ' '.join([*(node.text or '' for node in root.iter(q('instrText'))), *(node.get(q('instr')) or '' for node in root.iter(q('fldSimple')))])
    return frozenset(re.findall(r'\b(?:REF|PAGEREF|NOTEREF)\s+"?([^\s"\\]+)', text))


def outline_styles(package):
    names = package.parts(STYLES)
    styles = {node.get(q('styleId')): node for node in package.root(names[0]).iter(q('style'))} if names else {}
    found = set()
    for name, node in styles.items():
        level, seen = node, set()
        while level is not None and level.get(q('styleId')) not in seen:
            seen.add(level.get(q('styleId')))
            title = level.find(q('name'))
            outline = level.find(f'{q("pPr")}/{q("outlineLvl")}')
            if outline is not None and outline.get(q('val')) != '9' or title is not None and re.match(r'heading \d$', title.get(q('val'), ''), re.I):
                found.add(name)
                break
            based = level.find(q('basedOn'))
            level = styles.get(based.get(q('val'))) if based is not None else None
    return found


def kind_of(node, part_kind, headings):
    if part_kind:
        return part_kind
    style = node.find(f'{q("pPr")}/{q("pStyle")}')
    if style is not None and style.get(q('val')) in headings:
        return 'heading'
    return 'cell' if any(True for _ in node.iterancestors(q('tc'))) else 'text'


def extract(path, options=None):
    options, segments, changes, updated = settled(options), [], 0, False
    with Package(path) as package:
        headings, number = outline_styles(package), 0
        for name in text_parts(package, options):
            root = package.root(name)
            changes += word_changes.settle(root, options['changes'] == 'accept')
            wanted, part_kind = referred(root), next((kind for ending, kind in KINDS.items() if package.types[name].endswith(ending)), None)
            updated = updated or any(UPDATED.match(node.text or '') for node in root.iter(q('instrText')))
            for position, node in enumerate(root.iter(q('p'))):
                coded = Paragraph(node, wanted).coded
                if not any(letter.isalpha() for letter in re.sub(r'<[^>]*>', '', coded.source)):
                    continue
                number += 1
                segments.append(make_segment(name, position, coded, kind=kind_of(node, part_kind, headings), number=number))
        graphics = len(package.parts(*PICTURES))
        signed = any('digital-signature' in kind for kind in package.types.values())
    notes = [('note_translate_changes', changes), ('note_translate_contents', int(updated)), ('note_translate_graphics', graphics), ('note_translate_signature', int(signed))]
    return Content(segments, [note for note in notes if note[1]])


def apply(path, segments, target, options=None):
    options, wanted = settled(options), translations(segments)
    with Package(path) as package:
        writer = Writer(package, options)
        for name in text_parts(package, options):
            root = package.root(name)
            changed = word_changes.settle(root, options['changes'] == 'accept')
            if writer.translate(name, root, wanted) or changed:
                package.change(name, root)
        writer.finish()
        package.drop_signature()
        package.write(target)


class Writer:
    def __init__(self, package, options):
        self.package, self.form, self.language = package, options['form'], options.get('target')
        self.headings, self.used = outline_styles(package) if self.form != 'same' else set(), set()
        self.numbering = None

    def translate(self, name, root, wanted):
        marks, nodes, done = referred(root), list(root.iter(q('p'))), {}
        spanning = spanned(nodes) if self.form != 'same' else set()
        for position in range(len(nodes) - 1, -1, -1):
            node = nodes[position]
            paragraph = Paragraph(node, marks)
            segment = wanted.get(make_segment(name, position, paragraph.coded).key)
            if segment is None or position in spanning:
                continue
            text = repair(segment.source, segment.target, segment.kept)
            if self.form == 'same':
                paragraph.put(text, self.language, segment.marked)
                done[position] = node
            elif segment.target != segment.source:
                done[position] = self.add_copy(node, marks, text, segment.marked)
        for node in done.values():
            for box in node.iterancestors(q('txbxContent')):
                grow(box)
        if self.form == 'beside':
            self.lay_beside(root, {id(nodes[position]): made for position, made in done.items()})
        return bool(done)

    def add_copy(self, node, marks, text, marked):
        made = copy.deepcopy(node)
        Paragraph(made, marks).put(text, self.language, marked, light=True)
        look = made.find(q('pPr'))
        if look is not None:
            self.quiet(node, look)
        node.addnext(made)
        made.tail, node.tail = node.tail, None
        return made

    def quiet(self, node, look):
        for name in ('pageBreakBefore', 'framePr'):
            for found in look.findall(q(name)):
                look.remove(found)
        section = node.find(f'{q("pPr")}/{q("sectPr")}')
        if section is not None:
            section.getparent().remove(section)
        style, numbers = look.find(q('pStyle')), look.find(q('numPr'))
        name = style.get(q('val')) if style is not None else None
        if name in self.headings:
            self.used.add(name)
            style.set(q('val'), f'{name}{COPY}')
        level = self.level_of(numbers, name)
        if level is None:
            return
        if numbers is not None:
            look.remove(numbers)
        numbers = etree.Element(q('numPr'))
        etree.SubElement(numbers, q('numId')).set(q('val'), '0')
        insert_after(look, numbers, ('pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr', 'widowControl'))
        indent = level.find(f'{q("pPr")}/{q("ind")}')
        if indent is not None and look.find(q('ind')) is None:
            indent = copy.deepcopy(indent)
            for name in ('hanging', 'firstLine'):
                indent.attrib.pop(q(name), None)
            indent.set(q('firstLine'), '0')
            insert_after(look, indent, BEFORE_INDENT)

    def level_of(self, numbers, style):
        if self.numbering is None:
            self.numbering = Numbering(self.package)
        return self.numbering.level(numbers, style)

    def lay_beside(self, root, made):
        body = root.find(q('body'))
        if body is None:
            return
        table, tables, copies = None, [], {id(copied) for copied in made.values()}
        for node in list(body):
            if id(node) in copies:
                continue
            copied = made.get(id(node))
            if copied is None or any(other.find(f'{q("pPr")}/{q("sectPr")}') is not None for other in (node, copied)):
                table = None
                continue
            if table is None:
                table = etree.fromstring(TABLE)
                tables.append(table)
                node.addprevious(table)
            row = etree.SubElement(table, q('tr'))
            for paragraph in (node, copied):
                cell = etree.SubElement(row, q('tc'))
                width = etree.SubElement(etree.SubElement(cell, q('tcPr')), q('tcW'))
                width.set(q('w'), '2500')
                width.set(q('type'), 'pct')
                cell.append(paragraph)
        for table in tables:
            before, following = table.getprevious(), table.getnext()
            if before is not None and before.tag == q('tbl'):
                table.addprevious(etree.Element(q('p')))
            if following is None or following.tag in (q('tbl'), q('sectPr')):
                table.addnext(etree.Element(q('p')))

    def finish(self):
        names = self.package.parts(STYLES)
        if not self.used or not names:
            return
        root = self.package.root(names[0])
        for style in list(root.iter(q('style'))):
            if style.get(q('styleId')) not in self.used:
                continue
            made = etree.SubElement(root, q('style'))
            made.set(q('type'), 'paragraph')
            made.set(q('customStyle'), '1')
            made.set(q('styleId'), f'{style.get(q("styleId"))}{COPY}')
            title = style.find(q('name'))
            etree.SubElement(made, q('name')).set(q('val'), f'{title.get(q("val")) if title is not None else style.get(q("styleId"))} {COPY.lower()}')
            etree.SubElement(made, q('basedOn')).set(q('val'), style.get(q('styleId')))
            look = etree.SubElement(made, q('pPr'))
            etree.SubElement(etree.SubElement(look, q('numPr')), q('numId')).set(q('val'), '0')
            etree.SubElement(look, q('outlineLvl')).set(q('val'), '9')
        self.package.change(names[0], root)


BEFORE_INDENT = (
    'pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap '
    'overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd snapToGrid spacing'
).split()


def insert_after(look, node, names):
    at = max((at + 1 for at, child in enumerate(look) if local(child) in names), default=0)
    look.insert(at, node)


def grow(box):
    shape = box.getparent().getparent() if box.getparent() is not None else None
    if shape is None:
        return
    if local(box.getparent()) == 'textbox':
        look = box.getparent().get('style') or ''
        if 'mso-fit-shape-to-text' not in look:
            box.getparent().set('style', f'{look};mso-fit-shape-to-text:t'.lstrip(';'))
        return
    body = next((node for node in shape if local(node) == 'bodyPr'), None)
    if body is None:
        return
    for node in list(body):
        if local(node) in ('noAutofit', 'normAutofit', 'spAutoFit'):
            body.remove(node)
    at = 1 if len(body) and local(body[0]) == 'prstTxWarp' else 0
    body.insert(at, etree.Element(f'{{{DRAWING}}}spAutoFit'))


def spanned(nodes):
    found, depth = set(), 0
    for position, node in enumerate(nodes):
        before = depth
        for mark in node.iter(q('fldChar')):
            depth = max(0, depth + {'begin': 1, 'end': -1}.get(mark.get(q('fldCharType')), 0))
        if before or depth:
            found.add(position)
    return found


class Numbering:
    def __init__(self, package):
        names = package.parts(NUMBERING)
        root = package.root(names[0]) if names else None
        self.levels, self.styles = {}, {}
        if root is not None:
            kinds = {node.get(q('abstractNumId')): node for node in root.iter(q('abstractNum'))}
            for node in root.iter(q('num')):
                kind = kinds.get(node.find(q('abstractNumId')).get(q('val'))) if node.find(q('abstractNumId')) is not None else None
                for level in kind.iter(q('lvl')) if kind is not None else ():
                    self.levels[node.get(q('numId')), level.get(q('ilvl'))] = level
        names = package.parts(STYLES)
        if names:
            self.styles = {node.get(q('styleId')): node for node in package.root(names[0]).iter(q('style'))}

    def level(self, numbers, style):
        seen = set()
        while numbers is None and style in self.styles and style not in seen:
            seen.add(style)
            numbers = self.styles[style].find(f'{q("pPr")}/{q("numPr")}')
            based = self.styles[style].find(q('basedOn'))
            style = based.get(q('val')) if based is not None else None
        if numbers is None:
            return None
        number, depth = numbers.find(q('numId')), numbers.find(q('ilvl'))
        return self.levels.get((number.get(q('val')) if number is not None else None, depth.get(q('val')) if depth is not None else '0'))
