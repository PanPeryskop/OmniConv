from bisect import bisect_left
from difflib import SequenceMatcher

SHINGLE = 3
WIDE_GAP = 6_000_000
SENTENCE_ENDS = tuple('.!?:;')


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
