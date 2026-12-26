import re
from collections import Counter
from dataclasses import dataclass, field

TAG = re.compile(r'<(/?)(\d+)(/?)>')
LOOSE_TAG = re.compile(r'<\s*(/?)\s*(\d+)\s*(/?)\s*>')
LITERAL = re.compile(
    r'</?\d+/?>|</?(?:material|before|terms|about|notes)>|\n'
    r'|(?:https?|ftp)://[^\s<>"„”]*[^\s<>"„”.,;:!?)\]\'’]|www\.[^\s<>"„”]*[^\s<>"„”.,;:!?)\]\'’]'
    r'|[\w.+-]+@[\w-]+(?:\.[\w-]+)+', re.I)
EDGE_END = re.compile(r'(?:\s|<\d+/>)*\Z')
WORD_ENDS = ' \u00a0.,;:!?)'


@dataclass
class Text:
    value: str


@dataclass
class Single:
    payload: object
    literal: bool = False


@dataclass
class Pair:
    payload: object
    children: list = field(default_factory=list)
    kept: bool = False


class Coded:
    def __init__(self, nodes):
        self.marks = {}
        self.source = self.encode(nodes)

    def encode(self, nodes):
        out = []
        for node in nodes:
            if isinstance(node, Text):
                out.append(self.encode_text(node.value))
            elif isinstance(node, Single):
                out.append(f'<{self.number(node)}/>')
            else:
                number = self.number(node)
                out.append(f'<{number}>{self.encode(node.children)}</{number}>')
        return ''.join(out)

    def encode_text(self, value):
        out, at = [], 0
        for found in LITERAL.finditer(value):
            out += [value[at:found.start()], f'<{self.number(Single(found[0], True))}/>']
            at = found.end()
        return ''.join([*out, value[at:]])

    def number(self, node):
        self.marks[len(self.marks) + 1] = node
        return len(self.marks)

    @property
    def literals(self):
        return {number: node.payload for number, node in self.marks.items() if isinstance(node, Single) and node.literal}

    @property
    def kept(self):
        return {number for number, node in self.marks.items() if isinstance(node, Single) or node.kept}

    def events(self, text):
        at = 0
        for found in TAG.finditer(text):
            if found.start() > at:
                yield 'text', text[at:found.start()]
            at = found.end()
            node = self.marks[int(found[2])]
            if isinstance(node, Single):
                yield ('literal' if node.literal else 'single'), node.payload
            else:
                yield ('close' if found[1] else 'open'), node
        if at < len(text):
            yield 'text', text[at:]


def plain(text, literals=None):
    return TAG.sub(lambda found: (literals or {}).get(int(found[2]), '') if found[3] else '', text)


def tidy(text):
    return LOOSE_TAG.sub(r'<\1\2\3>', text)


def singles(text):
    return {int(number) for _close, number, single in TAG.findall(text) if single}


def core(text):
    head, tail = '', ''
    while True:
        before = len(text)
        start = re.match(r'(?:\s+|<\d+/>)*', text)[0]
        text, head = text[len(start):], head + start
        end = EDGE_END.search(text)[0]
        text, tail = text[:len(text) - len(end)], end + tail
        number = re.match(r'[\d.]+\s*(?=<\d+/>)', text)
        if number:
            text, head = text[number.end():], head + number[0]
        number = re.search(r'(?<=/>)(?:\s*\d+|[ivxlc]+)$', text)
        if number:
            text, tail = text[:number.start()], number[0] + tail
        wrapped = re.fullmatch(r'<(\d+)>(.*)</\1>', text, re.S)
        if wrapped:
            text, head, tail = wrapped[2], head + f'<{wrapped[1]}>', f'</{wrapped[1]}>' + tail
        if len(text) == before:
            return head, text, tail


