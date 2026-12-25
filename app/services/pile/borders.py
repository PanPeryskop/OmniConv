from dataclasses import dataclass, field

from .facts import FINISHED_RE, facts_of

LEAN = -1.0
UNSURE = 2.0
ALIKE, APART = 0.6, 0.25
MOST_REASONS = 2


@dataclass
class Border:
    before: int
    after: int
    score: float
    signs: list = field(default_factory=list)
    source: str = 'rule'
    doubt: str = ''

    @property
    def cut(self):
        return self.score > 0

    @property
    def unsure(self):
        return abs(self.score) < UNSURE

    @property
    def reasons(self):
        side = [sign for sign in self.signs if (sign[1] > 0) == self.cut]
        return [{'code': code, **details} for code, _, details in sorted(side, key=lambda sign: -abs(sign[1]))[:MOST_REASONS]]


def alike(one, two):
    return len(one & two) / len(one | two) if one and two else 0.0


def number_signs(old, new):
    if new.number == 1:
        yield 'page_first' if new.total else 'page_one', 6 if new.total else 4, {'number': 1, 'total': new.total}
        return
    if old.number and new.number:
        if old.total == new.total:
            step = new.number - old.number
            if step == 1:
                yield 'page_next', -6 if new.total else -4, {'number': new.number, 'total': new.total}
            elif new.total and old.number != new.number:
                yield 'page_same_total', -2, {}
            else:
                yield 'page_jump', 1.5 if step > 0 else 3, {'number': new.number}
        else:
            yield 'page_jump', 3, {'number': new.number}
        return
    if old.total and old.number == old.total:
        yield 'page_last', 3, {'number': old.number, 'total': old.total}
    elif old.total:
        yield 'page_unfinished', -2.5, {'number': old.number, 'total': old.total}
    elif new.number > 1:
        yield 'page_later', -3 if new.number == 2 and not old.number else -1.5, {'number': new.number}


def heading_signs(old, new):
    repeated = new.title and (new.title == old.title or set(new.title.casefold().split()) <= old.header)
    if new.kind and not repeated:
        yield 'title', 3 if new.big else 2, {'text': new.title}
    elif new.big and not repeated:
        yield 'heading', 1.5, {'text': new.title}
    same = max(alike(old.header, new.header), alike(old.footer, new.footer))
    if same >= ALIKE and not (new.kind and (new.big or new.opening) and not repeated):
        yield 'same_header', -2.5, {}
    elif new.letterhead and alike(old.header, new.header) < APART:
        yield 'new_header', 2, {}
    if new.opening:
        yield 'opening', 1.5, {}


def text_signs(old, new):
    small = new.first[:1].islower()
    if small and not FINISHED_RE.search(old.last):
        yield 'sentence', -4, {}
    elif small:
        yield 'sentence', -2, {}
    if old.sections and new.sections:
        if new.sections[0] == old.sections[-1] + 1:
            yield 'sections', -3, {}
        elif new.sections[0] == 1 and old.sections[-1] > 1:
            yield 'sections_again', 1, {}
    if old.closing and not small:
        yield 'closed', 3 if new.opening else 2, {}
    if old.numbers & new.numbers and not new.kind:
        yield 'same_number', -2, {}
    elif new.taxpayers and old.taxpayers and not set(new.taxpayers) & set(old.taxpayers):
        yield 'other_company', 1.5, {}


def paper_signs(old, new):
    if new.paper == old.paper == 'strip':
        yield 'receipt', 3, {}
    elif new.paper != old.paper or any(abs(one - two) > 0.12 * two for one, two in zip(sorted(old.size), sorted(new.size))):
        yield 'paper', 2, {}


def border(old, new, facts, blanks=0, new_file=False):
    one, two = facts[old.index], facts[new.index]
    signs = [*paper_signs(old, new)]
    if not old.unread and not new.unread:
        signs += [*number_signs(one, two), *heading_signs(one, two), *text_signs(one, two)]
    if blanks:
        signs.append(('blank', 0.7, {}))
    if new_file:
        signs.append(('file', 1.2, {}))
    return Border(old.index, new.index, round(LEAN + sum(weight for _, weight, _ in signs), 2), signs)


def know(pages):
    return {page.index: facts_of(page) for page in pages if not page.blank}


def borders_of(pages, facts, starts=()):
    found, last, blanks = [], None, 0
    for page in pages:
        if page.blank:
            blanks += 1
            continue
        if last:
            found.append(border(last, page, facts, blanks, page.index in starts))
        last, blanks = page, 0
    return found


def groups_of(pages, borders):
    cuts, groups = {item.after for item in borders if item.cut}, []
    for page in pages:
        if page.blank:
            continue
        if not groups or page.index in cuts:
            groups.append([])
        groups[-1].append(page.index)
    return groups
