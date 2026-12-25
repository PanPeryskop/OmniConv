import re

from .segments import Content, translations
from .tagged import Coded, Pair, Single, Text, core, plain
from .textfile import Piece, merged, read, replaced, segments_of

TIME = re.compile(r'(\d{1,3}):(\d\d):(\d\d)[,.](\d{1,3})[ \t]*-->[ \t]*(\d{1,3}):(\d\d):(\d\d)[,.](\d{1,3})[^\r\n]*')
MARK = re.compile(r'\{\\[^}]*\}|</?(?:[biu]|font\b[^<>]*)>', re.I)
READING = 17
SHORTEST = 24
LINE = 42
DASH = re.compile(r'\s*((?:<[^>]+>|\[\?\] )*)\s*([-–—]\s*)?')


def seconds(parts):
    hours, minutes, rest, small = parts
    return int(hours) * 3600 + int(minutes) * 60 + int(rest) + int(small.ljust(3, '0')) / 1000


def nodes_of(text):
    root, stack, at = [], [], 0
    for mark in MARK.finditer(text):
        place = stack[-1].children if stack else root
        place.append(Text(text[at:mark.start()]))
        at, raw = mark.end(), mark[0]
        name = re.match(r'</?(\w+)', raw)
        if name and not raw.startswith('</') and re.search(rf'</{name[1]}>', text[at:], re.I):
            pair = Pair([raw, f'</{name[1]}>'])
            place.append(pair)
            stack.append(pair)
        elif name and raw.startswith('</') and stack and stack[-1].payload[1].lower() == raw.lower():
            stack.pop().payload[1] = raw
        else:
            place.append(Single(raw))
    (stack[-1].children if stack else root).append(Text(text[at:]))
    return merged(root)


def breaks(text, rows):
    spaces, size = [at for at, letter in enumerate(text) if letter == ' ' and text[:at].strip() and text[at:].strip()], len(text)
    if size <= LINE or not spaces:
        return set()
    rows = max(2, rows, -(-size // LINE))
    found, begin = set(), 0
    for left in range(rows, 1, -1):
        wanted = begin + (size - begin) / left
        ahead = [at for at in spaces if at > begin]
        if not ahead:
            break
        begin = min(ahead, key=lambda at: (abs(at - wanted) - 6 * (text[at - 1] in ',.;:?!'), at))
        found.add(begin)
    return found


def with_dashes(text, dashes):
    lines = text.split('\n')
    if len(lines) != len(dashes):
        return text
    found = [DASH.match(line) for line in lines]
    return '\n'.join(f'{start[1]}{dash}{line[start.end():]}' for line, start, dash in zip(lines, found, dashes))


def writer(end, rows, dashes=()):
    def write(coded, text, marked):
        if marked:
            head, middle, tail = core(text)
            text = f'{head}[?] {middle}{tail}'
        words = plain(text)
        places, out, at = breaks(words, rows) if rows else set(), [], 0
        for kind, value in coded.events(text):
            if kind in ('text', 'literal'):
                if kind == 'text':
                    size = len(value)
                    value = ''.join('\n' if at + place in places else letter for place, letter in enumerate(value))
                    at += size
                out.append(value)
            else:
                out.append(value if kind == 'single' else value.payload[kind == 'close'])
        made = ''.join(out)
        return (with_dashes(made, dashes) if dashes else made).replace('\n', end)
    return write


def pieces(text):
    found, times = [], list(TIME.finditer(text))
    end = '\r\n' if '\r\n' in text else '\n'
    for number, time in enumerate(times):
        start = time.end() + len(re.match(r'(?:\r?\n)?', text[time.end():time.end() + 2])[0])
        stop = times[number + 1].start() if number + 1 < len(times) else len(text)
        body = text[start:stop]
        if number + 1 < len(times):
            body = re.sub(r'(?:^|(?<=\n))[ \t]*\d+[ \t]*\r?\n\Z', '', body)
        lead = len(body) - len(body.lstrip())
        body = body.strip()
        if not body:
            continue
        spoken = speakers(body)
        coded = Coded(nodes_of(body.replace('\r\n', '\n') if spoken else re.sub(r'\s+', ' ', body)))
        length = max(0.0, seconds(time.groups()[4:]) - seconds(time.groups()[:4]))
        limit = max(SHORTEST, len(plain(coded.source)), int(length * READING))
        dashes = [DASH.match(line)[2] for line in body.splitlines()] if spoken else ()
        found.append(Piece(start + lead, start + lead + len(body), coded, 'line', writer(end, 0 if spoken else body.count('\n') + 1, dashes), limit=limit))
    return found


def speakers(body):
    lines = body.splitlines()
    return len(lines) > 1 and all(re.match(r'\s*(?:<[^>]+>)?\s*[-–—]', line) for line in lines)


def extract(path, _options=None):
    return Content(segments_of('srt', pieces(read(path).text)))


def apply(path, segments, target, _options=None):
    source = read(path)
    made = replaced(source.text, 'srt', pieces(source.text), translations(segments))
    try:
        data = source.encoded(made)
    except UnicodeEncodeError:
        data = made.encode()
    with open(target, 'wb') as handle:
        handle.write(data)
