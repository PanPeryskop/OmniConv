import re
from datetime import timedelta

from ..forms.checks import day_of
from ..invoices.reading import folded, goes_on
from ..quote_facts import month_of

QUOTE = 600
NUMBERS = {word: number for number, words in {
    1: 'jeden jednego jednym one einem einer eines un una', 2: 'dwa dwoch dwu dwie two zwei dos', 3: 'trzy trzech three drei tres', 4: 'cztery czterech four vier cuatro', 5: 'piec pieciu five funf cinco',
    6: 'szesc szesciu six sechs seis', 7: 'siedem siedmiu seven sieben siete', 8: 'osiem osmiu eight acht ocho', 10: 'dziesiec dziesieciu ten zehn diez', 14: 'czternascie czternastu fourteen vierzehn catorce',
    15: 'pietnascie pietnastu fifteen quince', 20: 'dwadziescia dwudziestu twenty zwanzig veinte', 21: 'dwudziestu-jeden dwudziestu-jednego twenty-one einundzwanzig', 28: 'twenty-eight', 30: 'trzydziesci trzydziestu thirty dreiszig dreissig treinta',
    60: 'szescdziesiat szescdziesieciu sixty sechzig sesenta', 90: 'dziewiecdziesiat dziewiecdziesieciu ninety neunzig noventa',
}.items() for word in words.split()}
STEMS = {'jedno': 1, 'dwu': 2, 'trzy': 3, 'cztero': 4, 'piecio': 5, 'szescio': 6, 'siedmio': 7, 'dziesiecio': 10, 'czternasto': 14, 'pietnasto': 15, 'dwudziestojedno': 21, 'trzydziesto': 30, 'szescdziesiecio': 60}
UNITS = {
    'working_days': r'dni\s+robocz\w+|(?:working|business)\s+days?|(?:werk|arbeits)tag\w*|dias\s+habiles', 'days': r'dni(?:a)?|calendar\s+days?|days?|tag(?:e|en|es)?|kalendertag\w*|dias?(?:\s+naturales)?',
    'weeks': r'tygodni(?:a|e|u)?|weeks?|wochen?|semanas?', 'months': r'miesiac\w*|miesiec\w*|months?|monat(?:e|en|s)?|mes(?:es)?', 'years': r'lat|roku|years?|jahr(?:e|en|es)?|anos?',
}
UNIT = '|'.join(f'(?P<{name}>{pattern})' for name, pattern in UNITS.items())
WORDS = '|'.join(sorted((word.replace('-', r'[\s-]') for word in NUMBERS), key=len, reverse=True))
DURATION_RE = re.compile(rf'(?<![\w.,/§-])(?:(?P<digits>\d{{1,4}})(?:\s*\([^)\d]{{2,40}}\))?|(?P<word>{WORDS})(?:\s*\(\d{{1,3}}\))?)[\s-]*(?:{UNIT})(?!\w)', re.I)
SHAPED_RE = re.compile(r'(?<![\w.,/])(?:(?P<digits>\d{1,3})\s?-?\s?|(?P<stem>' + '|'.join(STEMS) + r'))?(?:(?P<days>dniow)|(?P<weeks>tygodniow)|(?P<months>miesieczn))(?:y|ym|ego|emu)(?!\w)', re.I)
SINGLE_RE = re.compile(r'(?:w\s+terminie|w\s+ciagu|within\s+(?:a|the)|binnen|innerhalb|en\s+el\s+plazo\s+de)\s+(?:(?P<weeks>tygodnia|week|woche)|(?P<months>miesiaca|month|monats))(?!\w)', re.I)
LEAD_RE = re.compile(r'\b(?:termin\w*|ciagu|uplywem|najpozniej|within|no\s+later\s+than|deadline|innerhalb|binnen|frist|plazo|dentro\s+de|max(?:imo)?)\b[^.;]{0,45}$', re.I)
AFTER_RE = re.compile(r'^[\s,]*(?:(?:licz\w+\s+)?od\b|from\b|of\b|after\b|nach\b|ab\b|desde\b|a\s+partir\b|a\s+contar\b|tras\b)', re.I)
FROM = r'\b(?:od|from|of|after|upon|following|nach|ab|seit|desde|partir|contar|tras)\b[^.;,]{0,40}?'
ROOM_RE = re.compile(r'^\s+na\s+(?:odpowied|zaplat|wniesien|zlozeni|uzupelni|odwolani|sprzeciw|wplat)|^\s+to\s+(?:pay|reply|respond|appeal|object)\b|^\s+(?:zeit|para\s+(?:pagar|responder|recurrir))\b', re.I)
RECEIPT_RE = re.compile(rf'{FROM}\b(?:otrzymani\w*|doreczeni\w*|odbioru|odebrani\w*|przyjeci\w+(?=\s+mandatu)|receipt|receiving|delivery|service|served|you\s+receive|zugang\w*|erhalt\w*|zustellung|bekanntgabe|empfang\w*|recepcion|notificacion|recibo|recibir)', re.I)
WRITTEN_RE = re.compile(
    r'\bod\s+(?:dnia\s+|daty\s+)?(?:jego\s+|jej\s+)?(?:wystawieni\w+|sporzadzeni\w+)|\bod\s+daty\s+(?:niniejsz\w+\s+|tego\s+|tej\s+)?(?:pisma|wezwania|listu|decyzji|zawiadomienia|mandatu)'
    r'|\b(?:from|of|after)\s+the\s+date\s+(?:of|on)\s+(?:this|the)\s+(?:letter|notice|demand|reminder)|\b(?:ab|nach)\s+(?:dem\s+)?datum\s+(?:dieses|des)\s+(?:schreibens|briefes)'
    r'|\b(?:desde|de)\s+la\s+fecha\s+de\s+(?:esta|la\s+presente|este)', re.I)
