import re
from collections import defaultdict
from dataclasses import dataclass, field

from ..forms.checks import CHECKS, day_of, is_iban
from ..pages import Doubt, Reading
from ..pages.text import as_printed
from ..pages.write_xlsx import amount
from .build import UNREAD
from .decimals import COMMA_LETTERS, mend_decimals
from .layout import area, shared

SURE, SURE_DIGITS = 0.9, 0.95
BADLY_READ, MUCH, FEWEST_LETTERS = 0.8, 0.4, 40
NUMBERS = {'nip': 10, 'pesel': 11, 'regon': 9}
LABELS = {key: re.compile(rf'\b{key}\b[^\d\n]{{0,25}}(?=\d)', re.I) for key in NUMBERS}
ACCOUNT_LABEL = re.compile(r'\b(?:IBAN|kont[oau]|rachun\w+|cuenta|account)\b[^\d\n]{0,30}?(?=(?:\b[A-Z]{2} ?)?\d)', re.I)
ACCOUNT = re.compile(r'(?:[A-Z]{2} ?)?\d{2}(?:[ \n]?[A-Z0-9]{4}){2,7}(?:[ \n]?[A-Z0-9]{1,4})?', re.I)
FOREIGN_ACCOUNT = re.compile(r'\b[A-Z]{2}\d{2}(?:[ \n]?\d{4}){3,7}(?:[ \n]?\d{1,4})?\b')
SHORTEST_ACCOUNT = 20
DAY = re.compile(r'(?<![\d./-])(?:\d{1,2}([./-])\d{1,2}\1\d{4}|\d{4}-\d{2}-\d{2})(?![\d/-])')
MIXED = re.compile(r'(?<![^\W_])(?:\d+[OoIl|]+\d+|\d+O|[OIl|]\d*[.,]\d+|\d+[.,]\d*[OoIl|SB]\d*|\d*[SB]\d*[.,]\d{2})(?![^\W_])')
ALIKE = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'l': '1', '|': '1', 'S': '5', 'B': '8'})
DECIMAL = re.compile(r'(?<![\d.,])(\d[\d ]*)([.,])(?=\d{1,2}(?![\d.,]*\d))')
MONEY = re.compile(r'z[łl]|[€$£%]|\b(?:PLN|EUR|USD|CHF|GBP)\b')
FEWEST_COMMAS = 2
MEASURE = re.compile(r'([^\d\s-]{0,3} ?)(-?\d[\d.,\s]*?)(\s?[^\d\s]{0,6})')
TOTAL = re.compile(r'\b(?:razem|suma|ogółem|łącznie|total|sum|summe|gesamt|insgesamt|importe)\b', re.I)
POLISH = re.compile(r'[ąęłśćżźńĄĘŁŚĆŻŹŃ]')
CERTAIN = ((re.compile(r'(?<=\d)(\s?)z[lI1|](?![^\W_])'), r'\1zł'), (re.compile(r'\bŻró([dt])'), r'Źró\1'), (re.compile(r'\bżró([dt])'), r'źró\1'), (re.compile(r'\bll(?=o[śs][ćc]|oczyn|oraz|ustr|umin)'), 'Il'))
CENT = 0.0151
WEIGHTS = ('unreadable', 'checksum', 'sum', 'no_such_date', 'digits', 'low_score')


@dataclass
class Spot:
    block: object
    cell: tuple | None
    number: int
    span: object
    begin: int
    kind: str = ''
    drawn: bool = False
    sure: list = field(default_factory=list)
    reasons: dict = field(default_factory=dict)

    def doubt(self, reason, *choices):
        found = self.reasons.setdefault(reason, [])
        found += [choice for choice in choices if choice.text not in {other.text for other in found}]

    @property
    def text(self):
        return self.span.text


@dataclass
class Value:
    spot: Spot
    value: float
    percent: bool
    column: int
    text: str


def poor_pages(document):
    return sum(is_poor(page) for page in document.pages)


def is_poor(page):
    spans = [span for block in page.blocks if block.kind not in ('formula', 'picture') for inner in ([inner for cell in block.cells for inner in cell.blocks] or [block]) for span in inner.spans if span.score is not None and not span.outline]
    letters = sum(len(span.text) for span in spans)
    return letters >= FEWEST_LETTERS and sum(len(span.text) for span in spans if span.score < BADLY_READ) >= letters * MUCH


def runs_of(page):
    pictures = [block.box for block in page.blocks if block.picture and block.box and block.kind != 'formula']
    for block in page.blocks:
        for place, inner in [((cell.row, cell.column), inner) for cell in block.cells for inner in cell.blocks] or [(None, block)]:
            spots, at = [], 0
            for number, span in enumerate(inner.spans):
                drawn = bool(span.box) and any(shared(span.box, box) > area(span.box) / 2 for box in pictures)
                spots.append(Spot(block, place, number, span, at, inner.kind, drawn))
                at += len(span.text)
            if spots:
                yield spots, inner.text


