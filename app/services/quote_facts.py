import itertools
import re
import unicodedata
from difflib import SequenceMatcher

NEGATIONS = frozenset((
    'nie nigdy zaden zadna zadne zadnego zadnej zadnych zadnym bez ani brak nic nikt '
    'not no never without none nor neither cannot nothing nobody '
    'nicht nichts kein keine keinen keinem keiner keines niemals ohne weder '
    'nunca jamas sin ni ningun ninguna ninguno tampoco nada').split())
NEGATIVE_PREFIXES = frozenset('nie bez un in im ir il dis des non a anti anty'.split())
TURNING = frozenset('nie nigdy not never cannot nicht no nunca'.split())
NEVER_NEGATED = frozenset('i oraz a ale lub tylko and but or only und aber oder nur y pero o solo'.split())
MONTHS = tuple(re.compile(pattern) for pattern in (
    r'stycz\w*|sty|januar[sy]?|january|jan|janner|enero|ene|janvier|janv|gennaio|gen|ledna|leden|січ\w*',
    r'lut(?:y|ego|ym)|lut|februar[sy]?|february|feb|febrero|fevrier|fevr|febbraio|unora?|лют\w*',
    r'mar(?:zec|ca|cu)|mar|march|maerz|marz|mrz|marzo|mars|brez(?:na|en)|берез\w*',
    r'kwie(?:cien|tni\w+)|kwi|april|apr|abril|abr|avril|avr|aprile|dub(?:na|en)|квіт\w*|квит\w*',
    r'maj(?:a|u|em)?|may|mai|mayo|maggio|mag|kvet(?:na|en)|трав\w*',
    r'czerw(?:iec|ca|cu)|cze|june|jun|juni|junio|juin|giugno|giu|cerv(?:na|en)|черв\w*',
    r'lip(?:iec|ca|cu)|lip|july|jul|juli|julio|juillet|juil|luglio|lug|cerven(?:ce|ec)|лип\w*',
    r'sierp(?:ien|ni\w+)|sie|august|aug|agosto|ago|aout|srp(?:na|en)|серп\w*',
    r'wrze(?:sien|sni\w+)|wrz|september|sept?|septiembre|setiembre|septembre|settembre|set|zari|верес\w*',
    r'pazdziernik\w*|paz|october|oct|oktober|okt|octubre|octobre|ottobre|ott|rij(?:na|en)|жовт\w*',
    r'listopad\w*|lis|november|nov|noviembre|novembre|листопад\w*',
    r'grud(?:zien|ni\w+)|gru|december|dec|dezember|dez|diciembre|dic|decembre|dicembre|prosin(?:ce|ec)|груд\w*',
))
ROMAN = ('I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII')
DAY_FIRST_RE = re.compile(r'(?<!\d)(\d{1,2})(\s*[./-]\s*|\s)(\d{1,2})(?:\2)(\d{4}|\d{2})(?!\d)')
YEAR_FIRST_RE = re.compile(r'(?<!\d)(\d{4})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)')
SPAN_RE = re.compile(r'(?<!\d)(\d{1,2})\.?\s*(?:[-\u2013]|do|to|bis|al?|y|i|und|and)\s*\d{1,2}\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4}|\d{2})(?!\d)', re.I)
SHORT_RE = re.compile(r'(?<!\d)(\d{1,2})[./](\d{1,2})\.?(?=\s*[-\u2013]|\s+(?:do|to|bis|al?|i|y|und|and)\s)', re.I)
DAY_THEN_MONTH_RE = re.compile(r'(?:st|nd|rd|th|go|er)?[\s.,º°-]*(?:(?:de|of)\s+)?', re.I)
MONTH_THEN_DAY_RE = re.compile(r'[\s.,-]*(?:the\s+)?', re.I)
PIECE_RE = re.compile(r'\d+|[^\W\d_]+')
COUNTED = {word: number for number, group in enumerate((
    'dwa dwie dwoch dwaj two zwei dos', 'trzy trzech trzej three drei tres', 'cztery czterech four vier cuatro', 'piec pieciu five funf cinco',
    'szesc szesciu six sechs seis', 'siedem siedmiu seven sieben siete', 'osiem osmiu eight acht ocho', 'dziewiec dziewieciu nine neun nueve',
    'dziesiec dziesieciu zehn diez',
), 2) for word in group.split()}
UNITS = {word: group.split()[0] for group in (
    'mln milion miliony milionow million millions millionen millon millones mio', 'mld miliard miliardy miliardow billion billions milliarde milliarden mrd bn',
    'tys tysiac tysiace tysiecy thousand tausend mil', 'zl pln zlotych zlote zloty', 'eur euro euros', 'usd dolarow dollars dollar', 'ug µg μg mcg', 'mg', 'g', 'kg', 'ml', 'l',
    'mm', 'cm', 'm', 'km', 'nm', 'mv', 'v', 'kv', 'ma', 'kw', 'w', 'mw',
) for word in group.split()}
LINKING = ('de', 'del', 'of')
SPLIT_WORD_RE = re.compile(r'(?<=[^\W\d_])[-\u00ad]\s*\n\s*(?=[^\W\d_])|\u00ad')
TOKEN_RE = re.compile(
    r"(?P<date>(?<!\d)\d{1,2}([./-])\d{1,2}\2\d{4}(?!\d))|(?P<iso>(?<!\d)\d{4}-\d{2}-\d{2}(?!\d))"
    r"|(?P<number>(?:(?<![^\s(\[])[-\u2212\u2013](?=\d))?(?:\d{1,3}(?:[ \u00a0\u2009\u202f]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,'’]\d+)*))"
    r"|(?P<contraction>[^\W\d_]+n['’]t\b)|(?P<word>[^\W\d_]+)", re.I)
