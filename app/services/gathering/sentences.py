import re

ENDS = ('.', '!', '?', '…', ':', ';')
WRAPPED = 45
SHORTCUTS = frozenset(
    'np m.in in itp itd tzn tzw tj ok ul al nr str s r w art ust pkt poz godz min sek tel dr prof mgr inż hab im ww wg zob por rys tab rozdz zał lit '
    'e.g i.e etc vs approx fig eq no mr mrs ms st vol pp p ch sec z.b bzw ca ggf usw abb nr. abs bspw u.a d.h ej pág núm art. sr sra ud'.split())
END_RE = re.compile(r'[.!?…]+["”»)\]]*\s+')
RELATION = re.compile(r'[=≈≤≥∝→⇒≡]|\\\(')
BULLET = re.compile(r'\s*(?:[-•*–▪◦‣]|\(?\d{1,2}[.)]|[a-z]\))\s+')
WORDS = re.compile(r'[^\W\d_]{3,}')


def squeezed(text):
    return ''.join(text.split())


def formula_line(line):
    found = RELATION.search(line)
    return bool(found) and len(line) < 100 and len(WORDS.findall(line)) <= 3


def line_spans(text):
    made, place, last = [], 0, ''
    for line in text.split('\n'):
        start, place = place, place + len(line) + 1
        if not line.strip():
            last = ''
            continue
        alone = formula_line(line) or formula_line(last)
        wrapped = made and last and not alone and not BULLET.match(line) and not last.rstrip().endswith(ENDS) and (len(last) > WRAPPED or line.strip()[:1].islower())
        if wrapped:
            made[-1] = (made[-1][0], start + len(line))
        else:
            made.append((start, start + len(line)))
        last = line
    return made


def ends_here(text, start, found):
    if found[0].lstrip('…!?')[:1] != '.' and found[0][0] != '.':
        return True
    before = text[start:found.start()].rpartition(' ')[2].rpartition('\n')[2].lstrip('("„').casefold()
    after = text[found.end():found.end() + 1]
    return not (before in SHORTCUTS or len(before) == 1 and before.isalpha() or before.isdigit() and len(before) < 3 or after.islower())


def spans(text):
    made = []
    for low, high in line_spans(text):
        start = low
        for found in END_RE.finditer(text, low, high):
            if ends_here(text, start, found):
                made.append((start, found.end()))
                start = found.end()
        made.append((start, high))
    trimmed = []
    for start, end in made:
        bullet = BULLET.match(text, start, end)
        start = bullet.end() if bullet else start
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            trimmed.append((start, end))
    return trimmed
