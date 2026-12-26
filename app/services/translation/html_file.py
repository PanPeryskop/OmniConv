import html
import re

from .segments import Content, translations
from .tagged import Coded, Pair, Single, Text
from .textfile import Piece, merged, read, replaced, segments_of, spaced

INLINE = frozenset(
    'a abbr acronym b bdi bdo big cite code data del dfn em font i img ins kbd label mark output q rb rp rt ruby s samp small span strike strong sub sup time tt u var br wbr svg math picture '
    'input nobr'.split())
VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())
WHOLE = frozenset('code kbd samp var script style pre svg math template noscript object iframe canvas audio video textarea tt'.split())
RAW = frozenset(('script', 'style', 'textarea', 'title', 'xmp', 'iframe', 'noframes'))
BARE = frozenset(('title', 'option', 'text', 'optgroup'))
SHOWN = ('alt', 'title', 'placeholder', 'aria-label', 'summary')
NAME = re.compile(r'</?([a-zA-Z][^\s/>]*)')
SPECIAL = re.compile(r'[>"\']')
ATTRIBUTE = re.compile(r'(?<=[\s"\'])([a-zA-Z_:][-\w:.]*)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s"\'>]+)')
CHARSET = re.compile(rb'<meta[^>]{0,300}?charset\s*=\s*["\']?\s*([\w-]+)|^\s*<\?xml[^>]{0,200}?encoding\s*=\s*["\']([\w-]+)', re.I)
LANGUAGE = re.compile(r'((?:^|[\s"\'])(?:xml:)?lang\s*=\s*)("[^"]*"|\'[^\']*\'|[^\s"\'>]+)', re.I)
NOT_TRANSLATED = re.compile(r'\btranslate\s*=\s*["\']?no\b|\bclass\s*=\s*(?:"[^"]*\bnotranslate\b|\'[^\']*\bnotranslate\b)', re.I)
DESCRIPTION = re.compile(r'\bname\s*=\s*["\']?(?:description|keywords)\b|\bproperty\s*=\s*["\']?og:(?:title|description)\b', re.I)


class Token:
    __slots__ = ('end', 'kind', 'name', 'raw', 'start')

    def __init__(self, kind, start, end, raw, name=''):
        self.kind, self.start, self.end, self.raw, self.name = kind, start, end, raw, name


class TagEnds:
    def __init__(self, text):
        self.text, self.known, self.start, self.following = text, {}, 0, -1

    def special(self, at):
        if not self.start <= at <= self.following:
            found = SPECIAL.search(self.text, at)
            self.start, self.following = at, found.start() if found else len(self.text)
        return self.following

    def after(self, at):
        passed, end = [], None
        place = self.special(at)
        while end is None:
            if place in self.known:
                end = self.known[place]
            elif place == len(self.text):
                end = 0
            else:
                passed.append(place)
                mark = self.text[place]
                closed = place if mark == '>' else self.text.find(mark, place + 1)
                if mark == '>' or closed < 0:
                    end = closed + 1
                else:
                    place = self.special(closed + 1)
        self.known.update(dict.fromkeys(passed, end))
        return end

    def tag(self, start):
        name = NAME.match(self.text, start)
        return name and (self.after(name.end()) or self.after(name.start(1) + 1))


def tokens(text):
    at, size, raw_end, ends = 0, len(text), '', TagEnds(text)
    while at < size:
        if raw_end:
            found = re.compile(rf'</{re.escape(raw_end)}(?=[\s/>])', re.I).search(text, at)
            end = found.start() if found else size
            raw_end = ''
            if end > at:
                yield Token('text', at, end, text[at:end])
                at = end
                continue
        start = text.find('<', at)
        if start < 0:
            yield Token('text', at, size, text[at:])
            return
        if start > at:
            yield Token('text', at, start, text[at:start])
        if text.startswith('<!--', start) or text.startswith('<![CDATA[', start):
            close = '-->' if text.startswith('<!--', start) else ']]>'
            end = text.find(close, start + 4)
            at = size if end < 0 else end + 3
            yield Token('other', start, at, text[start:at])
            continue
        if text.startswith(('<!', '<?'), start):
            end = text.find('>', start)
            at = size if end < 0 else end + 1
            yield Token('other', start, at, text[start:at])
            continue
        end = ends.tag(start)
        if not end:
            yield Token('text', start, start + 1, '<')
            at = start + 1
            continue
        raw, at = text[start:end], end
        name = NAME.match(raw)[1].lower()
        closing = raw[1] == '/'
        alone = not closing and (name in VOID or raw.endswith('/>'))
        yield Token('close' if closing else 'void' if alone else 'open', start, at, raw, name)
        if name in RAW and not closing and not alone:
            raw_end = name


def grouped(text):
    found, waiting, held, depth = [], None, [], 0
    for token in tokens(text):
        if waiting:
            held.append(token)
            depth += (token.name == waiting.name) * {'open': 1, 'close': -1}.get(token.kind, 0)
            if not depth:
                found.append(Token('whole', waiting.start, token.end, text[waiting.start:token.end], waiting.name))
                waiting, held = None, []
        elif token.kind == 'open' and (token.name in WHOLE or NOT_TRANSLATED.search(token.raw)):
            waiting, depth = token, 1
        else:
            found.append(token)
    return [*found, waiting, *held] if waiting else found


