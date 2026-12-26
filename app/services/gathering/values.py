import itertools
import re

from ...utils.spoken_numbers import joined, value_of
from ..quote_facts import month_of, plain_word

NUMBER_RE = re.compile(r'(?<![\w.,])[-−]?(?:\d{1,3}(?:[ \u00a0\u2009\u202f]\d{3})+|\d+)(?:[.,]\d+)*')
TIME_RE = re.compile(r'(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])')
HOUR_RE = re.compile(r'(?:\b(?:godz(?:inie|iny|ina)?|at|um|a las)\b\.?\s*)(\d{1,2})(?![\d:.,]|\s*(?:h|godz|min|zł|%|km))(?:\s*uhr)?', re.I)
UHR_RE = re.compile(r'\b(\d{1,2})\s*uhr\b', re.I)
FULL_DATE_RE = re.compile(r'(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)')
ISO_DATE_RE = re.compile(r'(?<!\d)(\d{4})-(\d{2})(?:-(\d{2}))?(?!\d)')
WORD_RE = re.compile(r'[^\W\d_]+')
YEAR = re.compile(r'(?:1[0-9]|20)\d\d')
UNIT_AFTER = re.compile(r'[\s\u00a0-]*(%|‰|°\s?[CF]?|€|\$|£|[^\W\d_]+(?:/[^\W\d_]+\d?)?[²³23]?)')
ABOUT_RE = re.compile(r'\b(?:około|ok|circa|ca|prawie|niemal|ponad|blisko|mniej więcej|about|almost|nearly|roughly|over|approximately|etwa|fast|rund|ungefähr|unos|unas|casi|aproximadamente)\b', re.I)
SCALES = {'tys': 1e3, 'tysiac': 1e3, 'tysiace': 1e3, 'tysiecy': 1e3, 'thousand': 1e3, 'tausend': 1e3, 'mln': 1e6, 'milion': 1e6, 'miliony': 1e6, 'milionow': 1e6, 'million': 1e6, 'millions': 1e6, 'millionen': 1e6,
          'millones': 1e6, 'mld': 1e9, 'miliard': 1e9, 'miliardy': 1e9, 'miliardow': 1e9, 'billion': 1e9, 'milliarden': 1e9}
DAY = 86400
UNITS = {
    'time': {1: 's sek sekunda sekundy sekund seconds second sekunden segundos', 60: 'min minuta minuty minut minutes minute minuten minutos', 3600: 'h godz godzina godziny godzin hours hour stunden stunde horas hora',
             DAY: 'dni dzien dnia doba doby dob days day tage tagen tag dias dia', 7 * DAY: 'tydzien tygodni tygodnie tygodnia weeks week wochen woche semanas semana',
             30.4 * DAY: 'miesiac miesiace miesiecy miesiaca months month monate monat monaten meses mes', 365 * DAY: 'rok roku lata lat years year jahre jahr jahren anos ano'},
    'pln': {1: 'zl pln zlotych zlote zloty'}, 'eur': {1: 'eur euro euros €'}, 'usd': {1: 'usd dolarow dolary dollars dollar $'},
    'length': {0.001: 'mm', 0.01: 'cm', 1: 'm metr metry metrow meters metres', 1000: 'km kilometrow kilometry kilometers'},
    'mass': {0.001: 'mg', 1: 'g gram gramy gramow', 1000: 'kg kilogram kilogramy kilogramow', 1e6: 't ton tony tona tons'}, 'volume': {0.001: 'ml', 1: 'l litr litry litrow liters'},
    'share': {1: '% proc procent percent prozent'}, 'heat': {1: '°c °'}, 'energy': {1: 'kwh', 1000: 'mwh'}, 'memory': {1: 'gb', 1000: 'tb'},
}
KNOWN = {name: (dimension, scale) for dimension, scales in UNITS.items() for scale, names in scales.items() for name in names.split()}
YEARLY = {'rok', 'roku', 'r'}
BEFORE_YEAR = re.compile(r'(?:\b(?:w|we|od|do|z|ze|roku|rok|in|since|until|from|year|im|jahr|seit|bis|en|desde|hasta|ano|año)|[(–-])\s*$', re.I)
UNSURE = {'march'}


def as_number(text):
    text = re.sub(r'[ \u00a0\u2009\u202f]', '', text).replace('−', '-')
    if re.fullmatch(r'-?\d{1,3}(?:[.,]\d{3})+', text) and not text.lstrip('-').startswith('0'):
        return float(re.sub(r'[.,]', '', text))
    whole, _mark, rest = text.replace(',', '.').rpartition('.')
    return float(f'{whole.replace(".", "")}.{rest}') if whole else float(text)


def unit_after(text, end):
    found = UNIT_AFTER.match(text, end)
    if not found:
        return '', end
    return plain_word(found[1].replace(' ', '')), found.end()


def measured(number, text, start, end):
    unit, after = unit_after(text, end)
    if unit in SCALES:
        number, end = number * SCALES[unit], after
        unit, after = unit_after(text, end)
    if unit in KNOWN:
        dimension, scale = KNOWN[unit]
        return {'kind': dimension, 'value': number * scale, 'text': text[start:after].strip()}
    kind = f'count:{unit[:5]}' if unit and '/' not in unit and len(unit) > 3 else f'unit:{unit}' if unit and '/' in unit else 'number'
    return {'kind': kind, 'value': number, 'text': text[start:end].strip()}


