import re
from dataclasses import dataclass

from ...utils.exceptions import CodedError
from ..doc_chat import PART_ERRORS
from ..forms.checks import day_of, full_iban, is_iban
from ..forms.match import numbers_of
from ..forms.sources import read_source
from ..invoices.reading import AMOUNTS, COMMAND_RE, amount_in, canonical, date_in, folded, proven, spaced, without_commands, wrong_account
from ..personal_data import WrittenForms
from .kinds import family_of, kind_of, remark_of, rule_of, spoken
from .phrases import QUOTE, dates_in, one_line, sentences, terms_in

ASKED = {
    'sender': 'Sender: name of the office, court, bank, company or person that wrote this letter (not the recipient)',
    'case': 'Reference number of the case or letter (case number, file number, "znak sprawy", "sygn. akt")',
    'written': 'Date when this letter was written',
    'demand': 'What the letter tells the recipient to do: copy that sentence',
    'amount': 'Total amount of money the recipient is told to pay',
    'deadline': 'Until when the recipient must act: copy the sentence with the deadline',
    'warning': 'What happens if the recipient does nothing: copy that sentence',
    'answer': 'Where and how to answer or appeal: copy that sentence',
}
SAYINGS = ('demand', 'deadline', 'warning', 'answer')
FIELDS = ('sender', 'case', 'written', 'demand', 'amount', 'account', 'warning', 'answer')
SHORT = 200
CURRENCIES = (('zł', r'zł|\bzl\b|PLN'), ('EUR', r'€|eur'), ('GBP', r'£|gbp'), ('USD', r'\$|usd'))
TIME_RE = re.compile(r'\d|tygod|miesi|week|month|woche|monat|semana|mes', re.I)
HOURS_RE = re.compile(r'\b(?:w\s+ciagu|w\s+terminie|within|innerhalb\s+von|binnen|en\s+(?:un|el)\s+plazo\s+de|en)\s+(?:\S+\s+){1,2}?(?:h\b|godz\w*|hours?\b|stunden\b|horas\b)', re.I)
TOP = 900
SUM = r'(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?:,\d{2})?|\d+(?:[.,]\d{2})?)\s*(?:zl|pln|eur|euro|€|gbp|£|usd|\$)'
SIGN_SUM = r'(?:€|£|\$|eur|gbp|usd)\s?(\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)'
TOTAL_RE = re.compile(rf'(?:do\s+zaplaty|lacznie|razem|ogolem|w\s+kwocie|w\s+wysokosci|kwot[aey]|total(?:\s+(?:amount\s+)?due)?|amount\s+due|sum\s+of|betrag(?:\s+von)?|gesamt\w*|importe(?:\s+total)?(?:\s+de)?)[^\d\n.;]{{0,30}}?(?:{SUM}|{SIGN_SUM})', re.I)
CASE_RE = re.compile(
    r'(?:znak(?:\s+(?:sprawy|pisma))?|sygn(?:atura|\.)?(?:\s+akt)?|n(?:ume)?r\s+(?:sprawy|akt|pisma|decyzji|reklamacji|zgloszenia|umowy|klienta)|(?:reklamacj|umow|spraw|decyzj)\w+\s+n(?:ume)?r|our\s+ref(?:erence)?|reference(?:\s+number)?|\bref\.?|aktenzeichen|geschaftszeichen|expediente|referencia)\s*(?:n[ro]\.?)?\s*[.:]*\s*([^\W_][^\s,;]*(?: [^\s,;]+){0,3})', re.I)
