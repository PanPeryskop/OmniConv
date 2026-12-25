import html
import re

from ..markdown_doc import FORMULA, PARSER
from . import html_file
from .segments import Content, translations
from .tagged import Coded, Pair, Single, Text, core
from .textfile import Piece, merged, read, replaced, segments_of, spaced

FRONT = re.compile(r'---[ \t]*\r?\n.*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)', re.S)
ESCAPED = re.compile(r'\\([!-/:-@\[-`{-~])')
ENTITY = re.compile(r'&(?:#\d{1,7}|#x[0-9a-f]{1,6}|\w{2,31});', re.I)
AUTOLINK = re.compile(r'<(?:[a-z][a-z0-9+.-]{1,31}:[^\s<>]*|[\w.+-]+@[\w.-]+)>', re.I)
MARKUP = re.compile(r'</?[a-z][^\s/>]*(?:[^>"\']|"[^"]*"|\'[^\']*\')*+>|<!--.*?-->', re.I | re.S)
TARGET = re.compile(r'\(\s*(?:<[^<>\n]*>|(?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.)*\))*)(?:\s+(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\((?:[^()\\]|\\.)*\)))?\s*\)')
LABEL = re.compile(r'\[(?:[^\[\]\\]|\\.)*\]')
FOOTNOTE = re.compile(r'\[\^[^\]\s]+\]:?')
START = re.compile(r'(?:(\d{1,9})([.)])|([-+#]|#{2,6}))(?=\s|$)|([=~>:|]|-(?=[-\s]*$))')
PUNCTUATION = re.compile(r'[^\w\s]|_')
BEGIN, FINISH = '\ue000', '\ue001'
TABLE_ROW = re.compile(r'(?<!\\)\|')


class Skipped(Exception):
    pass


