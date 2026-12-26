import re

from ..ocr.build import LABEL, SHORT_LINE
from ..pdf_lines import line_baseline
from ..pdf_page import style_of

MARKER = re.compile(r'\s*(?:[•·▪◦●■□○▸►➢✓✔]|[-–—]|\d{1,3}[.)]|[a-z]\)|§\s*\d+[.)]?)\s+(?=\S)')
CLOSED = re.compile(r'[.!?:;…]["”»)\]]*$')
LOOK_BACK = 6
SAME_SIZE = 0.6
WIDER_GAP = 0.3
INDENT = 0.8
LINES = 'translation-lines.json'
LISTED = 3, 8


def is_hidden(line):
    return all(span.get('alpha', 255) == 0 for span in line['spans'])


def words_of(line):
    return ''.join(span['text'] for span in line['spans'])


def size_of(line):
    return max(line['spans'], key=lambda span: len(span['text'].strip()))['size']


def is_bold(line):
    shown = [span for span in line['spans'] if span['text'].strip()]
    return bool(shown) and all(style_of(span['font'], span['flags'])[0] for span in shown)


def box_of(boxes):
    boxes = list(boxes)
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def without_marker(line):
    found = MARKER.match(words_of(line))
    if line['bullet'] or not found:
        return line
    left, spans = found.end(), []
    for span in line['spans']:
        taken = min(left, len(span['chars']))
        left -= taken
        chars = span['chars'][taken:]
        if chars:
            spans.append(span if not taken else {**span, 'chars': chars, 'text': ''.join(char['c'] for char in chars), 'origin': chars[0]['origin'], 'bbox': box_of(char['bbox'] for char in chars)})
    if not spans or not any(span['text'].strip() for span in spans):
        return line
    return {**line, 'spans': spans, 'bbox': box_of(span['bbox'] for span in spans), 'bullet': True, 'marker': (line['bbox'], found[0].strip())}


def first_word(line):
    return words_of(line).split()[0] if words_of(line).split() else ''


def fits_before(line, following, right):
    room, size = right - line['bbox'][2], size_of(line)
    width = following['bbox'][2] - following['bbox'][0]
    return room > width * len(first_word(following)) / max(1, len(words_of(following).strip())) + size * 0.6


def ends_early(line, following, right):
    before, after = words_of(line).rstrip(), words_of(following).lstrip()
    return fits_before(line, following, right) and (bool(CLOSED.search(before)) or not after[:1].islower())


def lined_up(line, group):
    left, right = line['bbox'][0], line['bbox'][2]
    size, first, last = size_of(line), group[0]['bbox'], group[-1]['bbox']
    if abs(left - last[0]) < size * 0.35 or abs(right - last[2]) < size * 0.2 or abs((left + right) / 2 - (last[0] + last[2]) / 2) < size * 0.3:
        return True
    return len(group) == 1 and 0 < first[0] - left < size * 4 and not group[0]['bullet']


def continues(group, line, right):
    last, size = group[-1], size_of(line)
    step, height = line_baseline(line) - line_baseline(last), last['bbox'][3] - last['bbox'][1]
    if line['bullet'] or LABEL.match(words_of(line)) or abs(size - size_of(last)) > SAME_SIZE or not size * 0.75 < step < max(size * 2, height * 1.35) or not lined_up(line, group):
        return False
    if is_bold(line) != is_bold(last) and (is_bold(last) and is_bold(group[0]) or is_bold(line) and ends_early(last, line, right)):
        return False
    if len(group) > 1 and step > line_baseline(group[-1]) - line_baseline(group[-2]) + size * WIDER_GAP:
        return False
    if len(group) > 1 and line['bbox'][0] > last['bbox'][0] + size * INDENT and abs(line['bbox'][2] - last['bbox'][2]) > 1 and abs(sum(line['bbox'][::2]) - sum(last['bbox'][::2])) > size:
        return False
    return not ends_early(last, line, right)


def one_under_another(group):
    texts = [words_of(line).split() for line in group]
    starts = [words[0] for words in texts[1:] if words]
    return LISTED[0] <= len(group) <= LISTED[1] and max(map(len, texts)) <= SHORT_LINE and all(word[0].isupper() or word[0].isdigit() or word.endswith('.') for word in starts)


def right_edge(lines, line):
    left, right = line['bbox'][0], line['bbox'][2]
    size = size_of(line)
    return max((other['bbox'][2] for other in lines if abs(size_of(other) - size) < SAME_SIZE and min(other['bbox'][2], right) > max(other['bbox'][0], left)), default=right)


def group_lines(blocks):
    made = []
    for lines in blocks:
        lines, groups = [without_marker(line) for line in lines], []
        for line in lines:
            above = [group for group in groups[-LOOK_BACK:] if group[-1]['bbox'][1] < line['bbox'][1]]
            home = next((group for group in reversed(above) if continues(group, line, right_edge(lines, group[-1]))), None)
            if home:
                home.append(line)
            else:
                groups.append([line])
        for group in groups:
            made += [[line] for line in group] if one_under_another(group) else [group]
    return made


def owner_of(line, known):
    x, y = (line['bbox'][0] + line['bbox'][2]) / 2, (line['bbox'][1] + line['bbox'][3]) / 2
    return next((number for number, group in enumerate(known) if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in group['boxes'])), None)


def group_known(known, blocks):
    groups, others = {}, []
    for lines in blocks:
        left = []
        for line in lines:
            owner = owner_of(line, known) if is_hidden(line) else None
            if owner is None:
                left.append(line)
            else:
                size = known[owner]['size']
                line = {**line, 'spans': [{**span, 'size': size} for span in line['spans']]} if size else line
                groups.setdefault(owner, []).append(line)
        others.append(left)
    return [[without_marker(lines[0]), *lines[1:]] for _owner, lines in sorted(groups.items())] + group_lines(others)