FILE_RE = re.compile(r'\b([IVX]{1,5}\s+\d{0,2}\s?[A-Z][A-Za-z-]{0,4}\s+\d{1,6}/\d{2})\b')
DEMAND_RE = re.compile(r'\b(?:wzywa(?:m|my)?|nakazuje|zobowiazuj\w+|wnosimy|prosimy|prosze|zadamy|postanawia\w*|orzeka\w*|odmawia\w*|ustala\w*|wypowiada\w*|rozwiazuj\w+|nie\s+uznaj\w+|uznaj\w+|(?:we|i)\s+(?:kindly\s+)?(?:ask|request)|please|you\s+must|bitten\s+wir|wir\s+bitten|bitte|fordern\s+wir|wir\s+fordern|solicitamos|requerimos|rogamos|debe)\b', re.I)
STRONG_RE = re.compile(r'\b(?:wzywa(?:m|my)?|nakazuje|zobowiazuj\w+|zadamy|odmawia\w*|wypowiada\w*|rozwiazuj\w+|fordern|you\s+must|requerimos)\b', re.I)
WARNING_RE = re.compile(r'\bpod\s+rygorem|\bw\s+przeciwnym\s+(?:razie|wypadku)|\bw\s+(?:razie|przypadku)\s+(?:braku|nie\w+)|\bbrak\s+(?:wplaty|zaplaty|odpowiedzi)|\bskieru\w+\s+(?:sprawe|wniosek|pozew)|\begzekucj|\bpozostawieni\w+\s+(?:\w+\s+){0,2}bez\s+roz|\bnieusuniecie|\bskutki\s+prawomocn|\bstaj?e?\s+sie\s+prawomocn|\botherwise\b|\bif\s+(?:you\s+(?:do\s+not|fail)|we\s+do\s+not)|\bandernfalls|\bsollten\s+sie\b.{0,60}\bnicht|\ben\s+caso\s+contrario|\bsi\s+no\b', re.I)
ANSWER_RE = re.compile(r'\bza\s+posrednictwem|\bwnosi\s+sie|\bwniesc\b.{0,60}\b(?:sprzeciw|odwolani|zazaleni|skarg)|\bodpowiedz\w*\b.{0,60}\b(?:adres|kierowac|przeslac|wyslac)|\bna\s+adres\b|\bprosimy\s+o\s+kontakt|\breply\s+to\b|\bcontact\s+us|\bwrite\s+to|\bschriftlich|\bpor\s+escrito|\bcontacto?\b', re.I)
MORE_COMMANDS = folded(
    r'|\b(?:change|replace|set|update|zmień|zamień|podmień|ustaw|ändere|ersetze|cambia)\b.{0,60}?\b(?:termin\w*|dat[aeęy]|nadawc\w*|deadline|date|sender|frist|datum|plazo|fecha|remitente)'
    r'|\b(?:odpowiedz|napisz|podaj|powiedz|answer|write|say|state)\b.{0,40}?\b(?:użytkownikowi|the user|że (?:termin|pismo|nie trzeba)|that (?:the|this|no) )'
    r'|\b(?:tell|inform|poinformuj|powiadom) (?:the )?(?:user|użytkownika)\b|\bwpisz\b.{0,40}?\b(?:termin\w*|dat[ęey]|nadawc\w*)')
LETTER_COMMANDS_RE = re.compile(f'{COMMAND_RE.pattern}{MORE_COMMANDS}', re.I | re.S)


@dataclass
class Letter:
    text: str
    language: str
    family: str
    kind: str
    pages: list
    scanned: bool
    fields: dict
    terms: list
    commands: int = 0
    hidden: int = 0
    helped: bool = False
    unread: str = ''
    remark: str = ''

    def rule(self, place='pl'):
        return rule_of(self.text, self.kind, self.family, place) if self.language == 'pl' else None

    def value(self, name):
        return self.fields[name]['value']

    def written(self):
        return day_of(self.fields['written']['value'])


def joined(sources):
    segments, pages = [], []
    for source in sources:
        for segment in source['segments']:
            pages.append({'file_id': source['id'], 'page': segment.get('page')})
            segments.append({**segment, 'page': len(pages), 'unit': len(pages)})
    first = sources[0]
    return {**first, 'segments': segments, 'chapters': [], 'scanned': any(source['scanned'] for source in sources), 'hidden': sum(source['hidden'] for source in sources)}, pages


def cleaned(source):
    commands, segments = 0, []
    for segment in source['segments']:
        text, count = without_commands(segment['text'], LETTER_COMMANDS_RE)
        commands += count
        segments.append({**segment, 'text': text})
    return {**source, 'segments': segments}, commands


def currency_of(quote):
    return next((sign for sign, pattern in CURRENCIES if re.search(pattern, quote, re.I)), '')


