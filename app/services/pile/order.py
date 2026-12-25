from .borders import borders_of, groups_of

FEWEST_GAINED = 3
TIMES_BETTER = 2
JOINED = {'page_next', 'sections'}
BROKEN = {'page_jump', 'page_same_total', 'page_unfinished'}


def flow(pages, facts):
    signs = [[code for code, _, _ in item.signs] for item in borders_of(pages, facts)]
    return sum(bool(JOINED & set(codes)) for codes in signs), sum(bool(BROKEN & set(codes)) for codes in signs)


def whole_orders(pages):
    count = len(pages)
    yield 'reversed', pages[::-1]
    if count > 3 and count % 2 == 0:
        fronts, backs = pages[:count // 2], pages[count // 2:]
        yield 'backs_reversed', [page for pair in zip(fronts, backs[::-1]) for page in pair]
        yield 'backs', [page for pair in zip(fronts, backs) for page in pair]


def sorted_runs(pages, facts):
    ordered, moved, start = list(pages), [], 0
    written = [number for number, page in enumerate(pages) if not page.blank]
    while start < len(written):
        total = facts[pages[written[start]].index].total
        run = written[start:start + total]
        numbers = [facts[pages[place].index].number for place in run if facts[pages[place].index].total == total]
        if total > 1 and sorted(numbers) == list(range(1, total + 1)):
            if numbers != sorted(numbers):
                for place, page in zip(run, sorted((pages[place] for place in run), key=lambda page: facts[page.index].number)):
                    ordered[place] = page
                moved.append([pages[place].index for place in run])
            start += total
        else:
            start += 1
    return ordered, moved


def suggestion(kind, pages, facts, changed):
    return {'kind': kind, 'order': [page.index for page in pages], 'groups': groups_of(pages, borders_of(pages, facts)), 'changed': changed}


def suggestions(pages, facts):
    joined, broken = flow(pages, facts)
    best, gained = None, FEWEST_GAINED - 1
    for kind, order in whole_orders(pages):
        now, bad = flow(order, facts)
        gain = now - bad - joined + broken
        if gain > gained and now >= TIMES_BETTER * joined and bad <= broken:
            best, gained = (kind, order), gain
    if best:
        kind, order = best
        return [suggestion(kind, order, facts, sum(one.index != two.index for one, two in zip(pages, order)))]
    order, moved = sorted_runs(pages, facts)
    return [suggestion('sorted', order, facts, sum(map(len, moved)))] if moved else []
