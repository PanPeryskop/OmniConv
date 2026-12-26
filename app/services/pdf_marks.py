from dataclasses import dataclass, field
from difflib import SequenceMatcher

import pymupdf

SAME_WORD = 0.6
CLEAR_WORD = 4
MAX_PAIRS = 2500


@dataclass
class Mark:
    rect: pymupdf.Rect
    start: tuple = None
    end: tuple = None
    link: dict = None
    source: str = ''
    fill: tuple = None
    opacity: float = 1.0
    drawn: list = field(default_factory=list)


@dataclass
class Carried:
    words: list = field(default_factory=list)
    marks: list = field(default_factory=list)


def inside(rect, x, y):
    return rect.x0 <= x <= rect.x1 and rect.y0 <= y <= rect.y1


def page_words(page, removed):
    words, others = [], []
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        for line in block.get('lines', []):
            word = None
            for span in line['spans']:
                box = pymupdf.Rect(span['bbox'])
                near = [r for r in removed if r.intersects(box)]
                for char in span['chars']:
                    x0, y0, x1, y1 = char['bbox']
                    middle = (x0 + x1) / 2, (y0 + y1) / 2
                    if char['c'].isspace():
                        word = None
                        continue
                    if not any(inside(r, *middle) for r in near):
                        others.append(middle)
                        word = None
                        continue
                    if word is None or not -span['size'] * 0.2 < x0 - word['chars'][-1][2] < span['size'] * 0.2:
                        word = {'chars': [], 'baseline': char['origin'][1], 'size': span['size']}
                        words.append(word)
                    word['chars'].append((char['c'], x0, x1))
    return words, others


def covered_span(words, rect):
    found = [(i, k) for i, word in enumerate(words) for k, (_c, x0, x1) in enumerate(word['chars'])
             if inside(rect, (x0 + x1) / 2, word['baseline'] - word['size'] * 0.25)]
    return (found[0], found[-1]) if found else (None, None)


def thin_shape(drawing):
    if len(drawing['items']) != 1:
        return None
    item = drawing['items'][0]
    if item[0] == 're' and drawing.get('fill') and drawing['type'] == 'f':
        rect, fill, opacity = pymupdf.Rect(item[1]).normalize(), drawing['fill'], drawing.get('fill_opacity', 1)
    elif item[0] == 'l' and drawing.get('color') and drawing['type'] == 's' and abs(item[1][1] - item[2][1]) < 0.1 and drawing.get('dashes') in (None, '[] 0'):
        half = max(drawing.get('width') or 1, 0.2) / 2
        rect = pymupdf.Rect(min(item[1][0], item[2][0]), item[1][1] - half, max(item[1][0], item[2][0]), item[1][1] + half)
        fill, opacity = drawing['color'], drawing.get('stroke_opacity', 1)
    else:
        return None
    return Mark(rect, fill=tuple(fill), opacity=opacity) if rect.height < 3 < rect.width else None


def underlined_span(words, rect):
    y = (rect.y0 + rect.y1) / 2
    row = [(i, word) for i, word in enumerate(words) if rect.height < word['size'] * 0.15 and -word['size'] * 0.45 < y - word['baseline'] < word['size'] * 0.35]
    under = [(i, k) for i, word in row for k, (_c, x0, x1) in enumerate(word['chars']) if rect.x0 <= (x0 + x1) / 2 <= rect.x1]
    if not under:
        return None, None
    first, last = under[0], under[-1]
    size = words[first[0]]['size']
    if abs(words[first[0]]['chars'][first[1]][1] - rect.x0) > size * 0.35 or abs(words[last[0]]['chars'][last[1]][2] - rect.x1) > size * 0.35:
        return None, None
    return first, last


def same_rule(a, b, words):
    offset = lambda mark: mark.rect.y0 - words[mark.start[0]]['baseline']
    return b.start[0] == a.end[0] + 1 and a.fill == b.fill and a.opacity == b.opacity \
        and abs(a.rect.height - b.rect.height) < 0.2 and abs(offset(a) - offset(b)) < 0.5


def joined_rules(shapes, words):
    rules = []
    for shape in sorted(shapes, key=lambda mark: mark.start):
        shape.drawn = [shape.rect]
        if rules and same_rule(rules[-1], shape, words):
            rules[-1].end = shape.end
            rules[-1].drawn.append(shape.rect)
        else:
            rules.append(shape)
    return rules


def collect(page, removed, drawings):
    area = pymupdf.Rect(removed[0])
    for rect in removed[1:]:
        area |= rect
    links = [link for link in page.get_links() if any(link['from'].intersects(r) for r in removed)]
    below = area + (-2, -2, 2, 4)
    shapes = [shape for shape in map(thin_shape, drawings) if shape and below.contains(shape.rect)]
    if not links and not shapes:
        return Carried()
    words, others = page_words(page, removed)
    for shape in shapes:
        shape.start, shape.end = underlined_span(words, shape.rect)
    marks = joined_rules([shape for shape in shapes if shape.start and not any(inside(shape.rect + (0, -6, 0, 3), *point) for point in others)], words)
    for link in links:
        mark = Mark(pymupdf.Rect(link['from']), link=link, source=page.parent.xref_object(link['xref'], compressed=True) if link['xref'] else '')
        if not any(inside(mark.rect, *point) for point in others):
            mark.start, mark.end = covered_span(words, mark.rect)
        marks.append(mark)
    return Carried(words, marks)