SINCE_RE = re.compile(r'\b(?:od|from|of|after|nach|ab|desde|partir|contar|tras)\b[^.;,]{0,60}', re.I)
MONTH_DAY = r'(?:styczni|lut|marc|kwietn|kwieci|maj|czerw|lip|sierp|wrzes|pazdz|listop|grud|jan|feb|mar|apr|may|mai|jun|jul|aug|sep|oct|okt|nov|dec|dez|ene|abr|ago|dic)[^\W\d_]*'
DATE_RE = re.compile(
    rf'(?<![\d.,/-])(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}\s?[./-]\s?\d{{1,2}}\s?[./-]\s?\d{{4}}|\d{{1,2}}(?:st|nd|rd|th|\.)?\s+(?:de\s+)?{MONTH_DAY}\.?,?\s+(?:de\s+|del\s+)?\d{{4}}|{MONTH_DAY}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}})(?![\d-]|[.,/]\d)', re.I)
UNTIL_RE = re.compile(
    r'(?:\bdo(?:\s+(?:dnia|dn\.|konca\s+dnia))?|\b(?:uplywa|mija)(?:\s+(?:w\s+|z\s+)?(?:dniu|dniem|dnia))?|\btermin(?:ie)?(?:\s+(?:platnosci|zaplaty|splaty|odpowiedzi|na\s+odpowiedz|wykonania|wplaty))?\s*:?(?:\s+to)?'
    r'|\bby|\buntil|\bno\s+later\s+than|\bon\s+or\s+before|\bdue(?:\s+(?:date|on|by))?\s*:?|\bdeadline\s*:?|\bbis(?:\s+(?:spatestens|zum|am))*|\bspatestens(?:\s+(?:am|bis|zum))*|\bhasta(?:\s+el)?|\ba\s+mas\s+tardar\s+el|\bvencimiento\s*:?)\s*$', re.I)
