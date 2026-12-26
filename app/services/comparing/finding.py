import re
from collections import defaultdict
from difflib import SequenceMatcher

from .align import aligned, matches
from .words import boxes_of

MAX_CHANGES = 2000
JOIN_WORDS = 2
MOVED_WORDS = 6
CONTEXT = 6
ANCHOR_STEP = 25
MOVED_SHARE = 0.7
MOVED_GAP = 4
SHINGLE = 3
ENDS = ('.', ':', ';', '!', '?')
MARKER = re.compile(r'(?:\(?\d{1,3}(?:\.\d{1,3})*[.)]|\(?[a-zA-Z]\)|\(?[ivxIVX]{1,5}[.)]|[•·▪◦●■□○*–—-])')
SECTION = '§'
UNIT = re.compile(r'(?:%|‰|zł\w*|PLN|EUR|USD|GBP|CHF|€|\$|£|euro\w*|dni\w*|dzie[nń]|tygod\w+|miesi\w+|lat\w*|rok\w*|godz\w*|days?|weeks?|months?|years?|hours?|Tag\w*|Woche\w*|Monat\w*|Jahr\w*|Stunde\w*|d[ií]as?|semanas?|mes(?:es)?|años?|horas?)[.,;:)]*', re.I)
GROUP = re.compile(r'\d{3}(?:[.,]\d+)?[%.,;:)]*')
HEAD = re.compile(r'[(-]?\d{1,3}')
ACCOUNT = re.compile(r'(?:[A-Z]{2})?\d{2}|\d{4}[.,;)]?')
PAD = 0.012
CROP_HEIGHT = 0.24
AROUND = 0.03


def text_of(words):
    return ' '.join(word.text for word in words)


def keys_of(words):
    return [word.key for word in words]


def squashed(words):
    return re.sub(r'[\s\u00ad\u2010-]+', '', ''.join(word.key for word in words))


def without_same_end(before, after):
    while len(before) > 1 and len(after) > 1 and before[-1] == after[-1] and before[-1] in '.,;:' and (before[-2] != '.' or after[-2] != '.'):
        before, after = before[:-1], after[:-1]
    return before, after


def numbers_of(words):
    return re.findall(r'(?<![\w.,])-\d+|\d+', re.sub(r'(?<=\d) (?=\d{3}(?!\d))', '', ' '.join(keys_of(words))))


def starts_paragraph(words, index):
    word = words[index]
    if index == 0 or words[index - 1].cell != word.cell:
        return True
    return words[index - 1].line != word.line and words[index - 1].key.endswith(ENDS)


def marker_end(words, index):
    if index >= len(words) or not starts_paragraph(words, index):
        return index
    if words[index].key == SECTION and index + 1 < len(words) and re.fullmatch(r'\d{1,3}\w?[.:]', words[index + 1].key):
        return index + 2
    return index + 1 if MARKER.fullmatch(words[index].key) else index


def gaps_of(pairs, left_size, right_size):
    i = j = 0
    for a, b in [*pairs, (left_size, right_size)]:
        if a > i or b > j:
            yield [i, a, j, b]
        i, j = a + 1, b + 1


def moved_blocks(gaps, left, right):
    lost = [(i, a) for i, a, _j, _b in gaps if a - i >= MOVED_WORDS]
    gained = [(j, b) for _i, _a, j, b in gaps if b - j >= MOVED_WORDS]
    places = defaultdict(set)
    for number, (start, end) in enumerate(gained):
        for index in range(start, end - SHINGLE + 1):
            places[tuple(right[index:index + SHINGLE])].add(number)
    found = []
    for start, end in lost:
        for number in {number for index in range(start, end - SHINGLE + 1) for number in places.get(tuple(left[index:index + SHINGLE]), ())}:
            begin, finish = gained[number]
            groups = []
            for a, b, size in SequenceMatcher(None, left[start:end], right[begin:finish], autojunk=False).get_matching_blocks():
                if not size:
                    continue
                last = groups[-1][-1] if groups else None
                if last and a - last[0] - last[2] <= MOVED_GAP and b - last[1] - last[2] <= MOVED_GAP:
                    groups[-1].append((a, b, size))
                else:
                    groups.append([(a, b, size)])
            for group in groups:
                size = sum(block[2] for block in group)
                (a, b, _), (c, d, last) = group[0], group[-1]
                if size >= MOVED_WORDS and size >= MOVED_SHARE * max(c + last - a, d + last - b):
                    found.append((size, start + a, start + c + last, begin + b, begin + d + last, [(start + a + step, begin + b + step) for a, b, size in group for step in range(size)]))
    chosen = []
    for size, i, a, j, b, pairs in sorted(found, key=lambda item: -item[0]):
        if all((a <= other[0] or i >= other[1]) and (b <= other[2] or j >= other[3]) for other in chosen):
            chosen.append((i, a, j, b, pairs))
    return chosen


