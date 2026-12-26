import copy
import re
from collections import Counter
from dataclasses import dataclass, field

from lxml import etree

from .package import SPACE, local
from .tagged import Coded, Pair, Single, Text

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
ORDER = (
    'rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern '
    'position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath'
).split()
SILENT = {'noProof', 'lang', 'kern', 'webHidden'}
SMALL_SPACING = 10
SEEN_SPACES = {'u', 'highlight', 'shd', 'strike', 'dstrike', 'bdr', 'em'}
DROPPED = {'softHyphen', 'lastRenderedPageBreak'}
IGNORED = {'pPr', 'proofErr'}
STARTS = {'bookmarkStart': 'bookmark', 'commentRangeStart': 'comment', 'permStart': 'permission'}
ENDS = {'bookmarkEnd': 'bookmark', 'commentRangeEnd': 'comment', 'permEnd': 'permission'}
CONTAINERS = {'hyperlink', 'smartTag', 'customXml', 'sdt', 'dir', 'bdo'}
CLOSED_CONTROLS = {'dropDownList', 'comboBox', 'date', 'checkbox', 'picture', 'docPartObj', 'equation'}
TEXT_FIELDS = {'HYPERLINK', 'QUOTE'}
COUNTERS = {'SEQ', 'LISTNUM', 'AUTONUM', 'XE', 'TC'}
SINGLE_COPIES = {'drawing', 'pict', 'object', 'footnoteReference', 'endnoteReference', 'commentReference', 'annotationRef', 'footnoteRef', 'endnoteRef', 'AlternateContent'}
HYPHEN = '\u2011'
YELLOW = 'yellow'


def q(name):
    return f'{{{W}}}{name}'


def first_word(text):
    found = re.match(r'\s*(\w+)', text)
    return found[1].upper() if found else ''


@dataclass
class Atom:
    kind: str
    raw: list = field(default_factory=list)
    value: str = ''
    style: bytes = b''
    look: object = None
    name: str = ''
    children: list = None


@dataclass
class Style:
    look: object


@dataclass
class Wrap:
    head: list
    tail: list
    container: object = None
    look: object = None


def counted(node):
    if local(node) == 'spacing':
        try:
            return abs(int(node.get(q('val'), '0'))) > SMALL_SPACING
        except ValueError:
            return True
    return local(node) not in SILENT


def style_of(look):
    return b'' if look is None else b''.join(etree.tostring(node, method='c14n', exclusive=True) for node in look if counted(node))


def with_property(look, name, value):
    look = etree.Element(q('rPr')) if look is None else copy.deepcopy(look)
    for old in look.findall(q(name)):
        look.remove(old)
    node, place = etree.Element(q(name)), ORDER.index(name)
    node.set(q('val'), value)
    later = next((at for at, other in enumerate(look) if local(other) in ORDER and ORDER.index(local(other)) > place), len(look))
    look.insert(later, node)
    return look


def run_atoms(run):
    look, atoms = run.find(q('rPr')), []
    for child in run:
        name = local(child)
        if name in ('rPr', '') or name in DROPPED:
            continue
        raw = etree.Element(q('r'), nsmap=run.nsmap)
        if look is not None:
            raw.append(copy.deepcopy(look))
        raw.append(copy.deepcopy(child))
        if name == 't' and child.text:
            atoms.append(Atom('text', [raw], child.text, style_of(look), look))
        elif name == 'noBreakHyphen':
            atoms.append(Atom('text', [raw], HYPHEN, style_of(look), look))
        elif name == 'fldChar':
            atoms.append(Atom(child.get(q('fldCharType'), 'field'), [raw]))
        elif name == 'instrText':
            atoms.append(Atom('instruction', [raw], child.text or ''))
        elif name != 't':
            atoms.append(Atom('object', [raw], name=name))
    return atoms


def container_atom(node, atoms_of):
    name, holder = local(node), node
    if name == 'sdt':
        holder = node.find(q('sdtContent'))
        properties = node.find(q('sdtPr'))
        if holder is None or properties is not None and any(local(child) in CLOSED_CONTROLS for child in properties):
            return Atom('object', [copy.deepcopy(node)], name=name)
    children = atoms_of(holder)
    if not any(child.kind in ('text', 'group') for child in children):
        return Atom('object', [copy.deepcopy(node)], name=name)
    shell = copy.deepcopy(node)
    inside = shell.find(q('sdtContent')) if name == 'sdt' else shell
    for child in list(inside):
        if local(child) not in ('smartTagPr', 'customXmlPr'):
            inside.remove(child)
    return Atom('group', [copy.deepcopy(node)], name=name, look=Wrap([], [], shell), children=children)


