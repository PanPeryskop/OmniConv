import re
from dataclasses import dataclass, field

from .names import ACCENTS, BIG, FENCES, FUNCTIONS, IGNORED, LETTERS, MATRICES, OPERATORS, SPACES, STYLES, TEXTS, UNDER

TOKEN = re.compile(r'\\[A-Za-z]+|\\.|\d+(?:(?:\{,\}|[.,])\d+)*|\s+|.', re.S)
WRAPPERS = ((r'\[', r'\]'), (r'\(', r'\)'), ('$$', '$$'), ('$', '$'))
LONGEST = 2000
DEEPEST = 24


class FormulaError(ValueError):
    pass


@dataclass
class Sign:
    text: str
    kind: str = 'letter'


@dataclass
class Row:
    items: list = field(default_factory=list)


@dataclass
class Fraction:
    top: Row
    bottom: Row
    bar: bool = True


@dataclass
class Root:
    body: Row
    degree: Row | None = None


@dataclass
class Script:
    base: object
    sub: Row | None = None
    sup: Row | None = None

    @property
    def under(self):
        return isinstance(self.base, Sign) and (self.base.kind == 'big' and self.base.text not in '∫∬∭∮' or self.base.kind == 'function' and self.base.text in UNDER)


@dataclass
class Fence:
    start: str
    body: Row
    end: str


@dataclass
class Accent:
    sign: str
    body: Row


@dataclass
class Grid:
    rows: list
    start: str = ''
    end: str = ''


def bare(latex):
    latex = latex.strip()
    for start, end in WRAPPERS:
        if latex.startswith(start) and latex.endswith(end) and len(latex) > len(start) + len(end):
            return latex[len(start):-len(end)].strip()
    return latex