MISREAD = str.maketrans('ol', '01')
MARGIN = 20
TRIES = 4


def plain_word(word):
    folded = unicodedata.normalize('NFKD', word.casefold().replace('ł', 'l'))
    return ''.join(char for char in folded if not unicodedata.combining(char))


def month_of(word):
    word = '' if word.casefold() == 'się' else plain_word(word)
    return next((number for number, pattern in enumerate(MONTHS, 1) if pattern.fullmatch(word)), None)


def same_year(text, year):
    return text == str(year) or len(text) == 2 and int(text) == year % 100


def numeric_days(quote):
    for match in YEAR_FIRST_RE.finditer(quote):
        yield match[3], match[2], match[1]
    rest = YEAR_FIRST_RE.sub(' ', quote)
    for match in DAY_FIRST_RE.finditer(rest):
        swapped = '/' in match[2] and int(match[3]) > 12
        yield (match[3], match[1], match[4]) if swapped else (match[1], match[3], match[4])
    for match in SPAN_RE.finditer(rest):
        yield match[1], match[2], match[3]
    for match in SHORT_RE.finditer(rest):
        yield match[1], match[2], None


def named_days(quote):
    pieces = list(PIECE_RE.finditer(quote))
    months = {index: month_of(piece[0]) for index, piece in enumerate(pieces) if month_of(piece[0])}
    months.update({
        index: ROMAN.index(piece[0]) + 1 for index, piece in enumerate(pieces[1:-1], 1)
        if piece[0] in ROMAN and pieces[index - 1][0].isdigit() and pieces[index + 1][0].isdigit()
    })
    for index, piece in enumerate(pieces):
        if not piece[0].isdigit() or len(piece[0]) > 2 or not months:
            continue
        later = min((other for other in months if other > index), default=None)
        earlier = max((other for other in months if other < index), default=None)
        follows = later is not None and DAY_THEN_MONTH_RE.fullmatch(quote, piece.end(), pieces[later].start())
        precedes = earlier is not None and MONTH_THEN_DAY_RE.fullmatch(quote, pieces[earlier].end(), piece.start())
        chosen = earlier if later is None or precedes and not follows else later
        yield piece[0], months[chosen], None


def shows_date(day, quote):
    if not any(same_year(number, day.year) for number in re.findall(r'\d+', quote)):
        return False
    return any(
        int(number) == day.day and int(month) == day.month and (year is None or same_year(year, day.year))
        for number, month, year in itertools.chain(numeric_days(quote), named_days(quote)))


def number_key(text):
    sign = '-' if text[0] in '-\u2212\u2013' else ''
    parts = re.split(r'[.,]', re.sub(r"[^\d.,]", '', text))
    if len(parts) > 1 and len(parts[0]) <= 3 and parts[0][0] != '0' and all(len(part) == 3 for part in parts[1:]):
        parts = [''.join(parts)]
    if len(parts) == 1 or all(len(part) == 3 for part in parts[1:-1]):
        whole, rest = (''.join(parts), '') if len(parts) == 1 else (''.join(parts[:-1]), parts[-1].rstrip('0'))
        return f'#{sign}{whole.lstrip("0") or "0"}{"." if rest else ""}{rest}'
    return f'#{sign}{".".join(parts)}'


def dated(day, month, year):
    return [(f'#{int(day)}', day), (f'@{int(month)}', month), (f'#{int(year)}', year)]


def tokens(text):
    found, words = [], []
    for match in TOKEN_RE.finditer(SPLIT_WORD_RE.sub('', text)):
        kind, value = match.lastgroup, match.group()
        parts = re.split(r'\D', value) if kind in ('date', 'iso') else []
        if kind == 'date' and 1 <= int(parts[1]) <= 12:
            found += dated(*parts)
        elif kind == 'iso':
            found += dated(*reversed(parts))
        elif kind in ('date', 'number'):
            found.append((number_key(value), re.sub(r"[\s'’]", '', value).replace(',', '.')))
        else:
            word = plain_word(value)
            key = '!' if kind == 'contraction' or word in NEGATIONS else f'#{COUNTED[word]}' if word in COUNTED else word
            found.append((key, word))
        words += [value] * (len(found) - len(words))
    counted = [key[0] == '#' and raw[-1].isdigit() for key, raw in found]
    for index, (key, raw) in enumerate(found):
        if not key.isalpha():
            continue
        before = index - 1 - (index > 1 and found[index - 1][1] in LINKING)
        after = index + 1 + (index + 2 < len(found) and found[index + 1][1] in LINKING)
        beside = before >= 0 and counted[before] or after < len(found) and counted[after]
        if beside and month_of(words[index]):
            found[index] = f'@{month_of(words[index])}', raw
        elif index and counted[index - 1] and raw in UNITS:
            found[index] = f'~{UNITS[raw]}', raw
    return found