def mended(page, picture=None, in_picture=None):
    runs = list(runs_of(page))
    if picture is not None:
        mend_decimals(runs, picture, in_picture)
    text = '\n'.join(run for _, run in runs)
    if COMMA_LETTERS.search(text):
        for block in page.blocks:
            columns = defaultdict(list)
            for spots, _ in runs:
                if block.cells and spots[0].block is block and len(spots) == 1:
                    columns[spots[0].cell[1]].append(spots[0].span)
            for spans in columns.values():
                even_points(spans)
            even_points([span for spans in columns.values() for span in spans if MONEY.search(span.text)])
    if POLISH.search(text):
        for spots, _ in runs:
            for spot in spots:
                for pattern, value in CERTAIN:
                    spot.span.text = pattern.sub(value, spot.span.text)


def even_points(spans):
    numbers = [(span, found) for span in spans if MEASURE.fullmatch(' '.join(span.text.split())) and (found := DECIMAL.search(span.text))]
    if sum(found[2] == ',' for _, found in numbers) >= FEWEST_COMMAS:
        for span, found in numbers:
            span.text = f'{span.text[:found.start(2)]},{span.text[found.end(2):]}'


def touched(spots, start, end):
    return [spot for spot in spots if spot.begin < end and spot.begin + len(spot.text) > start]


def confirm(spots, start, end):
    for spot in touched(spots, start, end):
        spot.sure.append((start - spot.begin, end - spot.begin))


def question(spots, start, end, reason, *choices):
    found = touched(spots, start, end)
    if found:
        min(found, key=lambda spot: spot.span.score or 0).doubt(reason, *(choices if len(found) == 1 else ()))


def digits_from(text, start, count):
    seen, at, end = 0, start, start
    while at < len(text) and (text[at].isdigit() or seen and text[at] in ' -\n'):
        if text[at].isdigit():
            if seen == count:
                return None if text[at - 1].isdigit() else end
            seen, end = seen + 1, at + 1
        at += 1
    return end if seen == count else None


def check_numbers(spots, text):
    for key, count in NUMBERS.items():
        for label in LABELS[key].finditer(text):
            start = label.end()
            ends = [digits_from(text, start, size) for size in ((14, 9) if key == 'regon' else (count,))]
            end = next((end for end in ends if end and CHECKS[key](text[start:end])), None)
            if end:
                confirm(spots, start, end)
            else:
                question(spots, start, next(filter(None, ends), start + 1), 'checksum')


def valid_account(text, start, end):
    while end - start >= 15:
        if is_iban(text[start:end]):
            return end
        end = max(text.rfind(' ', start, end), text.rfind('\n', start, end))
    return None


def check_accounts(spots, text):
    starts = {label.end() for label in ACCOUNT_LABEL.finditer(text)}
    for found in [*(ACCOUNT.match(text, start) for start in starts), *FOREIGN_ACCOUNT.finditer(text)]:
        if not found or sum(sign.isdigit() for sign in found[0]) < SHORTEST_ACCOUNT - 4 * found[0][:2].isalpha():
            continue
        end = valid_account(text, found.start(), found.end())
        if end:
            confirm(spots, found.start(), end)
        else:
            question(spots, found.start(), found.end(), 'checksum')


def check_dates(spots, text):
    for found in DAY.finditer(text):
        day, month, year = (re.split(r'[./-]', found[0]) + [''])[:3]
        if not day_of(found[0]) and not day_of(f'{month}.{day}.{year}'):
            question(spots, *found.span(), 'no_such_date')


def replaced(spot, start, end, value, source):
    text = spot.text
    return Reading(f'{text[:start]}{value}{text[end:]}'.strip(), source)


def check_letters(spots):
    for spot in spots:
        for found in MIXED.finditer(spot.text):
            spot.doubt('digits', replaced(spot, *found.span(), found[0].translate(ALIKE), 'rule'))


def value_of(spot, column):
    found = MEASURE.fullmatch(' '.join(spot.text.split()))
    number = amount(found[2]) if found else None
    return Value(spot, number[0], '%' in found[3], column, spot.text) if number else None


def rows_with_values(block, runs):
    rows = defaultdict(list)
    heads = {(cell.row, cell.column) for cell in block.cells if cell.header}
    for spots, _ in runs:
        if spots[0].block is block and spots[0].cell not in heads and len(spots) == 1:
            value = value_of(spots[0], spots[0].cell[1])
            if value:
                rows[spots[0].cell[0]].append(value)
    return [sorted(row, key=lambda value: value.column) for _, row in sorted(rows.items())]


def close(one, two):
    return abs(one - two) <= CENT


def relations(row):
    plain, rates = [value for value in row if not value.percent], [value for value in row if value.percent][:1]
    for place, one in enumerate(plain):
        for after in range(place + 1, len(plain)):
            two = plain[after]
            for three in plain[after + 1:]:
                yield (one.column, two.column, three.column, 'plain'), one.value * two.value, [one, two, three]
                for rate in rates:
                    yield (one.column, two.column, three.column, 'taxed'), one.value * two.value * (1 + rate.value / 100), [one, two, rate, three]
            for rate in rates:
                yield (one.column, two.column, 'tax'), one.value * (1 + rate.value / 100), [one, rate, two]


