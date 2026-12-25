import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import pymupdf

MAX_CHANGES = 2000
SHINGLE = 3
WIDE_GAP = 6_000_000
JOIN_WORDS = 2
MOVED_WORDS = 6
MARGIN = 0.1
REPEATED = 0.5
CONTEXT = 6
ANCHOR_STEP = 25
SENTENCE_ENDS = tuple('.!?:;')
PICTURE_AREA = (0.01, 0.85)
PICTURE_SIDE = 24
PICTURE_DIFFERENCE = 10
SAME_SIGNS = str.maketrans({'“': '"', '”': '"', '„': '"', '’': "'", '‘': "'", '–': '-', '—': '-', '\u2212': '-', '\u00ad': '', '\u00a0': ' '})


def key_of(text):
    return unicodedata.normalize('NFKC', text).translate(SAME_SIGNS)


def share(rect, page):
    shown = rect * page.rotation_matrix
    shown.normalize()
    width, height = page.rect.width or 1, page.rect.height or 1
    return [round(shown.x0 / width, 4), round(shown.y0 / height, 4), round(shown.x1 / width, 4), round(shown.y1 / height, 4)]


def page_lines(page, number):
    lines = defaultdict(list)
    for x0, y0, x1, y1, text, block, line, _word in page.get_text('words'):
        if key_of(text).strip():
            lines[block, line].append((text, (number, share(pymupdf.Rect(x0, y0, x1, y1), page))))
    return list(lines.values())


def in_margin(line):
    boxes = [box for _text, (_page, box) in line]
    return max(box[3] for box in boxes) < MARGIN or min(box[1] for box in boxes) > 1 - MARGIN


def without_repeats(pages):
    texts, shapes = Counter(), Counter()
    shape = lambda line: re.sub(r'\d+', '#', ' '.join(key_of(text) for text, _place in line))
    full = lambda line: ' '.join(key_of(text) for text, _place in line)
    for lines in pages:
        margins = [line for line in lines if in_margin(line)]
        texts.update({full(line) for line in margins})
        shapes.update({shape(line) for line in margins})
    often, seen = max(3, len(pages) * REPEATED), set()
    for lines in pages:
        for line in lines:
            if in_margin(line):
                if shape(line) == '#' or (shapes[shape(line)] >= often and texts[full(line)] < often):
                    continue
                if texts[full(line)] >= often:
                    if full(line) in seen:
                        continue
                    seen.add(full(line))
            yield line


def words_of(doc, check=lambda: None):
    pages = []
    for number, page in enumerate(doc):
        check()
        pages.append(page_lines(page, number))
    found, open_word = [], None
    for line in without_repeats(pages):
        for position, (text, place) in enumerate(line):
            if open_word and position == 0 and text[:1].islower():
                before, places = found.pop()
                text, places = before.rstrip('-\u00ad\u2010') + text, [*places, place]
            else:
                places = [place]
            found.append((text, places))
        last = found[-1][0]
        open_word = len(last) > 2 and last[-1] in '-\u00ad\u2010' and last[-2].isalpha()
    return found


def anchors(left, right):
    def places(keys):
        seen = {}
        for index in range(len(keys) - SHINGLE + 1):
            shingle = tuple(keys[index:index + SHINGLE])
            seen[shingle] = None if shingle in seen else index
        return seen
    here, there = places(left), places(right)
    pairs = [(index, there[shingle]) for shingle, index in here.items() if index is not None and there.get(shingle) is not None]
    pairs.sort()
    tails, last, previous = [], [], [None] * len(pairs)
    for number, (_index, target) in enumerate(pairs):
        spot = bisect_left(tails, target)
        previous[number] = last[spot - 1] if spot else None
        tails[spot:spot + 1] = [target]
        last[spot:spot + 1] = [number]
    chain, number = [], last[-1] if last else None
    while number is not None:
        chain.append(pairs[number])
        number = previous[number]
    return chain[::-1]


def matches(left, right, check=lambda: None):
    pairs = []
    spots = [(-1, -1), *anchors(left, right), (len(left), len(right))]
    for (i, j), (next_i, next_j) in zip(spots, spots[1:]):
        if i >= 0:
            pairs.append((i, j))
        first, second = left[i + 1:next_i], right[j + 1:next_j]
        if not first or not second:
            continue
        check()
        crowded = len(first) * len(second) > WIDE_GAP
        for a, b, size in SequenceMatcher(None, first, second, autojunk=crowded).get_matching_blocks():
            pairs.extend((i + 1 + a + step, j + 1 + b + step) for step in range(size))
    return pairs


def spans(pairs, left_size, right_size):
    found = []
    i = j = 0
    for a, b in [*pairs, (left_size, right_size)]:
        if a > i or b > j:
            previous = found[-1] if found else None
            size = max(a - i, b - j)
            if previous and i - previous[1] <= JOIN_WORDS and i - previous[1] < min(size, max(previous[1] - previous[0], previous[3] - previous[2])):
                previous[1], previous[3] = a, b
            else:
                found.append([i, a, j, b])
        i, j = a + 1, b + 1
    return found


def aligned(keys, start, end, low, high):
    first = start
    while first > low and keys[first - 1] == keys[end - 1 - (start - first)]:
        first -= 1
    last = start
    while end + last - start < high and keys[last] == keys[end + last - start]:
        last += 1
    fits = [spot for spot in range(first, last + 1) if spot == 0 or keys[spot - 1][-1:] in SENTENCE_ENDS]
    chosen = min(fits, key=lambda spot: abs(spot - start)) if fits else start
    return chosen, end + chosen - start


