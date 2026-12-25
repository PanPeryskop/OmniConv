import re
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .model import GENERAL

MARKS = {'en': ('.', ','), 'pl': (',', '\u00a0'), 'de': (',', '.'), 'es': (',', '.')}
SHORT_DATES = {'pl': 'dd.mm.yyyy', 'de': 'dd.mm.yyyy', 'es': 'dd/mm/yyyy'}
LOCAL_DATE = re.compile(r'mm-dd-yy|m/d/yyyy|\[\$-(?:x-sysdate|F800)\].*', re.I)
MONTHS = {
    'en': 'January February March April May June July August September October November December',
    'pl': 'styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień',
    'de': 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember',
    'es': 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre',
}
DAYS = {
    'en': 'Monday Tuesday Wednesday Thursday Friday Saturday Sunday',
    'pl': 'poniedziałek wtorek środa czwartek piątek sobota niedziela',
    'de': 'Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag',
    'es': 'lunes martes miércoles jueves viernes sábado domingo',
}
SECTION = re.compile(r'"[^"]*"|\\.|\[[^\]]*\]|;|.', re.S)
PIECE = re.compile(r'"([^"]*)"|\\(.)|\[\$([^\]-]*)[^\]]*\]|\[[^\]]*\]|_.|\*.|([#0?][#0?,]*(?:\.[#0?]*)?,*|\.[#0?]+,*)(E[+-]0+)?|(.)', re.S | re.I)
TIME_PIECE = re.compile(r'"([^"]*)"|\\(.)|\[(h+|m+|s+)\]|\[[^\]]*\]|_.|\*.|(AM/PM|A/P)|(y+|m+|d+|h+|s+(?:[.,]0+)?)|(.)', re.S | re.I)
LONGEST = 11


def exact(value):
    text = f'{value:.15g}'
    return format(Decimal(text), 'f') if 'e' in text else text