def left_over(start, end, taken):
    pieces = []
    for first, last in sorted(taken):
        if first >= end or last <= start:
            continue
        if first > start:
            pieces.append((start, first))
        start = max(start, last)
    if start < end:
        pieces.append((start, end))
    return pieces


def without_moved(gaps, blocks):
    left, right = [(i, a) for i, a, _j, _b, _pairs in blocks], [(j, b) for _i, _a, j, b, _pairs in blocks]
    for i, a, j, b in gaps:
        first, second = left_over(i, a, left), left_over(j, b, right)
        if first == ([(i, a)] if a > i else []) and second == ([(j, b)] if b > j else []):
            yield [i, a, j, b]
            continue
        if len(first) == len(second) == 1:
            yield [*first[0], *second[0]]
            continue
        yield from ([start, end, j, j] for start, end in first)
        yield from ([a, a, start, end] for start, end in second)


def together(changes, left, right):
    found = []
    for i, a, j, b in sorted(changes, key=lambda item: (item[2], item[0])):
        last = found[-1] if found else None
        gap = i - last[1] if last else 0
        if last and 0 < gap <= JOIN_WORDS and gap == j - last[3] and gap < min(max(a - i, b - j), max(last[1] - last[0], last[3] - last[2])):
            middle = left[last[1]:i]
            whole = left[last[1] - 1:i + 1] if last[1] and i < len(left) else middle
            if len({word.cell for word in whole}) == 1 and not any(word.key.endswith(ENDS) for word in middle):
                last[1], last[3] = a, b
                continue
        found.append([i, a, j, b])
    return found


def by_cells(change, left, right):
    i, a, j, b = change
    def pieces(words, start, end):
        cuts = [index for index in range(start + 1, end) if words[index].cell != words[index - 1].cell]
        return list(zip([start, *cuts], [*cuts, end]))
    if a == i or b == j:
        return [change]
    first, second = pieces(left, i, a), pieces(right, j, b)
    if len(first) == 1 or len(first) != len(second) or any(left[one[0]].cell is None or right[two[0]].cell is None for one, two in zip(first, second)):
        return [change]
    return [[*one, *two] for one, two in zip(first, second)]


def by_paragraphs(change, left, right):
    i, a, j, b = change
    if a == i or b == j or starts_paragraph(left, i) or starts_paragraph(right, j):
        return [change]
    first, second = (next((index for index in range(start + 1, end) if starts_paragraph(words, index)), end) for words, start, end in ((left, i, a), (right, j, b)))
    rest = [first, a, second, b]
    return [[i, first, j, second], *([rest] if a > first or b > second else [])]


def without_same_ends(change, left, right):
    i, a, j, b = change
    while i < a and j < b and left[i].key == right[j].key:
        i, j = i + 1, j + 1
    while i < a and j < b and left[a - 1].key == right[b - 1].key:
        a, b = a - 1, b - 1
    return [i, a, j, b]


def tidy(found, left, right):
    one, two = keys_of(left), keys_of(right)
    for number, (i, a, j, b) in enumerate(found):
        before = found[number - 1] if number else (0, 0, 0, 0)
        after = found[number + 1] if number + 1 < len(found) else (len(left), 0, len(right), 0)
        room = min(i - before[1], j - before[3]), min(after[0] - a, after[2] - b)
        if min(room) < 0:
            continue
        if i == a:
            start, end = aligned(two, j, b, j - room[0], b + room[1])
            if one[min(i, i + start - j):max(i, i + start - j)] == two[min(j, start):max(j, start)]:
                found[number] = [i + start - j, a + start - j, start, end]
        elif j == b:
            start, end = aligned(one, i, a, i - room[0], a + room[1])
            if two[min(j, j + start - i):max(j, j + start - i)] == one[min(i, start):max(i, start)]:
                found[number] = [start, end, j + start - i, b + start - i]
    return found