BEFORE_RE = re.compile(r'(?:\bprzed(?:\s+dniem)?|\bbefore|\bvor\s+dem|\bantes\s+del?)\s*$', re.I)
COME_RE = re.compile(r'\bstawi(?:c|enn|eni)|\b(?:rozprawa|posiedzenie|wizyta|przesluchanie)\b.{0,40}\b(?:odbedzie|wyznacz)|\bwyznacz\w+\b.{0,60}\b(?:rozpraw|posiedzeni|przesluchani)|\bwzywa\w*\b.{0,60}\b(?:rozpraw|przesluchani)', re.I)
ON_RE = re.compile(r'(?:\b(?:w\s+)?dni[ua]|\bna\s+dzien)\s*$', re.I)
SPAN_RE = re.compile(rf'(?:\bod|\bfrom|\bvom|\bdel?)\s+(?:dnia\s+)?(?:{DATE_RE.pattern}|\d{{1,2}}[.\s]\S{{0,12}})\s*(?:r\.|roku)?\s*$', re.I)
PURPOSES = {
    'appeal': r'odwolan|odwolac|sprzeciw|zazalen|zaskarz|zarzut[yo]w?\b|\bskarg[aeiy]\b|ponowne\w*\s+rozpatrz|\bappeal|objection|widerspruch|einspruch|\bklage\b|\brecurso|alegacion',
    'pay': r'zaplac|(?<!nad)zaplat|uisc|uiszcz|wplac|wplat|uregulowa|\bsplac|\bsplat|platnosc|platn[aey]\b|\bpay\b|payment|\bpaid|zahl(?:en|ung|bar)|uberweis|begleich|\bpagar|\bpago|\bpague|\babon(?:ar|e)',
    'supply': r'uzupeln|usuni\w+\s+brak|brak\w*\s+formaln|przedloz|przedstawieni|dostarcz|nadesl|przesl(?:ac|ani)|zlozy[ct]|zlozeni|\bprovide|\bsubmit|\bsend\b|nachreich|einreich|vorleg|\baport|\bpresent(?:ar|e)|subsan',
    'reply': r'odpowied|odpowiedz|ustosunk|wyjasnie|\bstawi(?:c|enn|eni)|zglosi[ct]|stanowisk|skontakt|\breply|\brespond|\bresponse|\bcontact|antwort|\bmelden|stellungnahme|\bresponder|\bcontestar|\brespuesta',
}
PURPOSES = {name: re.compile(pattern, re.I) for name, pattern in PURPOSES.items()}
THEIRS_RE = re.compile(
    r'\bodpowiemy\b|\brozpatrzymy\b|\budzielimy\b|\bzwrocimy\b|\bzrealizujemy\b|zostanie\s+(?:rozpatrzon|zwrocon|rozpoznan|zalatwion)|\b(?:organ|sad|bank|urzad|zaklad|sprzedawca|sprzedajacy|przedsiebiorca|ubezpieczyciel|firma)\b[^.;]{0,30}\b(?:rozpatrz|rozpozna|przekaz|zwroci|odpowie|udzieli|zalatwi)'
    r'|\bwe\s+(?:will|shall)\s+(?:reply|respond|refund|answer|decide|get\s+back)|\bwir\s+(?:werden|antworten)\b|\b(?:responderemos|le\s+contestaremos|devolveremos)\b', re.I)
