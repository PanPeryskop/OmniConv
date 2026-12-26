from itertools import islice

import pymupdf


def line_baseline(line):
    return max(line['spans'], key=lambda s: s['size'])['origin'][1]


def inked_chars(line):
    return [c for span in line['spans'] for c in span['chars'] if not c['c'].isspace()]


def word_gaps(row):
    gaps = []
    previous = None
    for line in row:
        spaced = previous is not None
        for char in (c for span in line['spans'] for c in span['chars']):
            if char['c'].isspace():
                spaced = previous is not None
                continue
            if spaced:
                gaps.append(char['bbox'][0] - previous['bbox'][2])
            previous, spaced = char, False
    return gaps


def even_gaps(row):
    gaps = word_gaps(row)
    return bool(gaps) and min(gaps) > 0 and max(gaps) - min(gaps) < max(row[0]['spans'][0]['size'] * 0.12, min(gaps) * 0.05)


def row_edges(row):
    return inked_chars(row[0])[0]['bbox'][0], inked_chars(row[-1])[-1]['bbox'][2]


def baseline_rows(lines):
    rows = []
    for line in lines:
        last = rows[-1][-1] if rows else None
        size = line['spans'][0]['size']
        if last and not line['bullet'] and abs(line_baseline(line) - line_baseline(last)) < size * 0.05 \
                and abs(size - last['spans'][-1]['size']) < 0.6 and line['bbox'][0] > last['bbox'][2] - 0.5:
            rows[-1].append(line)
        else:
            rows.append([line])
    return rows


def follows(row, following):
    size = row[0]['spans'][0]['size']
    step = line_baseline(following[0]) - line_baseline(row[0])
    left, right = row_edges(row)
    next_left, next_right = row_edges(following)
    return size * 0.8 < step < size * 2.2 and abs(size - following[0]['spans'][0]['size']) < 0.6 \
        and not following[0]['bullet'] and abs(left - next_left) < size * 4 and next_right < right + 1


def next_column(row, following):
    return line_baseline(following[0]) < line_baseline(row[0]) and row_edges(following)[0] > row_edges(row)[1]


def wrapped_before(row, following):
    size = row[0]['spans'][0]['size']
    gaps = word_gaps(row)
    word = []
    for char in (c for span in following[0]['spans'] for c in span['chars']):
        if char['c'].isspace():
            if word:
                break
            continue
        word.append(char)
    needed = word[-1]['bbox'][2] - word[0]['bbox'][0] + size * 0.28 * (len(gaps) + 1)
    return sum(gaps) < needed


def is_prose(row):
    return len(word_gaps(row)) >= 2 and even_gaps(row)


def same_edges(row, other):
    return all(abs(a - b) < 1 for a, b in zip(row_edges(row), row_edges(other)))


def neighbours(rows, index, step):
    at = index + step
    while 0 <= at < len(rows) and follows(*((rows[at], rows[at - step]) if step < 0 else (rows[at - step], rows[at]))):
        yield rows[at]
        at += step


def anchored(rows, index):
    for step in (-1, 1):
        for other in neighbours(rows, index, step):
            if len(other) > 1 and not even_gaps(other):
                return False
            if is_prose(other) and same_edges(rows[index], other):
                return True
    return False


def row_width(row):
    left, right = row_edges(row)
    return right - left


def continues_column(before, row):
    return bool(before) and next_column(before[-1], row) and any(abs(row_width(row) - row_width(other)) < 1 and is_prose(other) for other in before)


def is_justified(rows, index, before=None, after=None):
    row = rows[index]
    following = rows[index + 1] if index + 1 < len(rows) else after
    if not even_gaps(row):
        return False
    if following and next_column(row, following):
        return wrapped_before(row, following) and anchored(rows, index)
    if index + 1 == len(rows):
        return is_prose(row) and max(word_gaps(row)) < row[0]['spans'][0]['size'] * 2.5 and anchored(rows, index)
    if not follows(row, following) or not wrapped_before(row, following):
        return False
    if any(len(other) > 1 and not even_gaps(other) for step in (-1, 1) for other in islice(neighbours(rows, index, step), 1)):
        return False
    if anchored(rows, index):
        return True
    if not is_prose(row):
        return False
    return any(same_edges(row, other) and is_prose(other) for other in rows if other is not row) or not index and continues_column(before, row)


def same_style(a, b):
    return all(a.get(key) == b.get(key) for key in ('font', 'size', 'flags', 'color', 'alpha')) and abs(a['origin'][1] - b['origin'][1]) < 0.1


def joined_line(row):
    spans = []
    for line in row:
        if spans and not spans[-1]['text'][-1:].isspace() and not line['spans'][0]['text'][:1].isspace():
            last = spans[-1]['chars'][-1]
            x0, y0, x1, y1 = last['bbox']
            space = {'c': ' ', 'origin': (x1, last['origin'][1]), 'bbox': (x1, y0, line['bbox'][0], y1), 'synthetic': True}
            spans[-1] = dict(spans[-1], chars=[*spans[-1]['chars'], space], text=spans[-1]['text'] + ' ')
        for span in line['spans']:
            if spans and same_style(spans[-1], span):
                last = spans[-1]
                spans[-1] = dict(last, chars=last['chars'] + span['chars'], text=last['text'] + span['text'], bbox=tuple(pymupdf.Rect(last['bbox']) | pymupdf.Rect(span['bbox'])))
            else:
                spans.append(span)
    bbox = pymupdf.Rect(row[0]['bbox'])
    for line in row[1:]:
        bbox |= pymupdf.Rect(line['bbox'])
    return {'bbox': tuple(bbox), 'spans': spans, 'bullet': row[0]['bullet'], 'justified': True}


def crossed_by_rule(row, rules):
    y = (row[0]['bbox'][1] + row[0]['bbox'][3]) / 2
    return any(a['bbox'][2] - 1 < x < b['bbox'][0] + 1 and y0 <= y <= y1 for a, b in zip(row, row[1:]) for x, y0, y1 in rules)


def upright_rules(page):
    rules = []
    for drawing in page.get_cdrawings():
        for item in drawing['items']:
            if item[0] == 'l' and abs(item[1][0] - item[2][0]) < 0.5:
                rules.append((item[1][0], *sorted((item[1][1], item[2][1]))))
            elif item[0] == 're':
                x0, y0, x1, y1 = item[1][:4]
                rules.extend((x, min(y0, y1), max(y0, y1)) for x in (x0, x1))
    return rules


def join_justified(page, blocks):
    rules = None
    joined = []
    blocks_rows = [baseline_rows(lines) for lines in blocks]
    for number, rows in enumerate(blocks_rows):
        before = blocks_rows[number - 1] if number else None
        after = blocks_rows[number + 1][0] if number + 1 < len(blocks_rows) else None
        result = []
        for index, row in enumerate(rows):
            if len(row) > 1 and is_justified(rows, index, before, after):
                rules = upright_rules(page) if rules is None else rules
                if not crossed_by_rule(row, rules):
                    result.append(joined_line(row))
                    continue
            result.extend(row)
        joined.append(result)
    return joined