def raw(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'TRUE' if value else 'FALSE'
    if isinstance(value, float):
        return exact(value)
    if isinstance(value, datetime):
        return value.strftime('%H:%M:%S' if value.year < 1900 else '%Y-%m-%d' if value.time() == time() else '%Y-%m-%d %H:%M:%S')
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return elapsed(value)
    return str(value)


def elapsed(value):
    seconds = round(value.total_seconds())
    sign, seconds = ('-', -seconds) if seconds < 0 else ('', seconds)
    return f'{sign}{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}'


def sections(pattern):
    parts = ['']
    for token in SECTION.findall(pattern):
        if token == ';':
            parts.append('')
        else:
            parts[-1] += token
    return parts


def general(value, decimal):
    if isinstance(value, int):
        return str(value)
    size = abs(value)
    text = f'{value:.{LONGEST - 1}g}' if not size or 1e-5 <= size < 1e11 else f'{value:.6G}'
    return text.replace('.', decimal)


def rounded(value, places):
    return Decimal(exact(value)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def grouped(digits, mark):
    return re.sub(r'(?<=\d)(?=(?:\d{3})+$)', mark, digits)


def digits(value, pattern, power, decimal, thousands):
    value /= 1000 ** (len(pattern) - len(pattern.rstrip(',')))
    whole, _, rest = pattern.rstrip(',').partition('.')
    if power:
        text = f'{value:.{len(rest)}E}'
        size = len(power) - 2
        mantissa, exponent = text.split('E')
        return f"{mantissa.replace('.', decimal)}E{exponent[0] if exponent[0] == '-' or power[1] == '+' else ''}{exponent[1:].lstrip('0').rjust(size, '0')}"
    text = format(rounded(value, len(rest)), 'f')
    front, _, back = text.partition('.')
    front = front.rjust(whole.replace(',', '').count('0'), '0')
    if not whole.replace(',', '').count('0') and front == '0':
        front = ''
    if ',' in whole:
        front = grouped(front, thousands)
    optional = len(rest) - len(rest.rstrip('#?'))
    while optional and back.endswith('0'):
        back, optional = back[:-1], optional - 1
    return front + (decimal + back if back else '')


def number(value, pattern, language):
    decimal, thousands = MARKS.get(language, MARKS['en'])
    parts = sections(pattern)
    chosen = parts[0]
    if len(parts) > 1 and value < 0:
        chosen, value = parts[1], -value
    elif len(parts) > 2 and value == 0:
        chosen = parts[2]
    negative, value = value < 0, abs(value)
    if re.fullmatch(r'(?:\[[^\]]*\])*General', chosen, re.I) or '/' in re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', '', chosen):
        return general(-value if negative else value, decimal)
    found = list(PIECE.finditer(chosen))
    value = value * 100 ** sum(piece[6] == '%' for piece in found) if isinstance(value, int) else float(Decimal(exact(value)) * 100 ** sum(piece[6] == '%' for piece in found))
    result, written = [], False
    for piece in found:
        if piece[4]:
            result.append('' if written else digits(value, piece[4], piece[5], decimal, thousands))
            written = True
        else:
            result.append(next((text for text in (piece[1], piece[2], piece[3], piece[6]) if text is not None), ''))
    text = ''.join(result).strip()
    return f'-{text}' if negative and any(letter in '123456789' for letter in text) else text


def moment(value, pattern, language):
    if isinstance(value, timedelta):
        return elapsed(value)
    whole = value if isinstance(value, datetime) else datetime.combine(value, time()) if isinstance(value, date) else datetime.combine(date(1900, 1, 1), value)
    if LOCAL_DATE.fullmatch(pattern):
        pattern = SHORT_DATES.get(language, 'yyyy-mm-dd')
        if whole.time() != time():
            pattern += ' hh:mm'
    pieces = list(TIME_PIECE.finditer(sections(pattern)[0]))
    half = any(piece[4] for piece in pieces)
    kinds = [(piece[5] or piece[3] or '').lower() for piece in pieces]
    clock = [index for index, kind in enumerate(kinds) if kind[:1] in ('h', 's')]
    result = []
    for index, piece in enumerate(pieces):
        kind = kinds[index]
        if not kind:
            result.append(('AM' if whole.hour < 12 else 'PM') if piece[4] else next((text for text in (piece[1], piece[2], piece[6]) if text is not None), ''))
            continue
        letter, size = kind[0], len(kind)
        real = [place for place, other in enumerate(kinds) if other]
        at = real.index(index)
        near = {real[at - 1] if at else None, real[at + 1] if at + 1 < len(real) else None}
        minutes = letter == 'm' and size < 3 and any(place in near and (kinds[place][0] == 'h') == (place < index) for place in clock)
        if letter == 'y':
            result.append(f'{whole.year:04}' if size > 2 else f'{whole.year % 100:02}')
        elif letter == 'd':
            name = DAYS.get(language, DAYS['en']).split()[whole.weekday()]
            result.append(name if size > 3 else name[:3] if size == 3 else f'{whole.day:0{size}}')
        elif letter == 'm' and not minutes:
            name = MONTHS.get(language, MONTHS['en']).split()[whole.month - 1]
            result.append(name if size > 3 else name[:3] if size == 3 else f'{whole.month:0{size}}')
        elif letter == 'h':
            result.append(f'{(whole.hour % 12 or 12) if half else whole.hour:0{size}}')
        else:
            result.append(f'{whole.minute if letter == "m" else whole.second:0{min(size, 2)}}')
    return ''.join(result).strip()


def shown(cell, language='en'):
    value, pattern = cell.value, cell.format or GENERAL
    if cell.text is not None:
        return cell.text
    if value is None:
        return ''
    if isinstance(value, (datetime, date, time, timedelta)):
        return raw(value) if pattern in (GENERAL, '@') else moment(value, pattern, language)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return raw(value)
    if pattern in (GENERAL, '@'):
        return general(value, MARKS.get(language, MARKS['en'])[0])
    return number(value, pattern, language)
