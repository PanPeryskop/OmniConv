import re
import unicodedata
from collections import Counter

LETTERS = 'ąćęłńóśźżäöüßáéíñúàâçèêëîïôùûœæčďěňřšťůýžőű'
LOCAL = set(LETTERS + LETTERS.upper())
ALPHABETS = tuple(set(letters) for letters in ('ąćęłńóśźż', 'äöüßé', 'áéíñóúü', 'àâçéèêëîïôùûœæ', 'áčďéěíňóřšťúůýžäľĺŕô', 'áéíóöőúüű', 'àèéìíòóù'))
COMMON = set().union(*ALPHABETS)
ALONE = set('±×÷µ¼½¾¬¦¤¶')
SIGNS = set('–—‘’‚“”„«»…•€£§°©®™×÷±²³½¼¾¿¡·µªº¹\u00a0\ufeff\u00ad−≤≥≠→←✓′″‑')
FREQUENT = set(' aeionrstzwlcdkum')
WORDS = re.compile(r'[^\W\d_]+')
ENCODINGS = ('cp1250', 'cp1252', 'iso8859_2', 'cp852', 'mac_latin2')
MISREAD = ('cp1250', 'cp1252', 'iso8859_2', 'latin-1', 'cp852')
SAMPLE = 200_000
SURE, CLEAR = 0.6, 1.5
UTF8_MARK, WIDE_MARKS = b'\xef\xbb\xbf', (b'\xff\xfe', b'\xfe\xff')


def plausible(text):
    if not text:
        return 0
    lower = text.lower()
    good = sum(letter.isascii() and letter.isprintable() or letter in LOCAL or letter in SIGNS or letter.isspace() for letter in lower)
    return (good + sum(letter in FREQUENT for letter in lower)) / (2 * len(text))


def oddness(text):
    text = text[:SAMPLE]
    local = Counter(letter for letter in text.lower() if letter in COMMON)
    odd = 0.7 * min(sum(count for letter, count in local.items() if letter not in alphabet) for alphabet in ALPHABETS)
    for index, letter in enumerate(text):
        if letter.isascii():
            odd += 5 * (ord(letter) < 32 and letter not in '\t\n\r\f' or letter == '\x7f')
            continue
        kind = unicodedata.category(letter)
        if letter.lower() in COMMON:
            odd += 0.05
        elif letter in LOCAL:
            odd += 0.7
        elif letter in SIGNS:
            before, after = text[index - 1:index], text[index + 1:index + 2]
            joined = before.isalpha() and after.isalpha() and letter not in "’‘'\u00ad·" or letter in ALONE and (before.isalpha() or after.isalpha())
            odd += 2 if joined else 0.3
        elif kind in ('Cc', 'Co', 'Cn') or letter == '\ufffd':
            odd += 6
        else:
            odd += 2
    for word in WORDS.findall(text):
        if not word.isascii() and len(word) > 1 and not word.isupper() and any(letter.isupper() for letter in word[1:]):
            odd += 2
    return odd


def looks_wide(data):
    sample = data[:4000]
    pairs = len(sample) // 2
    if pairs < 4 or len(data) % 2:
        return None
    even, uneven = sample[::2].count(0), sample[1::2].count(0)
    if uneven > pairs * 0.4 and even < pairs * 0.05:
        return 'utf-16-le'
    if even > pairs * 0.4 and uneven < pairs * 0.05:
        return 'utf-16-be'
    return None


def ranked(data):
    marks = []
    for encoding in ENCODINGS:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            text = data.decode(encoding, 'replace')
        marks.append((oddness(text), len(marks), encoding, text))
    return sorted(marks)


def decode(data):
    if data.startswith(WIDE_MARKS):
        return data.decode('utf-16', 'replace'), 'utf-16', True
    try:
        return data.decode('utf-8-sig'), 'utf-8', True
    except UnicodeDecodeError:
        pass
    marks = ranked(data)
    best = marks[0]
    today = next(mark for mark in marks if mark[2] == 'cp1250')
    other = next((mark for mark in marks[1:] if mark[3] != best[3]), None)
    sure = other is None or other[0] - best[0] >= SURE
    return (best[3], best[2], True) if sure else (today[3], 'cp1250', False)


def unmixed(text):
    before, best = oddness(text), None
    if before < CLEAR:
        return text, False
    for wrong in MISREAD:
        for right in ('utf-8', 'cp1250', 'iso8859_2', 'cp1252'):
            if wrong == right:
                continue
            try:
                fixed = text.encode(wrong).decode(right)
            except UnicodeError:
                continue
            mark = oddness(fixed)
            if best is None or mark < best[0]:
                best = mark, fixed
    if best and best[0] <= before * 0.25 and before - best[0] >= CLEAR:
        return best[1], True
    return text, False


def unmixed_lines(text):
    whole, changed = unmixed(text)
    if changed:
        return whole, text.count('\n') + 1
    lines, count = text.split('\n'), 0
    for index, line in enumerate(lines):
        lines[index], changed = unmixed(line)
        count += changed
    return '\n'.join(lines), count