def problems(source, text):
    wanted, got, found = Counter(TAG.findall(source)), Counter(TAG.findall(text)), []
    found += [f'missing {close}{number}{single}' for close, number, single in wanted - got]
    found += [f'extra {close}{number}{single}' for close, number, single in got - wanted]
    stack = []
    for close, number, single in TAG.findall(text):
        if single:
            continue
        if not close:
            stack.append(number)
        elif not stack or stack.pop() != number:
            found.append(f'order {number}')
    for number in empty_pairs(text) - empty_pairs(source):
        found.append(f'empty {number}')
    return found


def empty_pairs(text):
    return set(re.findall(r'<(\d+)>\s*</\1>', text))


def cuts(text):
    depth, count, last, at, found = 0, 0, ' ', 0, []
    while at < len(text):
        tag = TAG.match(text, at)
        if tag:
            if not depth and (last in WORD_ENDS or at == 0):
                found.append((count, at))
            depth += 0 if tag[3] else -1 if tag[1] else 1
            at = tag.end()
            continue
        if not depth and (text[at] in WORD_ENDS or last in WORD_ENDS):
            found.append((count, at))
        last, count, at = text[at], count + 1, at + 1
    if not depth:
        found.append((count, at))
    return found


def shares(source, number, single):
    opened = f'<{number}/>' if single else f'<{number}>'
    size, before = len(plain(source)) or 1, len(plain(source[:source.index(opened)]))
    if single:
        return before / size, before / size
    return before / size, len(plain(source[:source.index(f'</{number}>')])) / size


def nearest(places, wanted):
    return min(places, key=lambda place: (abs(place[0] - wanted), -place[1]))[1]


def put_back(source, text, number, single):
    start, end = shares(source, number, single)
    places, size = cuts(text), len(plain(text))
    if single:
        at = nearest(places, start * size)
        return f'{text[:at]}<{number}/>{text[at:]}'
    first = nearest(places, start * size)
    while text[first:first + 1] == ' ':
        first += 1
    after = [place for place in places if place[1] > first and text[first:place[1]].strip()]
    last = nearest(after, end * size) if after else len(text)
    return f'{text[:first]}<{number}>{text[first:last]}</{number}>{text[last:]}'


def repair(source, text, kept):
    wanted = {int(number): bool(single) for _close, number, single in TAG.findall(source)}
    opened, closed = ({int(tag[2]) for tag in TAG.finditer(text) if bool(tag[1]) == closing} for closing in (False, True))
    halves = {number for number, single in wanted.items() if not single and (number not in opened or number not in closed)}
    seen, stack, out, at = set(), [], [], 0
    for tag in TAG.finditer(text):
        out.append(text[at:tag.start()])
        at, number = tag.end(), int(tag[2])
        if number not in wanted or number in halves:
            continue
        if wanted[number]:
            if number not in seen:
                out.append(f'<{number}/>')
                seen.add(number)
        elif tag[1]:
            while number in stack:
                top = stack.pop()
                out.append(f'</{top}>')
                if top == number:
                    break
        elif not tag[3] and number not in seen:
            seen.add(number)
            stack.append(number)
            out.append(f'<{number}>')
    fixed = ''.join([*out, text[at:], *(f'</{number}>' for number in reversed(stack))])
    was_empty = empty_pairs(source)
    for number in {int(number) for number in empty_pairs(fixed) - was_empty}:
        fixed = re.sub(rf'<{number}>(\s*)</{number}>', r'\1', fixed)
        seen.discard(number)
    for number, single in wanted.items():
        if number not in seen:
            fixed = same_words(source, fixed, number, single) or (put_back(source, fixed, number, single) if number in kept else fixed)
    return fixed


def same_words(source, text, number, single):
    inside = None if single else source[source.index(f'<{number}>') + len(str(number)) + 2:source.index(f'</{number}>')]
    if not inside or TAG.search(inside):
        return None
    found = list(re.finditer(rf'(?<!\w){re.escape(inside)}(?!\w)', text))
    if len(found) != 1 or found[0].start() not in {at for _count, at in cuts(text)}:
        return None
    start, end = found[0].span()
    return f'{text[:start]}<{number}>{inside}</{number}>{text[end:]}'