IF_NOT_RE = re.compile(r'\b(?:jesli|jezeli|w\s+razie|w\s+przypadku|w\s+wypadku|brak\w*|if|unless|falls|wenn|si\s+no)\b', re.I)
OVER_RE = re.compile(r'\buplynal\b|\bminal\b|\bbezskuteczn\w+\s+uplyw|\bw\s+ustawowym\s+terminie\s+nie\b|\bhas\s+(?:passed|expired)\b|\bist\s+abgelaufen\b|\bha\s+vencido\b', re.I)
OWN_RE = re.compile(
    r'^\s*(?:(?:mu|ci|jej|jego|go|ich|stronie|panu|pani|panstwu|pozwanemu|adresatowi|ubezpieczonemu|pracownikowi|niniejsz\w+|tego|tej|przedmiotow\w+|powyzsz\w+|odpisu|zaskarzon\w+|of|this|the|dieses|dieser|des|der|de|la|el|esta|este|presente|present)\s+)*'
    r'(?:pism|wezwani|decyzj|postanowieni|nakaz|zawiadomieni|list(?:u|ow)?\b|upomnieni|orzeczeni|mandat|wypowiedzeni|informacj|korespondencj|przesylk|pozwu|zarzadzeni|zobowiazani|monit'
    r'|letter|notice|decision|demand|reminder|order|schreiben|brief|bescheid|mahnung|carta|resolucion|escrito|requerimiento|comunicacion)', re.I)
ENDS_RE = re.compile(r'^\s*(?:$|[.,;:()\n-]|(?:mu|ci|jej|jego|go|ich|panstwu|stronie|panu|pani)\s*(?:$|[.,;:()-])|(?:(?:mu|ci|jej|jego|stronie|panstwu)\s+)?(?:i|oraz|lub|albo|pod|na|do|w|wraz|z|or|and|by|to|you|und|oder|bei|y|o|para|przyslug\w+|mozna|sluzy|[^\W\d_]+c)\b)', re.I)
SHORT_WORDS = r'art|ust|pkt|nr|ul|al|pl|lit|tj|np|por|poz|dz|sygn|tel|sw|im|os|prof|dr|mgr|inz|sp|ww|ok|godz|dn|no|abs|str|num|mr|mrs|hr|sra?'
ABBREVIATED_RE = re.compile(rf'(?<![^\W_])(?:{SHORT_WORDS}|[^\W\d_])\.$', re.I)
ORDINAL_RE = re.compile(r'(?<![\d.])\d{1,2}\.$')
NAMED_RE = re.compile(rf'\s*{MONTH_DAY}\b', re.I)
YEAR_RE = re.compile(r'\d{4}\s*r\.$', re.I)
BREAK_RE = re.compile(r'\n[ \t]*\n\s*|(?<=[.!?;])[ \t]*\n?[ \t]*(?=[^\sa-z.,;)])|\n')


def sentences(text):
    plain, start = folded(text), 0
    for found in BREAK_RE.finditer(plain):
        if found.start() < start or not found[0]:
            continue
        before = plain[start:found.start()]
        ended = before[-1:] in ('.', '!', '?', ';')
        if found[0].count('\n') < 2:
            if ended and ABBREVIATED_RE.search(before[-8:]) and not YEAR_RE.search(before[-8:]):
                continue
            if ORDINAL_RE.search(before[-4:]) and (len(before.strip()) < 4 or NAMED_RE.match(plain, found.end())):
                continue
            if not ended and goes_on(plain, start, found.start()):
                continue
        if before.strip():
            yield start, found.start()
        start = found.end()
    if plain[start:].strip():
        yield start, len(plain)


def one_line(text):
    return ' '.join(text.split())


def written_day(text):
    text = one_line(folded(text))
    plain = day_of(re.sub(r'\s?([./-])\s?', r'\1', text))
    if plain:
        return plain
    parts = re.findall(r'\d+|[^\W\d_]+', re.sub(r'(?<=\d)(?:st|nd|rd|th)\b', '', text))
    months = [month_of(word) for word in parts if not word.isdigit() and word.lower() not in ('de', 'del')]
    numbers = [int(word) for word in parts if word.isdigit()]
    return day_of(f'{numbers[1]}-{months[0]}-{numbers[0]}') if len(numbers) == 2 and len(months) == 1 and months[0] else None