def breaks(token):
    if token.kind == 'other':
        return token.raw[:4] != '<!--'
    return token.name.rsplit(':', 1)[-1] not in INLINE if token.kind != 'text' else False


def closed_by(run):
    waiting, places, found = [], {}, {}
    for number, token in enumerate(run):
        if token.kind == 'open':
            waiting.append(number)
            places.setdefault(token.name, []).append(number)
        elif token.kind == 'close' and places.get(token.name):
            opened = places[token.name][-1]
            while waiting and waiting[-1] >= opened:
                places[run[waiting.pop()].name].pop()
            found[opened] = number
    return found


def nodes_of(run):
    closed = closed_by(run)
    closing = set(closed.values())
    root = []
    stack = [root]
    for number, token in enumerate(run):
        if token.kind == 'text':
            stack[-1].append(Text(html.unescape(token.raw)))
        elif number in closed:
            pair = Pair([token.raw, run[closed[number]].raw], [], kept=token.name == 'a')
            stack[-1].append(pair)
            stack.append(pair.children)
        elif number in closing:
            stack.pop()
        else:
            stack[-1].append(Single(token.raw))
    return merged(root)


def written(coded, text, marked=False):
    out = []
    for kind, value in coded.events(text):
        if kind in ('text', 'literal'):
            out.append(html.escape(value, quote=False).replace('\u00a0', '&#160;'))
        elif kind == 'single':
            out.append(value)
        else:
            out.append(value.payload[kind == 'close'])
    made = ''.join(out)
    return f'<mark>{made}</mark>' if marked else made


def attribute(quote):
    def write(coded, text, _marked):
        value = html.escape(''.join(value for _kind, value in coded.events(text)), quote=False).replace(quote or '"', '&quot;' if quote != "'" else '&#39;')
        return value if quote else f'"{value}"'
    return write


def blocks(text):
    found, run, inside = [], [], ''

    def close():
        while run and (run[0].kind == 'text' and not run[0].raw.strip() or run[0].kind == 'other'):
            run.pop(0)
        while run and (run[-1].kind == 'text' and not run[-1].raw.strip() or run[-1].kind == 'other'):
            run.pop()
        if any(token.kind == 'text' and token.raw.strip() for token in run):
            first, last = run[0], run[-1]
            start = first.start + (len(first.raw) - len(first.raw.lstrip()) if first.kind == 'text' else 0)
            end = last.end - (len(last.raw) - len(last.raw.rstrip()) if last.kind == 'text' else 0)
            nodes = nodes_of(run)
            spaced(nodes)
            nodes = merged(nodes)
            if nodes and isinstance(nodes[-1], Text):
                nodes[-1].value = nodes[-1].value.rstrip(' ')
            kind = 'heading' if re.fullmatch(r'h[1-6]|title', inside) else 'cell' if inside in ('td', 'th') else 'text'
            found.append(Piece(start, end, Coded(merged(nodes)), kind, written, inside.rsplit(':', 1)[-1] not in BARE))
        run.clear()

    for token in grouped(text):
        if breaks(token):
            close()
            inside = token.name if token.kind == 'open' else ''
        else:
            run.append(token)
    close()
    return found


def shown(text):
    found = []
    for token in grouped(text):
        if token.kind not in ('open', 'void'):
            continue
        described = token.name == 'meta' and DESCRIPTION.search(token.raw)
        for match in ATTRIBUTE.finditer(token.raw):
            name = match[1].lower()
            if name not in SHOWN and not (described and name == 'content') or token.name in ('link', 'style'):
                continue
            quote = match[2][0] if match[2][0] in '"\'' else ''
            start, value = token.start + match.start(2) + len(quote), match[2].strip(quote) if quote else match[2]
            if '\n' not in value and value.strip():
                found.append(Piece(start, start + len(value), Coded([Text(html.unescape(value))]), 'attribute', attribute(quote), False))
    return found


def with_language(text, language):
    found = re.search(r'<html\b[^>]*>', text[:20000], re.I)
    if not found or not language:
        return text
    return text[:found.start()] + LANGUAGE.sub(lambda match: f'{match[1]}"{language}"', found[0]) + text[found.end():]


def text_segments(text, part, start=0, place=''):
    found = segments_of(f'{part}:t', blocks(text), start, place)
    return found + segments_of(f'{part}:a', shown(text), start + len(found), place)


def text_applied(text, part, wanted, language=None):
    text = replaced(text, f'{part}:a', shown(text), wanted)
    return with_language(replaced(text, f'{part}:t', blocks(text), wanted), language)


def declared(data):
    found = CHARSET.search(data[:4096])
    name = (found[1] or found[2]).decode('ascii', 'replace') if found else None
    return 'cp1252' if name and name.lower() in ('iso-8859-1', 'latin1') else name


def load(path):
    return read(path, declared, 'cp1252')


def extract(path, _options=None):
    return Content(text_segments(load(path).text, 'html'))


def apply(path, segments, target, options=None):
    source = load(path)
    made = text_applied(source.text, 'html', translations(segments), (options or {}).get('target'))
    with open(target, 'wb') as handle:
        handle.write(source.encoded(made, 'xmlcharrefreplace'))
