from dataclasses import dataclass

import cv2
import numpy

SIDE = 800
SCORE = 0.4
SAME_PLACE = 0.7
LABELS = (
    'abstract', 'algorithm', 'aside_text', 'chart', 'content', 'display_formula', 'doc_title', 'figure_title', 'footer', 'footer_image', 'footnote',
    'formula_number', 'header', 'header_image', 'image', 'inline_formula', 'number', 'paragraph_title', 'reference', 'reference_content', 'seal', 'table',
    'text', 'vertical_text', 'vision_footnote',
)
SKIPPED = {'inline_formula'}


@dataclass
class Region:
    label: str
    score: float
    box: tuple


def shared(one, two):
    across = min(one[2], two[2]) - max(one[0], two[0])
    down = min(one[3], two[3]) - max(one[1], two[1])
    return max(0.0, across) * max(0.0, down)


def area(box):
    return max(1.0, (box[2] - box[0]) * (box[3] - box[1]))


def outline(row):
    return float(row[2::2].min()), float(row[3::2].min()), float(row[2::2].max()), float(row[3::2].max())


def circle(following, node, state, path):
    state[node] = 'open'
    path.append(node)
    for target in following[node]:
        if state.get(target) == 'open':
            ring = path[path.index(target):]
            return list(zip(ring, [*ring[1:], target]))
        found = None if target in state else circle(following, target, state, path)
        if found:
            return found
    path.pop()
    state[node] = 'done'
    return None


def without_circles(following):
    while True:
        state = {}
        ring = next((found for node in range(len(following)) if node not in state and (found := circle(following, node, state, []))), None)
        if ring is None:
            return following
        source, target = min(ring, key=lambda edge: following[edge[0]][edge[1]])
        del following[source][target]


def reading_ranks(relative, successor):
    count = len(relative)
    weights = numpy.exp(-numpy.abs(relative))
    before = numpy.where(relative >= 0, 1.0, weights) / (1.0 + weights)
    numpy.fill_diagonal(before, 0.0)
    following = without_circles([{int(target): row[target] for target in numpy.flatnonzero(row > 0) if target != source} for source, row in enumerate(successor)])
    votes = before.sum(axis=0)
    chains, waiting = list(range(count)), [0] * count

    def chain(node):
        while chains[node] != node:
            node = chains[node]
        return node

    for source, targets in enumerate(following):
        for target in targets:
            chains[chain(source)] = chain(target)
            waiting[target] += 1
    groups = {}
    for node in range(count):
        groups.setdefault(chain(node), []).append(node)
    order = []
    for nodes in sorted(groups.values(), key=lambda nodes: votes[nodes].mean()):
        ready = [node for node in nodes if not waiting[node]]
        while ready:
            best = max(ready, key=lambda node: (before[node, ready].sum(), -node))
            ready.remove(best)
            order.append(best)
            for target in following[best]:
                waiting[target] -= 1
                if not waiting[target]:
                    ready.append(target)
    ranks = numpy.empty(count, dtype=int)
    ranks[order] = numpy.arange(count)
    return ranks


def decoded(outputs, inline=False):
    rows, queries, relative, successor = outputs[0], outputs[2][0], outputs[3][0], outputs[4][0]
    chosen, small = [], []
    for index in numpy.argsort(-rows[:, 1]):
        if rows[index, 1] <= SCORE:
            break
        box = outline(rows[index])
        if LABELS[int(rows[index, 0])] in SKIPPED:
            small.append(Region(LABELS[int(rows[index, 0])], float(rows[index, 1]), box))
            continue
        if all(shared(box, outline(rows[other])) < SAME_PLACE * min(area(box), area(outline(rows[other]))) for other in chosen):
            chosen.append(int(index))
    small = small if inline else []
    if not chosen:
        return small
    kept, places = numpy.unique(queries[chosen], return_inverse=True)
    ranks = reading_ranks(relative[numpy.ix_(kept, kept)], successor[numpy.ix_(kept, kept)])[places]
    found = sorted(zip(ranks.tolist(), chosen))
    return [Region(LABELS[int(rows[index, 0])], float(rows[index, 1]), outline(rows[index])) for _, index in found] + small


def regions(session, picture, inline=False):
    height, width = picture.shape[:2]
    small = cv2.resize(picture, (SIDE, SIDE), interpolation=cv2.INTER_CUBIC).astype(numpy.float32)
    values = {
        'image': small.transpose(2, 0, 1)[None] / 255,
        'scale_factor': numpy.array([[SIDE / height, SIDE / width]], numpy.float32),
        'im_shape': numpy.array([[SIDE, SIDE]], numpy.float32),
    }
    return decoded(session.run(None, {entry.name: values[entry.name] for entry in session.get_inputs()}), inline)