def word_text(word):
    return ''.join(char[0] for char in word['chars'])


def word_map(old, new):
    a, b = [word_text(w) for w in old], [word_text(w) for w in new]
    found = {}
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            found.update(zip(range(i1, i2), range(j1, j2)))
        elif tag == 'replace' and (i2 - i1) * (j2 - j1) <= MAX_PAIRS:
            at = j1
            for i in range(i1, i2):
                score, j = max(((SequenceMatcher(None, a[i], b[j], autojunk=False).ratio(), -j) for j in range(at, j2)), default=(0, 0))
                if score >= SAME_WORD:
                    found[i] = -j
                    at = -j + 1
    return found


def new_span(mark, old, new, found):
    (first, head), (last, tail) = mark.start, mark.end
    covered = range(first, last + 1)
    kept = [i for i in covered if i in found]
    letters = lambda items: sum(len(old[i]['chars']) for i in items)
    if not kept or letters(kept) * 2 < letters(covered) and max(letters([i]) for i in kept) < CLEAR_WORD:
        return None
    same = lambda i: word_text(old[i]) == word_text(new[found[i]])
    begin = head if kept[0] == first and same(first) else 0
    end = tail if kept[-1] == last and same(last) else len(new[found[kept[-1]]]['chars']) - 1
    return (found[kept[0]], begin), (found[kept[-1]], end)


def placed_rects(mark, old, new, span):
    (first, head), (last, tail) = span
    source = old[mark.start[0]]
    limit = lambda value, low, high: max(low, min(high, value))
    up = limit(source['baseline'] - mark.rect.y0, -source['size'] * 0.35, source['size'] * 1.2) / source['size']
    down = limit(mark.rect.y1 - source['baseline'], -source['size'], source['size'] * 0.4) / source['size']
    rows = {}
    for i in range(first, last + 1):
        word = new[i]
        chars = word['chars'][head if i == first else 0:tail + 1 if i == last else None]
        box = pymupdf.Rect(chars[0][1], word['baseline'] - up * word['size'], chars[-1][2], word['baseline'] + down * word['size'])
        rows[word['line']] = rows[word['line']] | box if word['line'] in rows else box
    return list(rows.values())


def add_links(page, placed):
    doc = page.parent
    xrefs = [xref for xref, _kind, _id in page.annot_xrefs()]
    present = set(xrefs)
    for mark, rects in placed:
        for number, rect in enumerate(rects):
            if not mark.source:
                page.insert_link({**mark.link, 'from': rect})
                xrefs = [xref for xref, _kind, _id in page.annot_xrefs()]
                continue
            xref = mark.link['xref']
            if number or xref in present:
                xref = doc.get_new_xref()
            doc.update_object(xref, mark.source)
            if rect != mark.rect:
                box = (rect * ~page.transformation_matrix).normalize()
                doc.xref_set_key(xref, 'Rect', '[' + ' '.join(f'{v:.3f}' for v in box) + ']')
                doc.xref_set_key(xref, 'QuadPoints', 'null')
            if number:
                doc.xref_set_key(xref, 'StructParent', 'null')
            xrefs.append(xref)
            present.add(xref)
    doc.xref_set_key(page.xref, 'Annots', '[' + ' '.join(f'{xref} 0 R' for xref in xrefs) + ']')


def lost_links(page, marks):
    left = {link['xref'] for link in page.get_links()}
    return [mark for mark in marks if mark.link and (not mark.source or mark.link['xref'] not in left)]


def forget_kept_rules(page, carried):
    left = [shape.rect for shape in map(thin_shape, page.get_cdrawings()) if shape]
    kept = lambda rect: any(abs(rect.x0 - r.x0) + abs(rect.x1 - r.x1) + abs(rect.y0 - r.y0) + abs(rect.y1 - r.y1) < 0.5 for r in left)
    carried.marks = [mark for mark in carried.marks if not any(kept(rect) for rect in mark.drawn)]


def restore_untouched(page, carried):
    links = lost_links(page, carried.marks)
    still = [(mark, [mark.rect]) for mark in links if not mark.start]
    if still:
        add_links(page, still)
        page = page.parent.reload_page(page)
    carried.marks = [mark for mark in carried.marks if mark.start and (not mark.link or mark in links)]
    return page


def place(page, carried, new):
    drawn = []
    if not carried.marks or not new:
        return drawn
    found = word_map(carried.words, new)
    links = []
    for mark in carried.marks:
        span = new_span(mark, carried.words, new, found)
        if not span:
            continue
        rects = placed_rects(mark, carried.words, new, span)
        if mark.link:
            links.append((mark, rects))
            continue
        for rect in rects:
            page.draw_rect(rect, color=None, fill=mark.fill, fill_opacity=mark.opacity, overlay=True)
        drawn += rects
    if links:
        add_links(page, links)
    return drawn