class Reader:
    def __init__(self, latex):
        self.tokens = TOKEN.findall(latex)
        self.place = 0
        self.depth = 0

    def peek(self, skip=True):
        while skip and self.place < len(self.tokens) and self.tokens[self.place].isspace():
            self.place += 1
        return self.tokens[self.place] if self.place < len(self.tokens) else ''

    def next(self, skip=True):
        token = self.peek(skip)
        self.place += 1
        return token

    def expect(self, wanted):
        found = self.next()
        if found != wanted:
            raise FormulaError(f'{wanted} was expected, {found or "the end"} was found')

    def row(self, ends=()):
        self.depth += 1
        if self.depth > DEEPEST:
            raise FormulaError('The formula is nested too deeply')
        items = []
        while True:
            token = self.peek()
            if token in ends:
                break
            if not token:
                raise FormulaError(f'{" or ".join(ends)} is missing')
            if token in ('^', '_'):
                self.scripts(items)
                continue
            if token == "'":
                self.next()
                self.attach(items, 'sup', Row([Sign('′', 'operator')]))
                continue
            made = self.item()
            if made is not None:
                items.append(made)
        self.depth -= 1
        return Row(fenced(items))

    def scripts(self, items):
        place = 'sup' if self.next() == '^' else 'sub'
        self.attach(items, place, self.argument())

    @staticmethod
    def attach(items, place, row):
        if not items or isinstance(items[-1], Sign) and items[-1].kind == 'space':
            items.append(Sign('', 'empty'))
        script = items[-1] if isinstance(items[-1], Script) else Script(items[-1])
        if getattr(script, place) is not None:
            raise FormulaError('Two indexes in one place')
        setattr(script, place, row)
        items[-1] = script

    def argument(self):
        if self.peek() == '{':
            self.next()
            row = self.row(('}',))
            self.expect('}')
            return row
        if self.peek() in ('', '}', '&', '^', '_', r'\\', r'\right'):
            raise FormulaError('An argument is missing')
        token = self.tokens[self.place]
        if token[0].isdigit() and len(token) > 1:
            self.tokens[self.place:self.place + 1] = [token[0], token[1:]]
        made = self.item()
        return Row([made] if made is not None else [])

    def words(self):
        self.expect('{')
        text, depth = '', 1
        while depth:
            token = self.next(skip=False)
            if not token:
                raise FormulaError('} is missing')
            depth += (token == '{') - (token == '}')
            if depth and token not in '{}':
                if token.startswith('\\') and len(token) > 1:
                    token = SPACES.get(token[1:], token[1:] if not token[1:].isalpha() else None)
                    if token is None:
                        raise FormulaError('A command inside text')
                text += token
        return text

    def delimiter(self):
        token = self.next()
        if token == '.':
            return ''
        sign = OPERATORS.get(token[1:], token[1:] if token[1:] in ('{', '}') else '‖' if token == r'\|' else '') if token.startswith('\\') else token
        if len(sign) != 1 or sign not in '()[]{}|‖⟨⟩⌊⌋⌈⌉/\\<>':
            raise FormulaError(f'{token} is not a bracket')
        return sign

    def item(self):
        token = self.next()
        if token.startswith('\\') and len(token) > 1:
            return self.command(token[1:])
        if token == '{':
            row = self.row(('}',))
            self.expect('}')
            return row
        if token in ('}', '&', '#', '%', '$'):
            raise FormulaError(f'{token} in a wrong place')
        if token[0].isdigit():
            return Sign(token.replace('{,}', ','), 'number')
        if token == '~':
            return Sign(' ', 'space')
        if token.isalpha():
            return Sign(token)
        return Sign({'-': '−', '*': '∗'}.get(token, token), 'operator')

    def command(self, name):
        if name in ('frac', 'dfrac', 'tfrac', 'cfrac'):
            return Fraction(self.argument(), self.argument())
        if name in ('binom', 'dbinom', 'tbinom'):
            return Fence('(', Row([Fraction(self.argument(), self.argument(), bar=False)]), ')')
        if name == 'sqrt':
            degree = None
            if self.peek() == '[':
                self.next()
                degree = self.row((']',))
                self.expect(']')
            return Root(self.argument(), degree)
        if name == 'left':
            start = self.delimiter()
            body = self.row((r'\right',))
            self.expect(r'\right')
            return Fence(start, body, self.delimiter())
        if name == 'begin':
            return self.grid()
        if name in TEXTS or name == 'operatorname' or name in STYLES and self.peek() == '{' and self.plain_group():
            text = self.words()
            return Sign(text, 'function' if name == 'operatorname' else 'number' if text.isdigit() else 'text')
        if name in STYLES:
            return self.argument()
        if name in ACCENTS:
            return Accent(ACCENTS[name], self.argument())
        for table, kind in ((LETTERS, 'letter'), (OPERATORS, 'operator'), (BIG, 'big'), (FUNCTIONS, 'function')):
            if name in table:
                return Sign(table[name], kind)
        if name in SPACES:
            return Sign(SPACES[name], 'space') if SPACES[name] else None
        if name in IGNORED:
            return None
        if name in ('{', '}', '%', '#', '&', '$', '_'):
            return Sign(name, 'operator')
        if name == '|':
            return Sign('‖', 'operator')
        raise FormulaError(f'\\{name} is not known')

    def plain_group(self):
        depth = 0
        for token in self.tokens[self.place:]:
            if token.startswith('\\') and token[1:] not in SPACES or token in ('^', '_'):
                return False
            depth += (token == '{') - (token == '}')
            if not depth:
                return True
        return False

    def grid(self):
        name = self.words()
        if name not in MATRICES:
            raise FormulaError(f'{name} is not known')
        if name == 'array':
            self.words()
        rows = [[]]
        while True:
            rows[-1].append(self.row(('&', r'\\', r'\end')))
            token = self.next()
            if token == r'\\':
                rows.append([])
            elif token == r'\end':
                break
        if self.words() != name:
            raise FormulaError('Another environment ends here')
        rows = [row for row in rows if any(cell.items for cell in row)]
        if not rows:
            raise FormulaError('An empty table')
        return Grid(rows, *MATRICES[name])


def fenced(items):
    made, opened = [], []
    for item in items:
        sign = item.base if isinstance(item, Script) else item
        text = sign.text if isinstance(sign, Sign) and sign.kind == 'operator' else ''
        if text in FENCES and not isinstance(item, Script):
            opened.append((text, len(made)))
        elif opened and text == FENCES[opened[-1][0]]:
            start, place = opened.pop()
            fence = Fence(start, Row(made[place + 1:]), text)
            del made[place:]
            if isinstance(item, Script):
                item.base = fence
                made.append(item)
            else:
                made.append(fence)
            continue
        made.append(item)
    return made


def parse(latex):
    latex = bare(latex)
    if not latex or len(latex) > LONGEST:
        raise FormulaError('The formula is empty or too long')
    reader = Reader(latex)
    if r'\\' in reader.tokens and r'\begin' not in reader.tokens:
        raise FormulaError('More than one line')
    return reader.row(('',))