def whole_values(change, left, right, low, high):
    i, a, j, b = change
    same = lambda one, two: left[one].key == right[two].key and left[one].cell == left[min(max(i, 0), len(left) - 1)].cell
    first = lambda: [words[start].key for words, start, end in ((left, i, a), (right, j, b)) if end > start]
    last = lambda: [words[end - 1].key for words, start, end in ((left, i, a), (right, j, b)) if end > start]
    before, after = lambda: i - 1 >= low[0] and j - 1 >= low[1] and same(i - 1, j - 1), lambda: a < high[0] and b < high[1] and same(a, b)
    accounts = lambda index: sum(bool(ACCOUNT.fullmatch(word.key)) for word in left[max(0, index - 3):index + 4]) >= 4
    while before() and (any(GROUP.fullmatch(key) for key in first()) and HEAD.fullmatch(left[i - 1].key) or any(ACCOUNT.fullmatch(key) for key in first()) and ACCOUNT.fullmatch(left[i - 1].key) and accounts(i - 1)):
        i, j = i - 1, j - 1
    while after() and (any(HEAD.fullmatch(key) for key in last()) and GROUP.fullmatch(left[a].key) or any(ACCOUNT.fullmatch(key) for key in last()) and ACCOUNT.fullmatch(left[a].key) and accounts(a)):
        a, b = a + 1, b + 1
    if after() and UNIT.fullmatch(left[a].key) and any(key[-1:].isdigit() for key in last()):
        a, b = a + 1, b + 1
    return [i, a, j, b]


def place_of(words, index):
    if not words:
        return {'page': 0, 'y': 0}
    page, box = words[min(index, len(words) - 1)].places[0]
    return {'page': page, 'y': box[1]}


def crop_of(words, start, end):
    if not words:
        return None
    if end > start:
        chosen = words[start:end]
    else:
        chosen = words[max(0, start - 1):start + 1]
    page = chosen[0].places[0][0]
    boxes = [box for word in chosen for number, box in word.places if number == page]
    top, bottom = min(box[1] for box in boxes), max(box[3] for box in boxes)
    space = PAD if end > start else AROUND
    return {'page': page, 'box': [0.03, round(max(0, top - space), 4), 0.97, round(min(1, min(bottom, top + CROP_HEIGHT) + space), 4)]}


def cell_name(text, word):
    page, table, row, column = word.cell
    head = text.heads.get(f'{page} {table} 0 {column}', '') if row else ''
    names = [text.heads.get(f'{page} {table} {row} {other}', '') for other in (0, 1) if other < column]
    name = next((name for name in reversed(names) if any(sign.isalpha() for sign in name)), '')
    return ' · '.join(filter(None, (name, head)))