def fold_fields(atoms):
    found, at = [], 0
    while at < len(atoms):
        atom = atoms[at]
        end = field_end(atoms, at) if atom.kind == 'begin' else None
        if end is None:
            found.append(atom if atom.kind in ('text', 'object', 'group', 'start', 'end-range') else Atom('object', atom.raw, name='field'))
            at += 1
            continue
        inside, depth, split = atoms[at:end + 1], 0, None
        for number, other in enumerate(inside):
            depth += {'begin': 1, 'end': -1}.get(other.kind, 0)
            if other.kind == 'separate' and depth == 1:
                split = number
                break
        command = first_word(''.join(other.value for other in inside[:split] if other.kind == 'instruction'))
        result = fold_fields(inside[split + 1:-1]) if split is not None else []
        if command in TEXT_FIELDS and any(other.kind == 'text' for other in result):
            found.append(Atom('group', raws(inside), name='hyperlink', look=Wrap(raws(inside[:split + 1]), inside[-1].raw), children=result))
        else:
            found.append(Atom('object', raws(inside), name='field'))
        at = end + 1
    return found


def field_end(atoms, start):
    depth = 0
    for at in range(start, len(atoms)):
        depth += {'begin': 1, 'end': -1}.get(atoms[at].kind, 0)
        if not depth:
            return at
    return None


def raws(atoms):
    return [node for atom in atoms for node in atom.raw]


def lettered(atoms):
    return any(atom.kind == 'text' and atom.value.strip() or atom.kind == 'group' and lettered(atom.children) for atom in atoms)


