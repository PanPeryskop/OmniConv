from statistics import median

COLUMN_LINES = 3
COLUMN_LETTERS = 12
COLUMN_FILL = 0.5
COLUMN_PITCH = 1.9
BAND_GAP = 1.4


def height_of(item):
    return item[2][3] - item[2][1]


def rows_of(items):
    rows = []
    for item in sorted(items, key=lambda item: (item[2][1] + item[2][3]) / 2):
        middle = (item[2][1] + item[2][3]) / 2
        if rows:
            top, bottom = rows[-1][0][2][1], rows[-1][0][2][3]
            if middle < bottom - 0.25 * (bottom - top):
                rows[-1].append(item)
                continue
        rows.append([item])
    return [sorted(row, key=lambda item: item[2][0]) for row in rows]


def flowing(items):
    rows = rows_of(items)
    if len(rows) < COLUMN_LINES:
        return False
    if median(sum(len(item[0]) for item in row) for row in rows) < COLUMN_LETTERS:
        return False
    left, right = min(item[2][0] for item in items), max(item[2][2] for item in items)
    if median(sum(item[2][2] - item[2][0] for item in row) / max(1, right - left) for row in rows) < COLUMN_FILL:
        return False
    tops = [min(item[2][1] for item in row) for row in rows]
    steps = sorted(below - above for above, below in zip(tops, tops[1:]))
    return steps[len(steps) // 4] < COLUMN_PITCH * median(height_of(item) for item in items)


def beside(left, right):
    top = max(min(item[2][1] for item in side) for side in (left, right))
    bottom = min(max(item[2][3] for item in side) for side in (left, right))
    shorter = min(max(item[2][3] for item in side) - min(item[2][1] for item in side) for side in (left, right))
    return bottom - top >= shorter / 2


def gutter_width(items):
    return median(height_of(item) for item in items) * 0.8


def one_piece(items, space):
    return all(len(item[0]) >= COLUMN_LETTERS for item in items) or all(after[2][0] - before[2][2] < space for before, after in zip(items, items[1:]))


def divided(items, start, end):
    left, right = [], []
    for row in rows_of(items):
        sides = [item for item in row if item[2][2] <= start], [item for item in row if item[2][0] >= end]
        if len(sides[0]) + len(sides[1]) == len(row) and all(one_piece(side, end - start) for side in sides):
            left, right = left + sides[0], right + sides[1]
            continue
        yield left, right
        left, right = [], []
    yield left, right


def torn_rows(items, block):
    top, bottom = min(item[2][1] for item in block), max(item[2][3] for item in block)
    inside = {id(item) for item in block}
    return any(top < (item[2][1] + item[2][3]) / 2 < bottom for item in items if id(item) not in inside)


def column_block(items):
    best, size, space = None, 0, gutter_width(items)
    for start in sorted({item[2][2] for item in items}):
        for left, right in divided(items, start, start + space):
            if len(left) + len(right) > size and left and right and flowing(left) and flowing(right) and beside(left, right) and not torn_rows(items, left + right):
                best, size = (left, right), len(left) + len(right)
    return best


def shared_bands(left, right):
    gap = BAND_GAP * median(height_of(item) for item in left + right)
    bands, bottom = [], None
    for item in sorted(left + right, key=lambda item: item[2][1]):
        if bottom is None or item[2][1] - bottom > gap:
            bands.append([])
        bands[-1].append(item)
        bottom = max(item[2][3], bottom or 0)
    known = {id(item) for item in left}
    halves = [part for band in bands for part in ([item for item in band if id(item) in known], [item for item in band if id(item) not in known])]
    uneven = any(half and len(rows_of(half)) < COLUMN_LINES for half in halves)
    return bands if len(bands) > 1 and all(halves) and uneven else None


def reading_groups(items):
    if len(items) < 2 * COLUMN_LINES:
        return [items] if items else []
    found = column_block(items)
    if found is None:
        return [items]
    left, right = found
    top = min(item[2][1] for item in left + right)
    inside = {id(item) for item in left + right}
    rest = [item for item in items if id(item) not in inside]
    above, below = [item for item in rest if item[2][1] < top], [item for item in rest if item[2][1] >= top]
    middle = shared_bands(left, right) or (left, right)
    return [group for part in (above, *middle, below) for group in reading_groups(part)]


def reading_order(items):
    return [item for group in reading_groups(items) for row in rows_of(group) for item in row]


def paragraphs(items):
    found = []
    for group in reading_groups(items):
        current, bottom, height = [], None, None
        for text, _, (_, y0, _, y1) in (item for row in rows_of(group) for item in row):
            if bottom is not None and y0 - bottom > max(y1 - y0, height) * 0.9:
                found.append(current)
                current = []
            current.append(text)
            bottom, height = y1, y1 - y0
        found.append(current)
    return '\n\n'.join('\n'.join(lines) for lines in found)