def tidy(found, left, right):
    for number, (i, a, j, b) in enumerate(found):
        before = found[number - 1] if number else (0, 0, 0, 0)
        after = found[number + 1] if number + 1 < len(found) else (len(left), 0, len(right), 0)
        room = min(i - before[1], j - before[3]), min(after[0] - a, after[2] - b)
        if i == a:
            start, end = aligned(right, j, b, j - room[0], b + room[1])
            found[number] = [i + start - j, a + start - j, start, end]
        elif j == b:
            start, end = aligned(left, i, a, i - room[0], a + room[1])
            found[number] = [start, end, j + start - i, b + start - i]
    return found


def boxes(words):
    found = []
    for _text, places in words:
        for page, box in places:
            last = found[-1] if found else None
            if last and last['page'] == page and abs(last['box'][1] - box[1]) < 0.006 and -0.01 < box[0] - last['box'][2] < 0.03:
                last['box'] = [last['box'][0], min(last['box'][1], box[1]), box[2], max(last['box'][3], box[3])]
            else:
                found.append({'page': page, 'box': list(box)})
    return found


def text_of(words):
    return ' '.join(text for text, _places in words)


def spot(words, index):
    if not words:
        return {'page': 0, 'y': 0}
    page, box = words[min(index, len(words) - 1)][1][0]
    return {'page': page, 'y': box[1]}


def change(kind, before, after, start, target, words, others):
    context = text_of(words[max(0, start - CONTEXT):start]) if start else text_of(others[max(0, target - CONTEXT):target])
    return {
        'kind': kind, 'before': text_of(before), 'after': text_of(after), 'context': context,
        'left': boxes(before), 'right': boxes(after), 'left_at': spot(words, start), 'right_at': spot(others, target),
    }


def moved(changes):
    lost = {key_of(item['before']): item for item in changes if item['kind'] == 'removed' and len(item['before'].split()) >= MOVED_WORDS}
    result, taken = [], set()
    for item in changes:
        origin = lost.get(key_of(item['after'])) if item['kind'] == 'added' else None
        if origin and id(origin) not in taken:
            taken.add(id(origin))
            result.append({**item, 'kind': 'moved', 'before': origin['before'], 'left': origin['left'], 'left_at': origin['left_at']})
        else:
            result.append(item)
    return [item for item in result if id(item) not in taken]


def picture_look(page, box):
    look = page.get_pixmap(clip=box, matrix=pymupdf.Matrix(PICTURE_SIDE / box.width, PICTURE_SIDE / box.height), colorspace=pymupdf.csGRAY, alpha=False)
    rows = [look.samples[row * look.stride:row * look.stride + PICTURE_SIDE] for row in range(min(PICTURE_SIDE, look.height))]
    return b''.join(row.ljust(PICTURE_SIDE, b'\xff') for row in rows).ljust(PICTURE_SIDE ** 2, b'\xff')


def pictures(doc, check):
    found = []
    for number, page in enumerate(doc):
        check()
        area = abs(page.rect.width * page.rect.height) or 1
        for info in page.get_image_info():
            box = pymupdf.Rect(info['bbox']) & page.cropbox
            if not box.is_empty and PICTURE_AREA[0] < box.width * box.height / area < PICTURE_AREA[1]:
                found.append({'page': number, 'box': share(box, page), 'look': picture_look(page, box), 'shape': box.width / box.height})
    return found


def same_picture(one, other):
    if abs(one['shape'] - other['shape']) > 0.1 * max(one['shape'], other['shape']):
        return False
    return sum(abs(a - b) for a, b in zip(one['look'], other['look'], strict=True)) / PICTURE_SIDE ** 2 < PICTURE_DIFFERENCE


def picture_changes(left, right):
    waiting, changes = list(right), []
    for picture in left:
        twin = next((other for other in waiting if same_picture(picture, other)), None)
        if twin:
            waiting.remove(twin)
        else:
            changes.append(('picture_removed', picture))
    changes += [('picture_added', picture) for picture in waiting]
    result = []
    for kind, picture in changes:
        place = {'page': picture['page'], 'box': picture['box']}
        at = {'page': picture['page'], 'y': picture['box'][1]}
        gone = kind == 'picture_removed'
        result.append({'kind': kind, 'before': '', 'after': '', 'context': '', 'left': [place] if gone else [], 'right': [] if gone else [place], 'left_at': at, 'right_at': at})
    return result


def sheets(doc):
    return [{'ratio': round(page.rect.height / (page.rect.width or 1), 4)} for page in doc]


def compare(first, second, on_progress=lambda _share: None, check=lambda: None):
    with pymupdf.open(first) as old, pymupdf.open(second) as new:
        left = words_of(old, check)
        on_progress(0.25)
        right = words_of(new, check)
        on_progress(0.5)
        left_keys, right_keys = [key_of(text) for text, _ in left], [key_of(text) for text, _ in right]
        pairs = matches(left_keys, right_keys, check)
        on_progress(0.8)
        changes = []
        for i, a, j, b in tidy(spans(pairs, len(left), len(right)), left_keys, right_keys):
            kind = 'changed' if a > i and b > j else 'removed' if a > i else 'added'
            changes.append(change(kind, left[i:a], right[j:b], i, j, left, right))
        changes = moved(changes) + picture_changes(pictures(old, check), pictures(new, check))
        changes.sort(key=lambda item: (item['right_at']['page'], item['right_at']['y']))
        kept = [{'left': spot(left, i), 'right': spot(right, j)} for i, j in pairs[::ANCHOR_STEP]]
        return {
            'changes': changes[:MAX_CHANGES], 'total': len(changes), 'counts': dict(Counter(item['kind'] for item in changes)),
            'same': round(2 * len(pairs) / ((len(left) + len(right)) or 1), 3), 'anchors': kept,
            'left': {'pages': sheets(old)}, 'right': {'pages': sheets(new)},
        }