class Paragraph:
    def __init__(self, node, wanted_marks=frozenset()):
        self.node, self.wanted = node, wanted_marks
        self.front, self.back = [], []
        nodes, self.base = self.nodes(self.fold(self.atoms(node)))
        self.coded = Coded(nodes)

    def atoms(self, holder):
        found = []
        for child in holder:
            name = local(child)
            if name in IGNORED or not name:
                continue
            if name == 'r':
                found += run_atoms(child)
            elif name in CONTAINERS:
                found.append(container_atom(child, self.atoms))
            elif name == 'fldSimple':
                known = first_word(child.get(q('instr'), '')) in TEXT_FIELDS
                found.append(container_atom(child, self.atoms) if known else Atom('object', [copy.deepcopy(child)], name='field'))
            elif name in STARTS:
                found.append(Atom('start', [copy.deepcopy(child)], f'{STARTS[name]} {child.get(q("id"))}', name=child.get(q('name')) or ''))
            elif name in ENDS:
                found.append(Atom('end-range', [copy.deepcopy(child)], f'{ENDS[name]} {child.get(q("id"))}'))
            else:
                found.append(Atom('object', [copy.deepcopy(child)], name=name))
        return found

    def fold(self, atoms):
        atoms = fold_fields(atoms)
        for atom in atoms:
            if atom.kind == 'group':
                atom.children = self.fold(atom.children)
        ends = {atom.value: at for at, atom in enumerate(atoms) if atom.kind == 'end-range'}
        pairs = []
        for at, atom in enumerate(atoms):
            end = ends.get(atom.value) if atom.kind == 'start' else None
            if end is None or end < at or atom.value.startswith('bookmark') and atom.name not in self.wanted:
                continue
            partial = lettered(atoms[at:end]) and (lettered(atoms[:at]) or lettered(atoms[end:]))
            if partial and not any(first < at < last < end for first, last in pairs):
                pairs.append((at, end))
        return self.grouped(atoms, 0, len(atoms), dict(pairs))

    def grouped(self, atoms, start, stop, pairs):
        found, at = [], start
        while at < stop:
            atom = atoms[at]
            if at in pairs:
                end = pairs[at]
                found.append(Atom('group', name='range', look=Wrap(atom.raw, atoms[end].raw), children=self.grouped(atoms, at + 1, end, pairs)))
                at = end
            elif atom.kind == 'start':
                self.front += atom.raw
            elif atom.kind == 'end-range':
                self.back += atom.raw
            else:
                found.append(atom)
            at += 1
        return found

    def merged(self, atoms):
        found = []
        for atom in atoms:
            last = found[-1] if found else None
            if atom.kind == 'text' and last and last.kind == 'text':
                quiet = not atom.value.strip() and not self.shown_space(atom.look)
                if quiet or atom.style == last.style:
                    last.value += atom.value
                    continue
                if not last.value.strip() and not self.shown_space(last.look):
                    found[-1] = Atom('text', value=last.value + atom.value, style=atom.style, look=atom.look)
                    continue
            if atom.kind == 'object' and last and last.kind == 'object':
                last.raw = last.raw + atom.raw
                continue
            found.append(Atom(atom.kind, atom.raw, atom.value, atom.style, atom.look, atom.name, atom.children))
        return found

    @staticmethod
    def shown_space(look):
        return look is not None and any(local(node) in SEEN_SPACES for node in look)

    def nodes(self, atoms, outer=None):
        atoms, weight, looks = self.merged(atoms), Counter(), {}
        for atom in atoms:
            if atom.kind == 'text':
                weight[atom.style] += len(atom.value)
                looks.setdefault(atom.style, atom.look)
        base = weight.most_common(1)[0][0] if weight else None
        look = looks.get(base, outer)
        found = []
        for atom in atoms:
            if atom.kind == 'text':
                found.append(Text(atom.value) if atom.style == base else Pair(Style(atom.look), [Text(atom.value)]))
            elif atom.kind == 'group':
                children, atom.look.look = self.nodes(atom.children, look)
                found.append(Pair(atom.look, children, True))
            else:
                found.append(Single(atom.raw))
        return found, look

    def put(self, text, language=None, marked=False, light=False):
        for child in list(self.node):
            if local(child) != 'pPr':
                self.node.remove(child)
        holder = [(self.node, self.base)]
        if not light:
            self.node.extend(self.front)
        for kind, value in self.coded.events(text):
            place, look = holder[-1]
            if kind in ('text', 'literal'):
                place.extend(self.runs(value, look, language, marked))
            elif kind == 'single':
                place.extend(self.copies(value) if light else value)
            elif kind == 'close':
                holder.pop()
                if isinstance(value.payload, Wrap) and not light:
                    holder[-1][0].extend(value.payload.tail)
            elif isinstance(value.payload, Style):
                holder.append((place, value.payload.look))
            elif value.payload.container is None or light and local(value.payload.container) == 'sdt':
                if not light:
                    place.extend(value.payload.head)
                holder.append((place, value.payload.look))
            else:
                shell = copy.deepcopy(value.payload.container)
                place.append(shell)
                holder.append((shell.find(q('sdtContent')) if local(shell) == 'sdt' else shell, value.payload.look))
        if not light:
            self.node.extend(self.back)

    @staticmethod
    def copies(nodes):
        def fits(node):
            return not any(local(child) in SINGLE_COPIES or local(child) == 'br' and child.get(q('type')) in ('page', 'column') for child in node.iter())
        kept, held = [], None
        for node in filter(fits, nodes):
            mark = next((child.get(q('fldCharType')) for child in node.iter(q('fldChar'))), None)
            command = first_word(''.join(child.text or '' for child in node.iter(q('instrText'))) or node.get(q('instr')) or '')
            if mark == 'begin' and held is None:
                held = []
            if held is None:
                kept += [node] if command not in COUNTERS else [child for child in node if child.tag == q('r')]
                continue
            held.append((node, mark, command))
            if mark == 'end':
                split = next((at for at, item in enumerate(held) if item[1] == 'separate'), len(held))
                counting = any(item[2] in COUNTERS for item in held)
                kept += [item[0] for item in (held[split + 1:-1] if counting else held)]
                held = None
        return [copy.deepcopy(node) for node in [*kept, *(item[0] for item in held or ())]]

    @staticmethod
    def runs(value, look, language, marked):
        if language:
            look = with_property(look, 'lang', language)
        if marked:
            look = with_property(look, 'highlight', YELLOW)
        found = []
        for piece in re.split(f'({HYPHEN})', value):
            if not piece:
                continue
            run = etree.Element(q('r'))
            if look is not None:
                run.append(copy.deepcopy(look))
            if piece == HYPHEN:
                etree.SubElement(run, q('noBreakHyphen'))
            else:
                body = etree.SubElement(run, q('t'))
                body.text = piece
                body.set(SPACE, 'preserve')
            found.append(run)
        return found
