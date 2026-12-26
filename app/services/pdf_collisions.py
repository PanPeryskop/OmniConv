import pymupdf

MAX_REPORTED = 5
MAX_SNIPPET = 60
PALE = 0.97


def visible(color, opacity):
    return bool(color) and min(color) < PALE and (opacity is None or opacity > 0.05)


def page_rules(drawings):
    rules = []
    for drawing in drawings:
        stroked = 's' in drawing['type'] and visible(drawing.get('color'), drawing.get('stroke_opacity'))
        filled = 'f' in drawing['type'] and visible(drawing.get('fill'), drawing.get('fill_opacity'))
        for item in drawing['items']:
            if item[0] == 'l' and stroked:
                x0, x1 = sorted((item[1][0], item[2][0]))
                y0, y1 = sorted((item[1][1], item[2][1]))
                box = pymupdf.Rect(x0, y0, x1, y1)
                if min(box.width, box.height) < 0.5:
                    rules.append(box)
            elif item[0] == 're':
                box = pymupdf.Rect(item[1]).normalize()
                if min(box.width, box.height) < 3:
                    if stroked or filled:
                        rules.append(box)
                elif stroked:
                    x0, y0, x1, y1 = box
                    rules += [pymupdf.Rect(x0, y0, x1, y0), pymupdf.Rect(x0, y1, x1, y1), pymupdf.Rect(x0, y0, x0, y1), pymupdf.Rect(x1, y0, x1, y1)]
    return rules


def is_upright(rule):
    return rule.height > rule.width


def crosses(rule, box, margin=1.0):
    x, y = (rule.x0 + rule.x1) / 2, (rule.y0 + rule.y1) / 2
    if is_upright(rule):
        return box.x0 + margin < x < box.x1 - margin and min(rule.y1, box.y1) - max(rule.y0, box.y0) > 2
    return box.y0 + margin < y < box.y1 - margin and min(rule.x1, box.x1) - max(rule.x0, box.x0) > 2


def side_room(page, rect, size, rules, boxes):
    middle = (rect.y0 + rect.y1) / 2
    walls = [rule for rule in rules if is_upright(rule) and rule.y0 <= middle <= rule.y1 and rule.height > size * 0.8]
    left_walls = [rule.x1 for rule in walls if rule.x1 <= rect.x0 + 1]
    right_walls = [rule.x0 for rule in walls if rule.x0 >= rect.x1 - 1]
    beside = [box for box in boxes if rect.y0 < (box.y0 + box.y1) / 2 < rect.y1 or box.y0 < middle < box.y1]
    left = [min(rect.x0, box.x1 + size * 0.4) for box in beside if box.x1 <= rect.x0 + 1]
    right = [box.x0 - size * 0.4 for box in beside if box.x0 >= rect.x1 - 1]
    if left_walls:
        left.append(min(rect.x0, max(left_walls) + 2))
    if right_walls:
        padding = rect.x0 - max(left_walls) if left_walls else 2
        right.append(min(right_walls) - max(2, min(6, padding)))
    return max(left, default=0), min(right, default=page.rect.width), bool(left_walls and right_walls)


def tight(word):
    size = word['size']
    return pymupdf.Rect(word['chars'][0][1], word['baseline'] - size * 0.65, word['chars'][-1][2], word['baseline'] + size * 0.05)


def touches(a, b):
    return min(a.x1, b.x1) - max(a.x0, b.x0) > 0.7 and min(a.y1, b.y1) - max(a.y0, b.y0) > 0.7


def union(boxes):
    area = pymupdf.Rect(boxes[0])
    for box in boxes[1:]:
        area |= box
    return area


def is_own(word, box, own):
    x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return any(mine.x0 - 1 < box.x0 and box.x1 < mine.x1 + 1 and mine.x0 <= x <= mine.x1 and mine.y0 - 1 < y < mine.y1 + 1 and word in text for text, mine in own)


def entry(kind, box, text=''):
    return {'kind': kind, 'rect': [round(v, 2) for v in box], 'text': text[:MAX_SNIPPET]}


def text_hits(words, own, moved, start, drawn):
    hits = {}
    for x0, y0, x1, y1, text, block, line, _number in words:
        pad = (y1 - y0) * 0.25
        box = pymupdf.Rect(x0, y0 + pad, x1, y1 - pad)
        if any(touches(box, mine) for mine in moved) and not touches(box, start) and not (drawn and is_own(text, box, own)):
            hits.setdefault((block, line), []).append((pymupdf.Rect(x0, y0, x1, y1), text))
    return [entry('text', union([box for box, _text in found]), ' '.join(text for _box, text in found)) for found in hits.values()]


def score(page, written, words, images, rules):
    return sum(1 if hit['kind'] == 'line' else 3 for hit in find(page, written, words, images, rules, False))


def find(page, written, words, images, rules, drawn=True):
    own = [(''.join(c[0] for c in word['chars']), tight(word)) for word in written['words'] if word['chars']]
    if not own:
        return []
    home = written['home']
    at_home = lambda box: any(rect.x0 - 1 <= (box.x0 + box.x1) / 2 <= rect.x1 + 1 and rect.y0 <= (box.y0 + box.y1) / 2 <= rect.y1 for rect in home)
    moved = [box for _text, box in own if not at_home(box)]
    first = own[0][1]
    start = pymupdf.Rect(first.x0, first.y0, min(first.x1, first.x0 + first.height), first.y1)
    found = text_hits(words, own, moved, start, drawn)
    before = [*home, start]
    for box in images:
        if any(touches(box, mine) for mine in moved) and not any(touches(box, rect) for rect in before):
            found.append(entry('image', box))
    area = union([box for _text, box in own])
    old = union(home) if home else start
    for rule in rules:
        mine = any(abs(rule.x0 - r.x0) + abs(rule.y0 - r.y0) + abs(rule.x1 - r.x1) < 1 for r in written['rules'])
        if not mine and crosses(rule, area) and not crosses(rule, old, 0):
            found.append(entry('line', rule))
    if area.y1 > page.rect.y1 or area.x1 > page.rect.x1 + 1 or area.x0 < page.rect.x0 - 1:
        found.append(entry('page', area))
    return found[:MAX_REPORTED]


def page_images(page):
    return [pymupdf.Rect(info['bbox']) & page.rect for info in page.get_image_info()]


def report(page, written):
    if not written:
        return {}
    words = page.get_text('words')
    images = page_images(page)
    rules = page_rules(page.get_cdrawings())
    found = {index: find(page, item, words, images, rules) for index, item in written.items()}
    return {index: hits for index, hits in found.items() if hits}
