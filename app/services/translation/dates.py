import re
from functools import lru_cache

NAMES = {
    'pl': ('stycznia styczeń sty', 'lutego luty lut', 'marca marzec mar', 'kwietnia kwiecień kwi', 'maja maj', 'czerwca czerwiec cze', 'lipca lipiec lip', 'sierpnia sierpień sie', 'września wrzesień wrz', 'października październik paź', 'listopada listopad lis', 'grudnia grudzień gru'),
    'en': ('january jan', 'february feb', 'march mar', 'april apr', 'may', 'june jun', 'july jul', 'august aug', 'september sept sep', 'october oct', 'november nov', 'december dec'),
    'de': ('januar jänner jan', 'februar feber feb', 'märz mär', 'april apr', 'mai', 'juni jun', 'juli jul', 'august aug', 'september sept sep', 'oktober okt', 'november nov', 'dezember dez'),
    'es': ('enero ene', 'febrero feb', 'marzo mar', 'abril abr', 'mayo may', 'junio jun', 'julio jul', 'agosto ago', 'septiembre setiembre sept sep', 'octubre oct', 'noviembre nov', 'diciembre dic'),
    'fr': ('janvier janv', 'février févr', 'mars', 'avril avr', 'mai', 'juin', 'juillet juil', 'août', 'septembre sept', 'octobre oct', 'novembre nov', 'décembre déc'),
    'it': ('gennaio gen', 'febbraio feb', 'marzo mar', 'aprile apr', 'maggio mag', 'giugno giu', 'luglio lug', 'agosto ago', 'settembre set', 'ottobre ott', 'novembre nov', 'dicembre dic'),
    'uk': ('січня січень січ', 'лютого лютий лют', 'березня березень бер', 'квітня квітень кві', 'травня травень тра', 'червня червень чер', 'липня липень лип', 'серпня серпень сер', 'вересня вересень вер', 'жовтня жовтень жов', 'листопада листопад лис', 'грудня грудень гру'),
    'cs': ('ledna leden led', 'února únor úno', 'března březen bře', 'dubna duben dub', 'května květen kvě', 'června červen čvn', 'července červenec čvc', 'srpna srpen srp', 'září zář', 'října říjen říj', 'listopadu listopad lis', 'prosince prosinec pro'),
}
CAPITAL = ('en', 'de')
DAY = r'(\d{1,2})(?:st|nd|rd|th|er|\.|º|ª)?'
UNTIL = '(?:bis zum|bis|to|do|al|au|až|до|auf den)'
NUMERIC = re.compile(r'(?<![\d.,/-])(\d{1,2})([./-])\s?(\d{1,2})\2\s?(\d{4}|\d{2})(?![\d/-])')
ISO = re.compile(r'(?<![\d-])(\d{4})([-./])(\d{1,2})\2(\d{1,2})(?![\d-])')
TIME = re.compile(r'(?<![\d:])([01]?\d|2[0-4]):([0-5]\d)(?::([0-5]\d))?(?!:?\d)(?:\s*([ap])\.?\s?m\b\.?)?', re.I)


@lru_cache(maxsize=16)
def month_patterns(language):
    months = {name: number for number, names in enumerate(NAMES.get(language, ()), 1) for name in names.split()}
    if not months:
        return months, None, None, None
    ordered = sorted(months, key=len, reverse=True)
    if language in CAPITAL:
        ordered = [form for name in ordered for form in (name.capitalize(), name.upper())]
    name = rf'({"|".join(ordered)})(?!\w)\.?'
    flags = 0 if language in CAPITAL else re.I
    year = r'(?:,?\s+(?:de\s+|del\s+)?(\d{4})(?!\d))?'
    day_first = re.compile(rf'(?<![\d.,])(?:{DAY}\s?(?:[-–]|{UNTIL}\s)\s?)?{DAY}\s+(?:de\s+|of\s+)?{name}{year}', flags)
    month_first = re.compile(rf'(?<!\w){name}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s?[-–]\s?(\d{{1,2}}))?(?![\d.]){year}') if language == 'en' else None
    month_only = re.compile(rf'(?<!\w){name}\s+(?:de\s+|del\s+)?(\d{{4}})(?!\d)', flags)
    return months, day_first, month_first, month_only


def real(day, month):
    return 1 <= day <= 31 and 1 <= month <= 12


def full_year(text):
    return int(text) if len(text) == 4 else 2000 + int(text) if int(text) < 70 else 1900 + int(text)


def take_dates(text, language):
    found = []

    def numeric(match):
        first, second, year = int(match[1]), int(match[3]), full_year(match[4])
        orders = [(second, first)]
        if match[2] != '.' and language in ('en', 'und') and first != second:
            orders.append((first, second))
        dates = frozenset((year, month, day) for month, day in orders if real(day, month))
        if not dates:
            return match[0]
        found.append(dates)
        return ' '

    def iso(match):
        if not real(int(match[4]), int(match[3])):
            return match[0]
        found.append(frozenset({(int(match[1]), int(match[3]), int(match[4]))}))
        return ' '

    text = NUMERIC.sub(numeric, ISO.sub(iso, text))
    months, day_first, month_first, month_only = month_patterns(language)
    if not months:
        return text, found

    def add(name, year, *days):
        month = months[name.casefold()]
        if any(day and not real(int(day), month) for day in days):
            return False
        found.extend(frozenset({(int(year) if year else None, month, int(day) if day else None)}) for day in days)
        return True

    text = day_first.sub(lambda match: ' ' if add(match[3], match[4], *filter(None, (match[1], match[2]))) else match[0], text)
    if month_first:
        text = month_first.sub(lambda match: ' ' if add(match[1], match[4], *filter(None, (match[2], match[3]))) else match[0], text)
    text = month_only.sub(lambda match: ' ' if add(match[1], match[2], None) else match[0], text)
    return text, found


def take_times(text):
    found = []

    def time(match):
        hour, half = int(match[1]), (match[4] or '').lower()
        if half and 1 <= hour <= 12:
            hour = hour % 12 + (12 if half == 'p' else 0)
        found.append((hour, int(match[2]), int(match[3] or 0)))
        return ' '

    return TIME.sub(time, text), found