def negated(first, second):
    short, long = sorted((first, second), key=len)
    if len(short) < 4 or not short.isalpha() or not long.isalpha():
        return False
    core = short[:max(4, len(short) - 2)]
    return any(long.startswith(prefix + core) and not short.startswith(prefix + core) for prefix in NEGATIVE_PREFIXES)


def is_number(key):
    return key[0] in '#@'


def spelled(found):
    return ''.join(raw for _key, raw in found).translate(MISREAD)


def appears(item, found):
    return any(item[0] == key for key, _raw in found) or any(
        spelled([item]) == spelled(found[begin:stop]) for begin, stop in itertools.combinations(range(len(found) + 1), 2) if stop - begin <= 4)


def agrees(quote, source):
    asked, given = tokens(quote), tokens(source)
    asked_keys, given_keys = [key for key, _raw in asked], [key for key, _raw in given]
    for tag, start, end, begin, stop in SequenceMatcher(None, asked_keys, given_keys, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        first, last, size = start == 0, end == len(asked), end - start
        if not size:
            if first or last:
                continue
            beside_number = is_number(asked_keys[end]) or asked_keys[end][0] == '~'
            if '!' in given_keys[begin:stop] or beside_number and any(map(is_number, given_keys[begin:stop])):
                return False
            continue
        if first and not last:
            begin = max(begin, stop - size)
        elif last and not first:
            stop = min(stop, begin + size)
        wanted, present = asked_keys[start:end], given_keys[begin:stop]
        if spelled(asked[start:end]) == spelled(given[begin:stop]):
            continue
        if any(is_number(item[0]) and not appears(item, given[begin:stop]) for item in asked[start:end]) or wanted.count('!') != present.count('!'):
            return False
        if present and wanted[0][0] == present[0][0] == '~' and wanted[0] != present[0]:
            return False
        if any(negated(one, other) for one, other in itertools.product(wanted, present)):
            return False
    return True


def letters_of(text):
    pairs = [(char, index) for index, original in enumerate(text) for char in original.casefold() if char.isalnum()]
    return ''.join(char for char, _index in pairs), [index for _char, index in pairs]


def inside(text, index):
    if not 0 < index < len(text):
        return False
    before, after = text[index - 1], text[index]
    if before.isalnum() and after.isalnum():
        return True
    return index > 1 and before in '.,' and after.isdigit() and text[index - 2].isdigit() or \
        after in '.,' and before.isdigit() and text[index + 1:index + 2].isdigit()


def whole_words(text, start, end):
    while inside(text, start):
        start -= 1
    while inside(text, end):
        end += 1
    if start and text[start - 1] in '-\u2212\u2013' and text[start].isdigit() and (start == 1 or text[start - 2] in ' \n(['):
        start -= 1
    return start, end


def cut_from_negation(text, start, quote):
    before = re.search(r'([^\W\d_]+)[^\S\n]+$', text[:start])
    first = re.match(r'\W*([^\W\d_]+)', quote)
    return bool(before and first) and plain_word(before.group(1)) in TURNING and plain_word(first.group(1)) not in NEVER_NEGATED | NEGATIONS


def stated(quote, text):
    needle, _places = letters_of(quote)
    haystack, places = letters_of(text)
    at = haystack.find(needle) if needle else -1
    while at >= 0:
        start, end = whole_words(text, places[at], places[at + len(needle) - 1] + 1)
        if not cut_from_negation(text, start, quote) and agrees(quote, text[start:end]):
            return True
        at = haystack.find(needle, at + 1)
    return False


def nearly_stated(quote, text, share):
    needle, _places = letters_of(quote)
    haystack, places = letters_of(text)
    matcher = SequenceMatcher(None, needle, haystack, autojunk=False)
    ranges, room = [(0, len(haystack))], len(needle) // 2 + MARGIN
    for _try in range(TRIES):
        found = [(matcher.find_longest_match(0, len(needle), begin, stop), begin, stop) for begin, stop in ranges]
        best, begin, stop = max(found, key=lambda item: item[0].size, default=(None, 0, 0))
        if not best or best.size < len(needle) * share:
            return 0
        first, last = max(0, best.b - best.a - room), min(len(haystack), best.b - best.a + len(needle) + room) - 1
        start, end = whole_words(text, places[first], places[last] + 1)
        if agrees(quote, text[start:end]):
            return best.size
        ranges = [span for span in ranges if span != (begin, stop)] + [span for span in ((begin, best.b), (best.b + best.size, stop)) if span[1] - span[0] >= len(needle) * share]
    return 0
