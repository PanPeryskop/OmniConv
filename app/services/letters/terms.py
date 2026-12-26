import calendar
import json
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from ...utils.exceptions import CodedError

RULES = json.loads(Path(__file__).with_name('rules.json').read_text(encoding='utf-8'))
CHECKED_ON = date.fromisoformat(RULES['checked_on'])
UNITS = ('days', 'working_days', 'weeks', 'months', 'years')
LONGEST = {'days': 3660, 'working_days': 1000, 'weeks': 520, 'months': 120, 'years': 10}
YEARS = range(1990, 2101)
DIRECT = ('hand', 'mailbox', 'electronic')
WAYS = (*DIRECT, *RULES['delivery'])
SATURDAY = 5


@dataclass
class Counted:
    last: date
    plain: date
    free: bool

    @property
    def moved(self):
        return self.last != self.plain


def easter(year):
    golden, century = year % 19, year // 100
    epact = (century - century // 4 - (8 * century + 13) // 25 + 19 * golden + 15) % 30
    moon = epact - epact // 28 * (1 - 29 // (epact + 1) * ((21 - golden) // 11))
    sunday = moon - (year + year // 4 + moon + 2 - century + century // 4) % 7
    month = 3 + (sunday + 40) // 44
    return date(year, month, sunday + 28 - 31 * (month // 4))


@lru_cache
def holidays(year):
    fixed = [date(year, item['month'], item['day']) for item in RULES['holidays']['fixed'] if year >= item.get('since', 0)]
    return frozenset([*fixed, *(easter(year) + timedelta(days) for days in RULES['holidays']['after_easter'])])


def is_free(day):
    return day.weekday() >= SATURDAY or day in holidays(day.year)


def next_working(day):
    while is_free(day):
        day += timedelta(1)
    return day


def months_later(day, count):
    year, month = divmod(day.year * 12 + day.month - 1 + count, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def later(start, amount, unit):
    if unit == 'working_days':
        day = start
        for _number in range(amount):
            day = next_working(day + timedelta(1))
        return day
    if unit in ('months', 'years'):
        return months_later(start, amount * (12 if unit == 'years' else 1))
    return start + timedelta(amount * (7 if unit == 'weeks' else 1))


def count(start, amount, unit, moves=False):
    if unit not in UNITS or type(amount) is not int or not 0 < amount <= LONGEST[unit] or start.year not in YEARS:
        raise CodedError('err_letter_term', 'This term cannot be counted')
    plain = later(start, amount, unit)
    return Counted(next_working(plain) if moves else plain, plain, is_free(plain))


def delivered(way, day, family):
    if way in DIRECT:
        return day, None
    rule = RULES['delivery'].get(way, {}).get(family)
    return (day + timedelta(rule['days']), rule) if rule else (None, None)