def hide(text, start, end):
    return f'{text[:start]}{" " * (end - start)}{text[end:]}'


def dates_of(text):
    for pattern, order in ((FULL_DATE_RE, (1, 2, 3)), (ISO_DATE_RE, (3, 2, 1))):
        for found in list(pattern.finditer(text)):
            day, month, year = (int(found[part]) if found[part] else None for part in order)
            if month and month <= 12:
                yield {'kind': 'date', 'value': (day, month, year), 'text': found[0]}, found.span()


def named_dates(text):
    words = list(re.finditer(r'\d+|[^\W\d_]+', text))
    for place, word in enumerate(words):
        month = None if word[0].isdigit() or len(word[0]) < 3 else month_of(word[0])
        if not month:
            continue
        start, end, day, year, run = word.start(), word.end(), None, None, []
        first = place - 1
        if first >= 0 and words[first][0] in ('de', 'of'):
            first -= 1
        if first >= 0 and words[first][0].isdigit() and int(words[first][0]) <= 31:
            day, start = int(words[first][0]), words[first].start()
        else:
            while first >= 0 and (value := value_of(words[first][0])):
                run.insert(0, value)
                start, first = words[first].start(), first - 1
            day = next((value for value in joined(run) if value <= 31), None) if run else None
        after = place + 1
        if day is None and after < len(words) and words[after][0].isdigit() and int(words[after][0]) <= 31:
            day, end, after = int(words[after][0]), words[after].end(), after + 1
        if after < len(words) and YEAR.fullmatch(words[after][0]):
            year, end = int(words[after][0]), words[after].end()
        if day or len(word[0]) > 4 and word[0].casefold() not in UNSURE or word[0].casefold() == 'maju':
            yield {'kind': 'date', 'value': (day, month, year), 'text': text[start:end]}, (start, end)


def spoken(text):
    runs, words = [], list(WORD_RE.finditer(text))
    for word in words:
        value = value_of(word[0])
        if value is None:
            continue
        if runs and not text[runs[-1][-1][1].end():word.start()].strip():
            runs[-1].append((value, word))
        else:
            runs.append([(value, word)])
    for run in runs:
        start, end = run[0][1].start(), run[-1][1].end()
        for number in list(joined([value for value, _word in run]))[-1:]:
            found = measured(float(number), text, start, end)
            if number > 2 or found['kind'] in UNITS:
                yield found


def values_of(text):
    made, rest = [], text
    for finder in (dates_of, named_dates):
        for found, (start, end) in list(finder(rest)):
            made.append(found)
            rest = hide(rest, start, end)
    for pattern in (TIME_RE, HOUR_RE, UHR_RE):
        for found in list(pattern.finditer(rest)):
            hour, minute = int(found[1]), int(found[2]) if pattern is TIME_RE else 0
            if hour <= 24 and minute < 60:
                made.append({'kind': 'hour', 'value': hour * 60 + minute, 'text': found[0].strip()})
                rest = hide(rest, *found.span())
    for found in NUMBER_RE.finditer(rest):
        unit, _after = unit_after(rest, found.end())
        if YEAR.fullmatch(found[0]) and (unit in YEARLY or unit not in KNOWN and unit not in SCALES and (len(unit) < 4 or BEFORE_YEAR.search(rest[:found.start()]))):
            made.append({'kind': 'year', 'value': int(found[0]), 'text': found[0]})
        else:
            made.append(measured(as_number(found[0]), rest, *found.span()))
    return made + list(spoken(NUMBER_RE.sub(lambda found: ' ' * len(found[0]), rest)))


def same_value(first, second, loose=False):
    if first['kind'] == 'date':
        return all(one is None or other is None or one == other for one, other in zip(first['value'], second['value']))
    one, other = first['value'], second['value']
    margin = 0.1 if loose else 0.021 if first['kind'] == 'time' else 1e-6
    return abs(one - other) <= margin * max(abs(one), abs(other))


def years_of(text):
    return {found['value'] for found in values_of(text) if found['kind'] == 'year'} | {found['value'][2] for found in values_of(text) if found['kind'] == 'date' and found['value'][2]}


def kinds_match(first, second):
    return first == second or {first.partition(':')[0], second.partition(':')[0]} <= {'number', 'count'} and 'number' in (first, second)


def different(first, second, loose=False):
    made = []
    for one, group in itertools.groupby(sorted(first, key=lambda value: value['kind']), key=lambda value: value['kind']):
        own, theirs = list(group), [value for value in second if kinds_match(one, value['kind'])]
        if not theirs:
            continue
        mine_left = [value for value in own if not any(same_value(value, other, loose) for other in theirs if other['kind'] == value['kind'] or value['kind'] != 'date')]
        theirs_left = [value for value in theirs if not any(same_value(value, other, loose) for other in own)]
        if mine_left and theirs_left:
            made.append((mine_left[0], theirs_left[0]))
    return made
