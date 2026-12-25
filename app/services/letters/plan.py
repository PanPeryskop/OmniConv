from datetime import date

from ...utils.exceptions import CodedError
from .terms import RULES, SATURDAY, WAYS, count, delivered

PLACES = ('pl', 'eu', 'far')
MOVING = ('court', 'office', 'zus', 'tax')
OLDEST = 366 * 3


def received_day(value, way, today):
    if value in (None, ''):
        return None
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise CodedError('err_letter_day', 'This is not a date') from None
    if way not in WAYS:
        raise CodedError('err_letter_way', 'Choose how the letter came')
    if day > today or (today - day).days > OLDEST:
        raise CodedError('err_letter_day', 'This day cannot be right')
    return day


def source_of(rule):
    act = RULES['acts'][rule['act']]
    return {'base': rule['base'], 'act': act['name'], 'journal': act['journal'], 'url': act['url']}


def dated(item, start, amount, unit, moves, today, polish=True):
    counted = count(start, amount, unit, moves)
    free = counted.free if polish else counted.plain.weekday() >= SATURDAY
    return {**item, 'state': 'dated', 'start': start, 'last': counted.last, 'plain': counted.plain, 'moved': counted.moved, 'free': free and not counted.moved, 'left': (counted.last - today).days}


def unknown(item, reason):
    return {**item, 'state': 'unknown', 'reason': reason}


def letter_term(term, letter, start, moves, today, same):
    item = {'source': 'letter', **{name: term[name] for name in ('purposes', 'amount', 'unit', 'event', 'said', 'quote', 'place')}}
    if term['event'] == 'fixed':
        return {**item, 'state': 'dated', 'start': None, 'last': term['day'], 'plain': term['day'], 'moved': False, 'free': False, 'left': (term['day'] - today).days}
    event = 'receipt' if not term['event'] and same else term['event']
    if term['unit'] == 'working_days' and letter.language != 'pl':
        return unknown(item, 'working_days')
    if event in ('', 'other'):
        return unknown(item, 'event' if event else 'start')
    if event == 'letter' and (not letter.written() or letter.fields['written']['unsure']):
        return unknown(item, 'written')
    if event == 'receipt' and not start:
        return start_missing(item, start)
    try:
        return dated(item, {'letter': letter.written(), 'day': term['day'], 'receipt': start}[event], term['amount'], term['unit'], moves, today, letter.language == 'pl')
    except CodedError:
        return unknown(item, 'start')


def start_missing(item, start):
    return {**item, 'state': 'waiting'} if start is None else unknown(item, 'delivery')


def law_term(name, letter, way, start, today):
    rule = RULES['terms'][name]
    item = {'source': 'law', 'rule': name, 'purposes': [rule['purpose']], 'amount': rule['amount'], 'unit': rule['unit'], 'event': 'receipt', 'quote': '', 'said': '', 'place': None, **source_of(rule)}
    if name == 'fine_absent' and way == 'mailbox':
        item['event'] = 'letter'
        start = letter.written() if letter.written() and not letter.fields['written']['unsure'] else False
        if not start:
            return unknown(item, 'written')
    return dated(item, start, rule['amount'], rule['unit'], 'counting' in rule, today) if start else start_missing(item, start)


def restored(rule):
    found = RULES['restore'].get(rule.get('restore'))
    return {'amount': found.get('amount', 0), 'unit': found.get('unit', ''), **source_of(found)} if found else None


def length_of(item):
    return (item['amount'] * 7, 'days') if item['unit'] == 'weeks' else (item['amount'], item['unit'])


def agrees(item, law):
    return item['state'] == law['state'] and (item.get('last') == law.get('last') if law['state'] == 'dated' else item['event'] == law['event'] and length_of(item) == length_of(law))


def plan_of(letter, received=None, way='', place='pl', today=None):
    today = today or date.today()
    if place not in PLACES:
        raise CodedError('err_letter_way', 'Choose where the letter came')
    day = received_day(received, way, today)
    start, delivery = delivered(way, day, letter.family) if day else (None, None)
    if day and not start:
        start = False
    name = letter.rule(place)
    rule = RULES['terms'][name] if name else None
    moves = letter.language == 'pl' and letter.family in MOVING
    items = []
    for term in letter.terms:
        same = rule and rule['purpose'] in term['purposes'] and (term['amount'], term['unit']) == (rule['amount'], rule['unit'])
        items.append(letter_term(term, letter, start, moves, today, same))
    items = without_repeats(items)
    law, differs = law_term(name, letter, way, start, today) if rule else None, False
    if law:
        alike = [item for item in items if rule['purpose'] in item['purposes'] and item['source'] == 'letter']
        agreeing = [item for item in alike if agrees(item, law)]
        for item in agreeing:
            item['agrees'] = {'rule': name, **source_of(rule)}
        enough = rule.get('least') and alike and not any(item['state'] == law['state'] == 'dated' and item['last'] < law['last'] for item in alike)
        if not agreeing and not enough:
            differs = any(item['state'] in ('dated', 'waiting') for item in alike)
            items.append(law)
    mine = [item for item in items if item['purposes'] and item['purposes'] != ['theirs']]
    ready = sorted((item for item in mine if item['state'] == 'dated'), key=lambda item: item['last'])
    waiting = any(item['state'] == 'waiting' for item in mine)
    first = None if waiting or not ready else ready[0]
    late = bool(first and first['left'] < 0)
    following = next((item for item in ready if item['left'] >= 0), None) if late else None
    items.sort(key=place_in_list)
    return {
        'items': items, 'first': position(items, first), 'next': position(items, following), 'state': 'ask' if waiting else 'dated' if first else 'none', 'late': late, 'differs': differs,
        'unclear': any(item['state'] == 'unknown' for item in mine) or bool(letter.unread), 'received': day, 'way': way if day else '', 'counts_from': start or None, 'delivery': {**source_of(delivery), 'days': delivery['days'], 'note': delivery.get('note', '')} if delivery else None,
        'undelivered': start is False, 'early': bool(day and letter.written() and day < letter.written()), 'restore': restored(rule) if late and rule and rule['purpose'] in first['purposes'] else None,
        'counting': source_of(RULES['counting'][rule['counting'] if rule and 'counting' in rule else letter.family]) if moves and (letter.family in RULES['counting'] or rule) else None,
        'holidays': source_of(RULES['holidays']), 'rule': name or '', 'complaint': source_of(RULES['terms']['complaint']) if letter.remark == 'complaint' else None,
    }


def position(items, wanted):
    return next((number for number, item in enumerate(items) if item is wanted), None)


def place_in_list(item):
    return 'theirs' in item['purposes'] or not item['purposes'], ('dated', 'waiting', 'unknown').index(item['state']), item.get('last') or date.max


def without_repeats(items):
    kept = []
    for item in items:
        key = (item['state'], item.get('last'), item['amount'], item['unit'], item['event'])
        twin = next((other for other in kept if (other['state'], other.get('last'), other['amount'], other['unit'], other['event']) == key), None)
        if twin and ('theirs' in twin['purposes']) == ('theirs' in item['purposes']):
            twin['purposes'] = list(dict.fromkeys([*twin['purposes'], *item['purposes']]))
        else:
            kept.append({**item, 'purposes': list(item['purposes'])})
    return kept
