from dataclasses import dataclass

import pymupdf

from ..pdf_collisions import is_upright
from ..pdf_typeset import layout_runs, typeset

READABLE, SMALL, SMALLEST = 0.8, 0.65, 0.5
TIGHT_LINES = 0.9
LOWEST_LINES = 1.05
BELOW = 0.25
EDGE = 24
GAP = 4
APART = 0.35
STEPS = 7


@dataclass
class Room:
    left: float
    right: float
    bottom: float


@dataclass
class Fit:
    scale: float
    height: float
    room: Room
    layout: dict


def overlaps(first, second, edge=0.5):
    return min(first[1], second[1]) - max(first[0], second[0]) > edge


def panel_of(box, panels):
    inside = [panel for panel in panels if panel.x0 <= box.x0 + 1 and panel.x1 >= box.x1 - 1 and panel.y0 <= box.y0 + 2 and panel.y1 >= box.y1 - 2]
    return min(inside, key=lambda panel: panel.get_area(), default=None)


def sides(box, size, page, obstacles, rules, panels):
    left, right = page.x0 + min(EDGE, max(0, box.x0)), page.x1 - min(EDGE, max(0, page.x1 - box.x1))
    panel = panel_of(box, panels)
    if panel:
        inset = max(2, min(box.x0 - panel.x0, panel.x1 - box.x1, size))
        left, right = max(left, panel.x0 + inset), min(right, panel.x1 - inset)
    for other in obstacles:
        if overlaps((box.y0, box.y1), (other.y0, other.y1), size * 0.2):
            if other.x0 >= box.x1 - 1:
                right = min(right, other.x0 - max(GAP, size * 0.6))
            elif other.x1 <= box.x0 + 1:
                left = max(left, other.x1 + max(GAP, size * 0.6))
    walls = [rule for rule in rules if is_upright(rule) and overlaps((box.y0, box.y1), (rule.y0, rule.y1), size * 0.4)]
    before, after = [rule.x1 for rule in walls if rule.x1 <= box.x0 + 1], [rule.x0 for rule in walls if rule.x0 >= box.x1 - 1]
    if before:
        left = max(left, max(before) + 2)
    if after:
        right = min(right, min(after) - 2)
    return min(left, box.x0), max(right, box.x1)


def floor(box, bottom, size, across, page, obstacles, rules, panels):
    limit = page.y1 - EDGE
    panel = panel_of(box, panels)
    if panel:
        limit = min(limit, panel.y1 - 2)
    for other in obstacles:
        if other.y0 > box.y0 + size * 0.5 and overlaps(across, (other.x0, other.x1)):
            limit = min(limit, other.y0 - max(size * 0.05, min(size * APART, other.y0 - box.y1)))
    for rule in rules:
        if not is_upright(rule) and rule.y0 > bottom - size * BELOW and overlaps(across, (rule.x0, rule.x1)):
            limit = min(limit, rule.y0 - 1)
    return max(limit, bottom)


def places(block, page, obstacles, rules, panels, column):
    box, size = pymupdf.Rect(block['bbox']), block['size']
    left, right = sides(box, size, page, obstacles, rules, panels)
    if len(block['lines']) > 1 or column is not None:
        right = max(box.x1, min(right, column if column is not None else right))
    if block['align'] == 'right':
        options = [(left, box.x1)]
    elif block['align'] == 'center':
        middle = (box.x0 + box.x1) / 2
        half = max(box.width / 2, min(middle - left, right - middle))
        options = [(middle - half, middle + half)]
    else:
        options = [(box.x0, box.x1 + 0.5), (box.x0, right)] if len(block['lines']) > 1 else [(box.x0, right)]
    bottom = block['last'] + size * BELOW
    return [Room(start, end, floor(box, bottom, size, (start, end), page, obstacles, rules, panels)) for start, end in options]


def attempt(page, block, tokens, room, scale, height):
    op = {'rect': (room.left, block['bbox'][1], room.right, room.bottom), 'baseline': block['baseline'], 'lh': height}
    return typeset(page, op, tokens, scale)


def widest(layout):
    return max((sum(token['width'] for token in line) for line, _last, _baseline in layout['lines']), default=0)


def works(layout, room):
    return layout['bottom'] <= room.bottom + 0.1 and widest(layout) <= room.right - room.left + 1


def height_for(block, tight):
    return max(min(block['lh'], LOWEST_LINES), block['lh'] * TIGHT_LINES) if tight else block['lh']


def best(page, block, tokens, rooms, most=1.0):
    found = None
    for room in rooms:
        for tight in (False, True):
            layout = attempt(page, block, tokens, room, most, height_for(block, tight))
            if works(layout, room):
                return Fit(most, height_for(block, tight), room, layout)
        height = height_for(block, True)
        low, high = SMALLEST, most
        layout = attempt(page, block, tokens, room, low, height)
        if works(layout, room):
            for _ in range(STEPS):
                middle = (low + high) / 2
                candidate = attempt(page, block, tokens, room, middle, height)
                if works(candidate, room):
                    low, layout = middle, candidate
                else:
                    high = middle
        if found is None or low > found.scale + 0.01:
            found = Fit(low, height, room, layout)
    return found


def tokens_of(block, picker):
    return layout_runs({'runs': block['runs']}, picker)


def taken(block, layout):
    start = layout['rect'].x0
    boxes = []
    for line, last, baseline in layout['lines']:
        used = layout['width'] if block['align'] == 'justify' and not last else sum(token['width'] for token in line)
        x = start + {'right': layout['width'] - used, 'center': (layout['width'] - used) / 2}.get(block['align'], 0)
        size = max((token['size'] for token in line), default=layout['size'])
        boxes.append(pymupdf.Rect(x, baseline - size * 0.75, x + used, baseline + size * BELOW))
    return boxes