def trust(values):
    for value in values:
        value.spot.sure.append((0, len(value.spot.text)))


def in_shape(text, value):
    digits = [sign for sign in text if sign.isdigit()]
    point = re.search(r'[.,](\d{1,2})(?!\d)', text)
    decimals = len(point[1]) if point else 0
    wanted = str(round(value * 10 ** decimals)).rjust(decimals + 1, '0')
    if len(wanted) != len(digits) or sum(one != two for one, two in zip(wanted, digits)) != 1:
        return None
    rest = iter(wanted)
    return ''.join(next(rest) if sign.isdigit() else sign for sign in text).strip()


def wrong(values, expected):
    result = values[-1]
    better = in_shape(result.text, expected)
    if better:
        return result.spot.doubt('sum', Reading(better, 'sum'))
    worst = min(values, key=lambda value: value.spot.span.score or 0)
    others = [value for value in values if value is not worst and not value.percent]
    factor = result.value / (expected / worst.value) if worst is not result and not worst.percent and expected and worst.value else None
    better = in_shape(worst.text, factor) if factor and others else None
    worst.spot.doubt('sum', *([Reading(better, 'sum')] if better else []))


def check_rows(rows):
    found, told = defaultdict(list), set()
    for number, row in enumerate(rows):
        for name, expected, values in relations(row):
            found[name].append((number, close(expected, values[-1].value), expected, values))
    fitting = {name: sum(fits for _, fits, _, _ in entries) for name, entries in found.items()}
    for name in sorted(found, key=lambda name: -fitting[name]):
        entries = found[name]
        real = sum(fits and all(value.value not in (0, 1) for value in values[:2]) for _, fits, _, values in entries)
        if not real or fitting[name] < 2 or fitting[name] * 2 <= len(entries):
            continue
        for number, fits, expected, values in entries:
            if fits:
                trust(values)
            elif number not in told:
                wrong(values, expected)
            told.add(number)


def check_sums(block, rows, runs):
    outside = [value for spots, _ in runs if spots[0].block is not block for spot in spots for value in amounts_in(spot)]
    totals = {cell.row for cell in block.cells if TOTAL.search(cell.text)}
    columns = defaultdict(list)
    for row in rows:
        for value in row:
            if not value.percent:
                columns[value.column].append(value)
    held = []
    for values in columns.values():
        *parts, last = values
        whole = sum(value.value for value in values)
        if len(parts) >= 2 and close(sum(value.value for value in parts), last.value) and last.value:
            trust(values)
            held.append(True)
        elif len(parts) >= 2 and last.spot.cell[0] in totals:
            held.append((parts, last))
        elif len(values) >= 2 and whole:
            for spot, start, end, value in outside:
                if close(value, whole):
                    trust(values)
                    spot.sure.append((start, end))
    if True in held:
        for entry in held:
            if entry is not True:
                parts, last = entry
                better = in_shape(last.text, sum(value.value for value in parts))
                last.spot.doubt('sum', *([Reading(better, 'sum')] if better else []))


def amounts_in(spot):
    for found in re.finditer(r'(?<![\d.,])\d[\d ]*(?:[.,]\d{3})*[.,]\d{2}(?!\d)', spot.text):
        value = amount(found[0])
        if value:
            yield spot, *found.span(), value[0]


def is_sure(spot):
    marks = [at for at, sign in enumerate(spot.text) if sign.isdigit()]
    return bool(marks) and all(any(start <= at < end for start, end in spot.sure) for at in marks)


def check_reading(spot):
    text, score = spot.text, spot.span.score
    proposed = [reading for reading in spot.span.readings if reading.source == 'rule']
    if proposed:
        return spot.doubt('digits', *proposed)
    if UNREAD in text:
        return spot.doubt('unreadable')
    if score is None or spot.drawn or not any(sign.isalnum() for sign in text):
        return None
    if any(sign.isdigit() for sign in text) and score < SURE_DIGITS and not is_sure(spot):
        return spot.doubt('digits')
    return spot.doubt('low_score') if score < SURE and not is_sure(spot) else None


def find_doubts(page):
    runs, doubts = list(runs_of(page)), []
    for spots, text in runs:
        check_numbers(spots, text)
        check_accounts(spots, text)
        check_dates(spots, text)
        check_letters(spots)
    for block in page.blocks:
        if block.cells:
            rows = rows_with_values(block, runs)
            check_rows(rows)
            check_sums(block, rows, runs)
    for spots, _ in runs:
        for spot in spots:
            check_reading(spot)
            reason = next((name for name in WEIGHTS if name in spot.reasons), None)
            if not reason:
                continue
            printed = as_printed(spot.span, spot.block, spot.number)
            others = [choice for name in WEIGHTS for choice in spot.reasons.get(name, ()) if choice.text != printed]
            name = f'p{page.number}-d{len(doubts)}'
            spot.span.doubt = name
            own = [] if reason == 'unreadable' else [Reading(printed, 'ocr', spot.span.score)]
            doubts.append(Doubt(name, spot.block.id, reason, spot.cell, spot.number, [*own, *others]))
    return doubts