class Scanner:
    def __init__(self, content, gaps, references, cell=False):
        self.content, self.gaps, self.references, self.cell = content, gaps, references, cell
        self.lines = 0

    def nodes(self):
        return merged(self.scan(0, len(self.content), False))

    def scan(self, at, end, linked):
        text, found, marks = self.content, [], []

        def add(node):
            found.append(node)

        while at < end:
            letter = text[at]
            if letter == '\n':
                gap = self.gaps[text.count('\n', 0, at)]
                before = text[:at]
                if before.endswith('  ') or gap.startswith('  ') or before.endswith('\\') and not before.endswith('\\\\'):
                    if found and isinstance(found[-1], Text):
                        found[-1].value = found[-1].value.rstrip(' ')
                    add(Single(before[len(before.rstrip(' ')):] + gap))
                else:
                    add(Text(' '))
                at += 1
                continue
            step = self.special(at, end, linked, add) if letter in '\\`$<[!&' else 0
            if step:
                at = step
                continue
            if letter in '*_~':
                size = len(re.match(re.escape(letter) + '+', text[at:end])[0])
                mark = self.mark(at, size, letter)
                if mark:
                    marks.append((len(found), mark))
                    found.append(mark)
                else:
                    add(Text(letter * size))
                at += size
                continue
            stop = re.compile(r'[\n\\`$<\[!&*_~]').search(text, at + 1, end)
            stop = stop.start() if stop else end
            add(Text(text[at:stop]))
            at = stop
        return pairs(found)

    def special(self, at, end, linked, add):
        text, letter = self.content, self.content[at]
        formula = FORMULA.match(text, at, end) if letter in '\\$' else None
        if formula:
            add(Single(formula[0]))
            return formula.end()
        if letter == '\\':
            if at + 1 < end and text[at + 1] == '\n':
                self.gaps[text.count('\n', 0, at)] = '\\' + self.gaps[text.count('\n', 0, at)].lstrip('\\')
                return at + 1
            found = ESCAPED.match(text, at, end)
            if found:
                add(Text(found[1]))
                return found.end()
        elif letter == '`':
            size = len(re.match('`+', text[at:end])[0])
            close = re.compile(rf'(?<!`)`{{{size}}}(?!`)').search(text, at + size, end)
            if close:
                add(Single(self.raw(at, close.end())))
                return close.end()
            add(Text('`' * size))
            return at + size
        elif letter == '&':
            found = ENTITY.match(text, at, end)
            if found:
                add(Text(html.unescape(found[0])))
                return found.end()
        elif letter == '<':
            found = AUTOLINK.match(text, at, end) or MARKUP.match(text, at, end)
            if found:
                raw = self.raw(at, found.end())
                name = html_file.NAME.match(raw)
                close = self.whole_end(name[1].lower(), found.end(), end) if name and not raw.startswith('</') else None
                if close:
                    add(Single(self.raw(at, close)))
                    return close
                add(Tag(raw, name[1].lower()) if name and not AUTOLINK.fullmatch(raw) else Single(raw))
                return found.end()
        elif letter == '[' or letter == '!' and text[at + 1:at + 2] == '[':
            return self.link(at, end, linked, add)
        return 0

    def whole_end(self, name, at, end):
        found = re.compile(rf'</{re.escape(name)}\s*>', re.I).search(self.content, at, end) if name in html_file.WHOLE else None
        return found and found.end()

    def raw(self, start, end):
        lines = self.content[start:end].split('\n')
        first = self.content.count('\n', 0, start)
        return ''.join(line + (self.gaps[first + number] if number < len(lines) - 1 else '') for number, line in enumerate(lines))

    def link(self, at, end, linked, add):
        text, picture = self.content, self.content[at] == '!'
        begin = at + picture
        note = FOOTNOTE.match(text, begin, end)
        if note and not picture:
            close = note.end() if at == 0 or not note[0].endswith(':') else note.end() - 1
            add(Single(text[at:close]))
            return close
        if at == 0 and re.match(r'\[[ xX]\] ', text):
            add(Single(text[:4]))
            return 4
        close = self.closing(begin, end)
        if close is None or linked and not picture:
            return 0
        inside, tail = text[begin + 1:close], None
        target = TARGET.match(text, close + 1, end)
        label = LABEL.match(text, close + 1, end)
        if target:
            tail = target.end(), '](' + self.raw(close + 2, target.end())
        elif label and self.known(label[0][1:-1] or inside):
            tail = label.end(), f'][{label[0][1:-1] or inside}]'
        elif self.known(inside):
            tail = close + 1, f'][{inside}]'
        if not tail:
            return 0
        children = Scanner(self.content, self.gaps, self.references, self.cell).scan(begin + 1, close, True)
        if picture:
            children = [Text(''.join(plain_nodes(children)))]
        if not ''.join(plain_nodes(children)).strip():
            add(Single(self.raw(at, tail[0])))
        else:
            add(Pair(['![' if picture else '[', tail[1]], children, True))
        return tail[0]

    def known(self, label):
        return re.sub(r'\s+', ' ', label.strip()).upper() in self.references

    def closing(self, at, end):
        depth, text = 0, self.content
        place = at
        while place < end:
            letter = text[place]
            if letter == '\\':
                place += 2
                continue
            if letter == '`':
                size = len(re.match('`+', text[place:end])[0])
                close = re.compile(rf'(?<!`)`{{{size}}}(?!`)').search(text, place + size, end)
                place = close.end() if close else place + size
                continue
            depth += (letter == '[') - (letter == ']')
            if not depth:
                return place
            place += 1
        return None

    def mark(self, at, size, letter):
        if letter == '~' and size != 2:
            return None
        before, after = self.content[at - 1:at] or ' ', self.content[at + size:at + size + 1] or ' '
        punctuated = [bool(PUNCTUATION.match(side)) for side in (before, after)]
        left = not after.isspace() and (not punctuated[1] or before.isspace() or punctuated[0])
        right = not before.isspace() and (not punctuated[0] or after.isspace() or punctuated[1])
        opens = left and (letter != '_' or not right or punctuated[0])
        closes = right and (letter != '_' or not left or punctuated[1])
        return Mark(letter, size, opens, closes) if opens or closes else None


class Mark:
    def __init__(self, letter, size, opens, closes):
        self.letter, self.size, self.opens, self.closes = letter, size, opens, closes
        self.both, self.whole = opens and closes, size


class Tag:
    def __init__(self, raw, name):
        self.raw, self.name = raw, name
        self.closing = raw.startswith('</')
        self.alone = not self.closing and (name in html_file.VOID or raw.endswith('/>'))


def plain_nodes(nodes, formulas=False):
    for node in nodes:
        if isinstance(node, Text):
            yield node.value
        elif isinstance(node, Pair):
            yield from plain_nodes(node.children, formulas)
        elif formulas and FORMULA.fullmatch(node.payload):
            yield node.payload