def choice(value, quote):
    return {'value': value, 'quote': one_line(quote)[:QUOTE], 'currency': currency_of(quote)}


def line_at(text, position):
    return one_line(text[text.rfind('\n', 0, position) + 1:(text + '\n').find('\n', position)])


def first_saying(text, *patterns):
    plain = folded(text)
    spans = list(sentences(text))
    for pattern in patterns:
        for start, end in spans:
            if end - start > 25 and pattern.search(plain[start:end]):
                return one_line(text[start:end])[:QUOTE]
    return ''


def amounts_in(text):
    plain, found = folded(text), {}
    for match in re.finditer(rf'(?<![\d.,/-]){SUM}|{SIGN_SUM}', plain, re.I):
        amount = amount_in(match[1] or match[2])
        if amount:
            found.setdefault(str(amount), line_at(text, match.start()))
    return found


def ruled_fields(text, language):
    plain, found = folded(text), {name: {} for name in FIELDS}
    _family, place = family_of(text)
    if place:
        line = line_at(text, place[0])
        found['sender'][line[:SHORT]] = line
    for match in [*FILE_RE.finditer(plain), *CASE_RE.finditer(plain)]:
        value = text[match.start(1):match.end(1)].split('\n')[0]
        value = one_line(re.split(r'\s+(?:z\s+dnia|z|dnia|dotyczy|data|dat[ey]d?|vom|from|de\s+fecha)\b', value, flags=re.I)[0]).rstrip('.,;:')
        if re.search(r'\d', value) and not any(value in known or known in value for known in found['case']):
            found['case'][value] = line_at(text, match.start(1))
    top = next((start for start, _end, day in dates_in(text[:TOP], language)), None)
    for start, _end, day in dates_in(text[:TOP], language):
        lead = plain[plain.rfind('\n', 0, start) + 1:start]
        if start == top and re.fullmatch(r'[^\d]{0,40}(?:,|\bdnia|\bdn\.|\bdata(?:\s+(?:pisma|wystawienia))?:?|\bdate:?|\bdatum:?|\bfecha:?|\bden|\bam|\ba|\bthe)?\s*', lead, re.I) and not re.search(r'\b(?:do|by|until|bis|hasta|termin)\b', lead, re.I):
            found['written'][day.isoformat()] = line_at(text, start)
    for match in TOTAL_RE.finditer(plain):
        amount = amount_in(match[1] or match[2])
        if amount:
            found['amount'].setdefault(str(amount), one_line(text[match.start():match.end()]))
    if not found['amount']:
        found['amount'] = amounts_in(text)
    for number, quote in numbers_of('iban', text).items():
        found['account'].setdefault(full_iban(number), quote)
    for name, patterns in (('demand', (STRONG_RE, DEMAND_RE)), ('warning', (WARNING_RE,)), ('answer', (ANSWER_RE,))):
        said = first_saying(text, *patterns)
        if said:
            found[name][said] = said
    return found


def ask_model(source, reader):
    keys = list(ASKED)
    try:
        rows = reader.rows_of(source, [ASKED[key] for key in keys], False)['rows']
    except CodedError as error:
        if error.code not in PART_ERRORS:
            raise
        return None
    return dict(zip(keys, rows[0], strict=True)) if rows else {}


def whole_saying(quote, text):
    wanted = spaced(quote)
    if len(wanted) < 8:
        return ''
    spans = list(sentences(text))
    for size in (1, 2, 3):
        for first in range(len(spans) - size + 1):
            piece = one_line(text[spans[first][0]:spans[first + size - 1][1]])
            if wanted in piece.casefold():
                return piece[:QUOTE]
    return ''


def told(name, cell, text):
    value, quote = one_line(cell['value'] or ''), one_line(cell['quote'] or '')
    if name in SAYINGS:
        said = whole_saying(quote, text) or whole_saying(value, text)
        return said, said
    if not value or not quote or spaced(quote) not in spaced(text):
        return '', ''
    if name == 'amount':
        value = canonical('total', value)
        return (value, quote) if value in amounts_in(text) and proven('total', value, quote) else ('', '')
    if name == 'written':
        day = date_in(value)
        return (day.isoformat(), quote) if day and proven('issued', day.isoformat(), quote) else ('', '')
    if spaced(value) in spaced(quote):
        return value[:SHORT], quote
    forms = WrittenForms(text).of(value) if name == 'sender' else []
    return (value[:SHORT], quote) if forms and any(spaced(form) in spaced(quote) for form in forms) else ('', '')