class Finder:
    def __init__(self, left, right, check=lambda: None):
        self.left, self.right, self.check = left, right, check
        self.pairs = []

    def item(self, kind, change, **more):
        (i, a, j, b), left, right = change, self.left.words, self.right.words
        context = left[max(0, i - CONTEXT):i] if i else right[max(0, j - CONTEXT):j]
        before, after = without_same_end(text_of(left[i:a]), text_of(right[j:b]))
        owner, word = next(((text, words[start]) for text, words, start, end in ((self.right, right, j, b), (self.left, left, i, a)) if end > start and words[start].cell), (None, None))
        return {
            'kind': kind, 'before': before, 'after': after, 'context': text_of(context), 'following': text_of(left[a:a + CONTEXT]),
            'left': boxes_of(left[i:a]), 'right': boxes_of(right[j:b]), 'left_at': place_of(left, i), 'right_at': place_of(right, j),
            'left_crop': crop_of(left, i, a), 'right_crop': crop_of(right, j, b), 'cell': cell_name(owner, word) if word else '', 'span': [i, a, j, b], **more,
        }

    def plain(self, change):
        i, a, j, b = change
        return self.item('changed' if a > i and b > j else 'removed' if a > i else 'added', change)

    def layout_kind(self, change):
        (i, a, j, b), left, right = change, self.left.words, self.right.words
        if self.only_markers(change):
            return 'numbering'
        if a > i and b > j and squashed(left[i:a]) == squashed(right[j:b]) and numbers_of(left[i:a]) == numbers_of(right[j:b]):
            return 'spacing'
        return ''

    def only_markers(self, change):
        i, a, j, b = change
        for words, start, end in ((self.left.words, i, a), (self.right.words, j, b)):
            if end == start:
                continue
            begin = start - 1 if start and words[start - 1].key == SECTION else start
            if marker_end(words, begin) != end:
                return False
        return True

    def inside_move(self, block):
        i, a, j, b, pairs = block
        found, one, two = [], i, j
        for x, y in [*pairs, (a, b)]:
            if x > one or y > two:
                found.append([one, x, two, y])
            one, two = x + 1, y + 1
        return found

    def changes(self):
        left, right = self.left.words, self.right.words
        one, two = keys_of(left), keys_of(right)
        self.pairs = matches(one, two, self.check)
        gaps = list(gaps_of(self.pairs, len(left), len(right)))
        blocks = moved_blocks(gaps, one, two)
        found = together(without_moved(gaps, blocks), left, right)
        found = [without_same_ends(piece, left, right) for change in tidy(found, left, right) for part in by_cells(change, left, right) for piece in by_paragraphs(part, left, right)]
        items = [self.item('moved', block[:4]) for block in blocks]
        for number, change in enumerate(found):
            low = (found[number - 1][1], found[number - 1][3]) if number else (0, 0)
            high = (found[number + 1][0], found[number + 1][2]) if number + 1 < len(found) else (len(left), len(right))
            items += self.named(change, low, high)
        for block in blocks:
            for change in self.inside_move(block):
                items += self.named(change, (block[0], block[2]), (block[1], block[3]))
        return items + self.edges()

    def named(self, change, low, high):
        kind = self.layout_kind(change)
        return [self.item(kind, change)] if kind else [self.plain(whole_values(change, self.left.words, self.right.words, low, high))]

    def edges(self):
        waiting, found = list(self.right.edges), []
        for line in self.left.edges:
            twin = max(waiting, key=lambda other: SequenceMatcher(None, keys_of(line), keys_of(other), autojunk=False).ratio(), default=None)
            if twin and SequenceMatcher(None, keys_of(line), keys_of(twin), autojunk=False).ratio() >= 0.5:
                waiting.remove(twin)
                blocks = SequenceMatcher(None, keys_of(line), keys_of(twin), autojunk=False).get_opcodes()
                found += [self.edge(line[i:a], twin[j:b], line, twin) for name, i, a, j, b in blocks if name != 'equal']
            else:
                found.append(self.edge(line, [], line, None))
        return found + [self.edge([], line, None, line) for line in waiting]

    def edge(self, before, after, line, twin):
        at = lambda words: {'page': words[0].places[0][0], 'y': words[0].places[0][1][1]} if words else None
        crop = lambda words: crop_of(words, 0, len(words)) if words else None
        kind = 'changed' if before and after else 'removed' if before else 'added'
        return {
            'kind': kind, 'before': text_of(before), 'after': text_of(after), 'context': '', 'following': '', 'left': boxes_of(before), 'right': boxes_of(after),
            'left_at': at(line) or at(twin), 'right_at': at(twin) or at(line), 'left_crop': crop(line), 'right_crop': crop(twin), 'cell': '', 'span': None, 'edge': True, 'lone': not line or not twin,
            'words': [before, after],
        }


def kept_places(finder):
    left, right = finder.left.words, finder.right.words
    return [{'left': place_of(left, i), 'right': place_of(right, j)} for i, j in finder.pairs[::ANCHOR_STEP]]


def in_order(items):
    return sorted(items, key=lambda item: (item['right_at']['page'], item['right_at']['y']))


def described(finder):
    size = len(finder.left.words) + len(finder.right.words)
    return {'same': round(2 * len(finder.pairs) / (size or 1), 3), 'anchors': kept_places(finder)}