def pairs(found):
    out = []
    for node in found:
        if isinstance(node, Mark) and node.closes:
            while node.size:
                at = next((place for place in range(len(out) - 1, -1, -1) if isinstance(out[place], Mark) and out[place].opens and out[place].letter == node.letter and not (
                    (out[place].both or node.both) and (out[place].whole + node.whole) % 3 == 0 and (out[place].whole % 3 or node.whole % 3) and node.letter != '~')), None)
                if at is None:
                    break
                opener = out[at]
                size = 2 if min(opener.size, node.size) >= 2 else 1
                made = Pair([node.letter * size] * 2, texts(out[at + 1:]))
                opener.size -= size
                node.size -= size
                out[at:] = [*([opener] if opener.size else []), made]
            if node.size:
                node.closes = False
                out.append(node)
            continue
        if isinstance(node, Tag):
            if node.closing:
                at = next((place for place in range(len(out) - 1, -1, -1) if isinstance(out[place], Tag) and out[place].name == node.name and not out[place].alone and not out[place].closing), None)
                if at is not None:
                    out[at:] = [Pair([out[at].raw, node.raw], texts(out[at + 1:]), node.name == 'a')]
                    continue
            out.append(node)
            continue
        out.append(node)
    return texts(out)


def texts(nodes):
    return [Text(node.letter * node.size) if isinstance(node, Mark) else Single(node.raw) if isinstance(node, Tag) else node for node in nodes]


def escaped(text, linked=False, cell=False, references=()):
    text = re.sub(r'([\\`*])', r'\\\1', text)
    text = re.sub(r'<(?=[a-zA-Z/!?])', r'\\<', text)
    text = re.sub(r'&(?=#?\w{1,31};)', '&amp;', text)
    text = re.sub(r'(?<!\w)_|_(?!\w)', r'\\_', text)
    text = re.sub(r'~(?=~)|(?<=~)~', r'\\~', text)
    text = re.sub(r'([\[\]])' if linked or references else r'(\])(?=[(\[:])', r'\\\1', text)
    text = re.sub(r'\$(?=[^$]*\$)|(?<=\$)\$', r'\\$', text) if FORMULA.search(text) else text
    return text.replace('|', '\\|') if cell else text


class Writer:
    def __init__(self, cell, references, first):
        self.cell, self.references, self.first = cell, references, first

    def __call__(self, coded, text, marked=False):
        if marked:
            head, middle, tail = core(text)
            text = f'{head}{BEGIN}{middle}{FINISH}{tail}'
        out, stack = [], []
        for kind, value in coded.events(text):
            if kind == 'text':
                out.append(escaped(value, any(pair.payload[0] in ('[', '![') for pair in stack), self.cell, self.references))
            elif kind == 'literal':
                out.append(self.literal(value))
            elif kind == 'single':
                out.append(value)
            elif kind == 'open':
                stack.append(value)
                out.append((value, True))
            else:
                stack.pop()
                out.append((value, False))
        made = self.joined(out)
        if self.first:
            made = START.sub(lambda found: found[0][:-1] + '\\' + found[0][-1], made, count=1) if START.match(made) else made
        if f'![{BEGIN}' in made:
            return f'<mark>{made.replace(BEGIN, "").replace(FINISH, "")}</mark>'
        return made.replace(BEGIN, '<mark>').replace(FINISH, '</mark>')

    def literal(self, value):
        return value if re.match(r'https?://|www\.|ftp://|[\w.+-]+@', value) else escaped(value, True, self.cell, self.references)

    @staticmethod
    def joined(out):
        at = 0
        while at < len(out):
            if isinstance(out[at], tuple) and out[at][0].payload[0][0] in '*_~':
                pair, opening = out[at]
                near = at + 1 if opening else at - 1
                if 0 <= near < len(out) and isinstance(out[near], str):
                    text = out[near]
                    kept = text.lstrip() if opening else text.rstrip()
                    space = text[:len(text) - len(kept)] if opening else text[len(kept):]
                    if space:
                        out[near] = kept
                        out.insert(at if opening else at + 1, space)
                        at += opening
            at += 1
        made = ''
        for number, item in enumerate(out):
            if isinstance(item, str):
                made += item
                continue
            pair, opening = item
            raw = pair.payload[0 if opening else 1]
            if raw[0] == '_' and (Writer.wordy(out, at=number, pair=pair)):
                raw = '*' * len(raw)
            made += raw
        return made

    @staticmethod
    def wordy(out, at, pair):
        first = next(place for place, item in enumerate(out) if isinstance(item, tuple) and item[0] is pair and item[1])
        last = next(place for place, item in enumerate(out) if isinstance(item, tuple) and item[0] is pair and not item[1])
        before, after = out[first - 1] if first else '', out[last + 1] if last + 1 < len(out) else ''
        return isinstance(before, str) and bool(re.search(r'\w$', before)) or isinstance(after, str) and bool(re.match(r'\w', after))


def line_places(text):
    places, at = [0], 0
    for line in text.splitlines(keepends=True):
        at += len(line)
        places.append(at)
    return places