def dates_in(text, language='pl'):
    for found in DATE_RE.finditer(folded(text)):
        numbers = [int(number) for number in re.findall(r'\d+', found[0])]
        unclear = language == 'en' and '/' in found[0] and max(numbers[:2]) <= 12 and numbers[0] != numbers[1]
        day = None if unclear else written_day(found[0])
        if day:
            yield found.start(), found.end(), day


def purposes_of(sentence, before=''):
    if THEIRS_RE.search(sentence) and not IF_NOT_RE.search(sentence):
        return ['theirs']
    return [name for name, pattern in PURPOSES.items() if pattern.search(sentence)] or [name for name, pattern in PURPOSES.items() if pattern.search(before)]


def event_in(text, language):
    if not SINCE_RE.search(text):
        return '', None
    written, receipt = WRITTEN_RE.search(text), RECEIPT_RE.search(text)
    if written and (not receipt or written.start() <= receipt.start()):
        return ('other' if re.match(r'\s*(?:faktur|rachunk|umow|not[ya])', text[written.end():], re.I) else 'letter'), None
    day = next(((start, value) for start, _end, value in dates_in(text, language) if re.search(r'\b(?:od|from|ab|vom|desde)(?:\s+dnia)?\s*$', text[:start], re.I)), None)
    if day and (not receipt or day[0] < receipt.start()):
        return 'day', day[1]
    if receipt:
        rest = text[receipt.end():]
        return ('receipt' if OWN_RE.match(rest) or ENDS_RE.match(rest) else 'other'), None
    return 'other', None


def durations(sentence):
    taken = []
    for pattern in (DURATION_RE, SHAPED_RE, SINGLE_RE):
        for found in pattern.finditer(sentence):
            before, after = sentence[:found.start()], sentence[found.end():]
            if any(found.start() < end and start < found.end() for start, end in taken):
                continue
            if pattern is SHAPED_RE and not re.search(r'\btermin', sentence[max(0, found.start() - 25):found.end() + 25], re.I):
                continue
            if pattern is DURATION_RE and not (LEAD_RE.search(before) or AFTER_RE.match(after) or ROOM_RE.match(after)):
                continue
            values = found.groupdict()
            word = one_line((values.get('word') or '').lower()).replace(' ', '-')
            amount = int(values['digits']) if values.get('digits') else NUMBERS.get(word) or STEMS.get((values.get('stem') or '').lower()) or 1
            taken.append(found.span())
            yield found.start(), found.end(), amount, next(name for name in UNITS if values.get(name))


def terms_in(text, language='pl'):
    plain, found, previous = folded(text), [], (0, 0)
    for start, end in sentences(text):
        sentence, before = plain[start:end], plain[previous[0]:previous[1]] if start - previous[1] < 3 else ''
        previous = start, end
        if OVER_RE.search(sentence):
            continue
        purposes, quote = purposes_of(sentence, before), one_line(text[start:end])[:QUOTE]
        spans = sorted(durations(sentence))
        for number, (first, last, amount, unit) in enumerate(spans):
            until = spans[number + 1][0] if number + 1 < len(spans) else len(sentence)
            event, day = event_in(sentence[last:until], language)
            if not event:
                event, day = event_in(sentence[spans[number - 1][1] if number else 0:first], language)
            found.append({'purposes': purposes, 'amount': amount, 'unit': unit, 'event': event, 'day': day, 'said': one_line(text[start + first:start + last]), 'quote': quote, 'at': start + first})
        for first, last, day in dates_in(text[start:end], language):
            lead = sentence[:first]
            until, sooner = UNTIL_RE.search(lead), BEFORE_RE.search(lead)
            meeting = COME_RE.search(sentence) and ON_RE.search(lead) and not until
            if meeting or sooner or until and not SPAN_RE.search(lead[:until.start()]):
                found.append({'purposes': ['come'] if meeting else purposes, 'amount': 0, 'unit': '', 'event': 'fixed', 'day': day - timedelta(1) if sooner else day, 'said': one_line(text[start + first:start + last]), 'quote': quote, 'at': start + first})
    return found