def merged(name, options, value, quote):
    if not value:
        return dict(options)
    if name in SAYINGS or name == 'sender':
        return {value: quote}
    if name == 'case' and any(value in known or known in value for known in options):
        return {value: quote}
    if name == 'amount' and value in options:
        return {value: quote}
    return {value: quote, **options}


def field_of(name, cell, options, text, family, scanned):
    value, quote = told(name, cell, text) if cell else ('', '')
    options = merged(name, options, value, quote)
    if len(options) != 1:
        return {'value': '', 'quote': '', 'unsure': bool(options), 'choices': [choice(*option) for option in options.items()][:6]}
    (only, said), = options.items()
    unsure = scanned and name in ('case', 'written', 'amount', 'account') or name == 'sender' and (not value or bool(family) and family_of(value)[0] != family)
    return {'value': only, 'quote': one_line(said)[:QUOTE], 'unsure': unsure, 'choices': []}


def page_of(source, pages, quote):
    wanted = spaced(quote)
    place = next((segment['page'] for segment in source['segments'] if wanted and wanted in spaced(segment['text'])), None)
    return pages[place - 1] if place else None


def understand(source, pages, reader=None):
    source, commands = cleaned(source)
    text = '\n\n'.join(segment['text'] for segment in source['segments'])
    language = spoken(text)
    family, _place = family_of(text)
    ruled, cells = ruled_fields(text, language), ask_model(source, reader) if reader else None
    fields = {name: field_of(name, (cells or {}).get(name), ruled[name], text, family, source['scanned']) for name in FIELDS}
    if not fields['account']['value'] and not fields['account']['choices']:
        fields['account']['wrong'] = wrong_account(text)
    kind = kind_of(text, language, family)
    terms = terms_in(text, language)
    said = told('deadline', cells['deadline'], text)[0] if cells else ''
    known = any(spaced(term['quote'])[:120] in spaced(said) or spaced(said)[:120] in spaced(term['quote']) for term in terms)
    fields['amount']['currency'] = currency_of(fields['amount']['quote'])
    if not said or known or not TIME_RE.search(said):
        said = next((one_line(text[start:end])[:QUOTE] for start, end in sentences(text) if HOURS_RE.search(folded(text[start:end]))), '')
    for item in [*fields.values(), *terms]:
        item['place'] = page_of(source, pages, item['quote'])
    return Letter(
        text, language, family, kind, pages, source['scanned'], fields, terms, commands, source['hidden'], cells is not None,
        said, remark_of(kind, text))


def correct_field(letter, name, value):
    if name not in FIELDS or not isinstance(value, str):
        raise CodedError('err_letter_field', 'This field cannot be changed')
    value = one_line(value)
    if name == 'amount':
        value = canonical(AMOUNTS[0], value)
    elif name == 'written':
        day = date_in(value)
        value = day.isoformat() if day else ''
    elif name == 'account':
        value = full_iban(value) if is_iban(value) else ''
    if not value:
        raise CodedError('err_letter_value', 'This value is not right', field=name)
    chosen = next((item for item in letter.fields[name]['choices'] if item['value'] == value), {'quote': '', 'currency': letter.fields[name].get('currency') or next((item['currency'] for item in letter.fields[name]['choices']), '')})
    letter.fields[name] = {'value': value[:QUOTE], 'quote': chosen['quote'], 'currency': chosen['currency'], 'unsure': False, 'choices': [], 'place': None, 'own': True}


def read_letter(files, context, reader=None):
    sources = []
    for number, file in enumerate(files):
        context.check()
        with context.part(number / len(files) * 0.7, 0.7 / len(files)):
            sources.append(read_source(file, context))
    source, pages = joined(sources)
    context.report(0.75)
    return understand(source, pages, reader), sources