def spans(text, places, first, last, content):
    found, row = [], first
    for line in content.split('\n'):
        while True:
            if row >= last:
                raise Skipped
            start, end = places[row], places[row + 1]
            at = text.find(line.strip(' \t') if not found else line, start, end) if line.strip() else start
            row += 1
            if at >= 0:
                break
            raise Skipped
        found.append((at, at + len(line.strip(' \t') if not found else line)))
    return found


def cells(text, start, end):
    line = text[start:end].rstrip('\r\n')
    bars = [match.start() for match in TABLE_ROW.finditer(line)]
    edges = [-1, *bars, len(line)]
    found = [(start + left + 1, start + right) for left, right in zip(edges, edges[1:])]
    lead = re.search(r'\|', line)
    if lead and not re.sub(r'[>\s]', '', line[:lead.start()]):
        found = found[1:]
    if len(found) > 1 and not text[found[-1][0]:found[-1][1]].strip():
        found = found[:-1]
    return found


def pieces(text):
    front = FRONT.match(text)
    begin = front.end() if front else 0
    environment, found, skipped = {}, [], 0
    blank = '\n' * text.count('\n', 0, begin)
    normal = blank + text[begin:].replace('\r\n', '\n')
    parsed = PARSER.parse(normal, environment)
    references, places = frozenset(environment.get('references', {})), line_places(text)
    if len(places) != len(line_places(normal)):
        places = [0, *(match.end() for match in re.finditer('\n', text)), len(text)]
    row, kind, column = None, 'text', 0
    for token in parsed:
        if token.type == 'tr_open':
            row, column = cells(text, places[token.map[0]], places[token.map[1]]), 0
        elif token.type == 'tr_close':
            row = None
        elif token.type == 'heading_open':
            kind = 'heading'
        elif token.type == 'heading_close':
            kind = 'text'
        elif token.type == 'html_block':
            start, end = places[token.map[0]], places[min(token.map[1], len(places) - 1)]
            found += [Piece(start + piece.start, start + piece.end, piece.coded, piece.kind, piece.write, piece.marked) for piece in html_file.blocks(text[start:end])]
        elif token.type == 'inline' and token.content.strip():
            try:
                if row is not None:
                    start, end = row[column]
                    content, lines = text[start:end].strip(), None
                    start = text.index(content, start)
                    lines = [(start, start + len(content))]
                    shown = content.replace('\\|', '|')
                else:
                    lines = spans(text, places, *token.map, token.content)
                    shown = token.content
                found.append(piece_of(text, lines, shown, references, 'cell' if row is not None else kind, token))
            except (Skipped, IndexError, ValueError):
                skipped += any(letter.isalpha() for letter in token.content)
            column += 1
        elif token.type == 'inline':
            column += 1
    return sorted(found, key=lambda piece: piece.start), skipped


def piece_of(text, lines, content, references, kind, token):
    gaps = [text[first[1]:second[0]] for first, second in zip(lines, lines[1:])]
    nodes = Scanner(content.strip(' \t') if len(lines) == 1 else content.lstrip(' \t'), gaps, references, kind == 'cell').nodes()
    told = ''.join(told_by(token.children))
    if squeezed(''.join(plain_nodes(nodes, True))) != squeezed(told):
        raise Skipped
    spaced(nodes)
    nodes = merged(nodes)
    return Piece(lines[0][0], lines[-1][1], Coded(nodes), kind, Writer(kind == 'cell', bool(references), kind == 'text'))


def told_by(children):
    address, whole = False, ''
    for child in children:
        name = html_file.NAME.match(child.content) if child.type == 'html_inline' else None
        if name and name[1].lower() in html_file.WHOLE and (not whole or name[1].lower() == whole):
            whole = '' if child.content.startswith('</') else name[1].lower()
        elif whole:
            continue
        elif child.type.startswith('link_') and child.markup == 'autolink':
            address = child.type == 'link_open'
        if child.type == 'image':
            yield ''.join(told_by(child.children or []))
        elif child.type in ('text', 'text_special') and not address:
            yield child.content


def squeezed(text):
    return re.sub(r'\s+|\[\^[^\]]*\]:?|^\[[ xX]\]', '', text)


def load(path):
    return read(path)


def extract(path, _options=None):
    found, skipped = pieces(load(path).text)
    return Content(segments_of('md', found), [('note_translate_skipped', skipped)] if skipped else [])


def apply(path, segments, target, _options=None):
    source = load(path)
    made = replaced(source.text, 'md', pieces(source.text)[0], translations(segments))
    try:
        data = source.encoded(made)
    except UnicodeEncodeError:
        data = made.encode()
    with open(target, 'wb') as handle:
        handle.write(data)

