import re
import statistics
from dataclasses import dataclass, field
from datetime import date

from ..forms.checks import is_nip, solid
from ..quote_facts import month_of, plain_word

TOP, BOTTOM = 0.115, 0.89
NUMBER_TOP, NUMBER_BOTTOM = 0.1, 0.84
TITLE_ZONE = 0.5
BIG = 1.3
MOST_TITLE = 90
EARLY = 6
FEWEST_IN_TITLE = 4
MOST_PAGES = 2000
OPENING_ZONE = 0.4

PAGE_WORD = r'(?:strona|stron[ay]?|str\.?|page|pag\.?|p\.|seite|s\.|blatt|página|pagina|pág\.?|hoja)'
OF_WORD = r'(?:z|ze|of|von|de|/|\|)'
COUNTED_RE = re.compile(rf'(?:\b{PAGE_WORD}\s*(\d{{1,4}})\s*{OF_WORD}\s*(\d{{1,4}}))(?!\d)|^\W*(\d{{1,4}})\s*(?:/|of|von|z|de)\s*(\d{{1,4}})\W*$', re.I)
PAGE_RE = re.compile(rf'(?:^|\s){PAGE_WORD}\s*(\d{{1,4}})\W*$|^[-–—\s]*(\d{{1,3}})[-–—\s]*$', re.I)
KINDS = (
    'faktura rachunek paragon umowa aneks porozumienie wezwanie decyzja postanowienie wyrok zaswiadczenie protokol regulamin wyciag oferta raport sprawozdanie pelnomocnictwo upowaznienie wniosek oswiadczenie '
    'zamowienie potwierdzenie polisa recepta skierowanie swiadectwo certyfikat wypowiedzenie zawiadomienie informacja instrukcja kosztorys nota deklaracja zyciorys gwarancja wynik '
    'invoice receipt contract agreement statement report certificate order quote quotation policy application notice letter reminder minutes warranty result '
    'rechnung vertrag kundigung bescheid mahnung angebot kontoauszug bescheinigung protokoll vollmacht quittung kassenbon antrag bericht lieferschein auftrag jahresabrechnung abrechnung mitteilung befund '
    'factura contrato recibo certificado informe presupuesto extracto solicitud acta ticket albaran poliza aviso declaracion resultado'
).split()
KIND_RE = re.compile(rf'(?:{"|".join(KINDS)})\w{{0,2}}\b')
SENDER_RE = re.compile(
    r'\b(?:sp\. ?z ?o\. ?o\.?|s\. ?a\.|s\. ?c\.|gmbh|ag|ltd\.?|llc|inc\.?|s\. ?l\.|urzad|sad|bank|fundacja|szkola|uniwersytet|przychodnia|ministerstwo|stadtwerke|finanzamt|ayuntamiento'
    r'|ul\.|al\.|nip|regon|tel\.?|e-?mail|www)(?!\w)|\w@\w|\b\d{2}-\d{3} \w', re.I)
OPENING_RE = re.compile(
    r'^(?:szanown\w+|kochan\w+|drog(?:i|a|ie)\b|dear\b|sehr geehrte\w*|liebe[r]?\b|estimad\w+|querid\w+|dzien dobry)|^(?:[a-z][\w-]+(?: [\w-]+)?), ?(?:dnia |den |a )?\d{1,2}[. ]|\b(?:data [a-z]+|date|datum|rechnungsdatum|fecha)\s*:', re.I)
CLOSING_RE = re.compile(
    r'^(?:z (?:powazaniem|wyrazami szacunku)|pozdrawiam|yours (?:sincerely|faithfully)|sincerely|best regards|kind regards|mit freundlichen gru|hochachtungsvoll|atentamente|un (?:cordial )?saludo)'
    r'|^\W*(?:podpisy?|signature|unterschrift|firma del?)\b|^(?:zamawiajacy|wynajmujacy|sprzedajacy|zleceniodawca|pracodawca)\b.{1,40}\b(?:wykonawca|najemca|kupujacy|zleceniobiorca|pracownik)\b', re.I)
SECTION_RE = re.compile(r'^(?:§\s*(\d{1,3})\b|(?:art\.?|artikel|article|artículo)\s*(\d{1,3})\b|(\d{1,2})\.\s?[^\W\d])', re.I)
FINISHED_RE = re.compile(r'[.!?:;)"”]\W*$')
NUMBER_RE = re.compile(r'(?:\bnr|\bno\.?|\bnumer|\bnumber|\bnummer|\bnum\.?|znak|ref\.?|sygn\.?|#)\s*:?\s*([A-Z0-9][\w./-]*\d[\w./-]*)|\b([A-Z]{1,5}[/-]\d[\w/-]*\d)\b', re.I)
IBAN_RE = re.compile(r'(?<!\w)(?:[A-Z]{2} ?)?\d{2}(?: ?\d{4}){6}(?!\d)')
NIP_RE = re.compile(r'(?<![\d-])\d{3}-?\d{3}-?\d{2}-?\d{2}(?![\d-])')
DAY_RE = re.compile(
    r'(?<!\d)(?:(?P<year>\d{4})[-./](?P<month>\d{1,2})[-./](?P<day>\d{1,2})|(?P<day2>\d{1,2})[-./](?P<month2>\d{1,2})[-./](?P<year2>\d{4})'
    r'|(?P<day3>\d{1,2})\.?(?: de)? (?P<word>[^\W\d_]{3,12})(?: de)? (?P<year3>\d{4})|(?P<word4>[^\W\d_]{3,12}) (?P<day4>\d{1,2}), (?P<year4>\d{4}))(?!\d)')
WORD_RE = re.compile(r'[^\W\d_]{3,}')


@dataclass
class Facts:
    number: int = 0
    total: int = 0
    header: set = field(default_factory=set)
    footer: set = field(default_factory=set)
    letterhead: bool = False
    title: str = ''
    kind: bool = False
    big: bool = False
    opening: bool = False
    closing: bool = False
    first: str = ''
    last: str = ''
    sections: list = field(default_factory=list)
    numbers: set = field(default_factory=set)
    taxpayers: list = field(default_factory=list)
    dates: list = field(default_factory=list)
    day: str = ''


def folded(text):
    return ' '.join(plain_word(word) for word in text.split())


def words_of(lines):
    return {folded(word) for line in lines for word in WORD_RE.findall(line.text)}


def page_number(lines):
    edges = [line for line in lines if line.box[3] <= NUMBER_TOP or line.box[1] >= NUMBER_BOTTOM]
    for line in reversed(edges):
        found = COUNTED_RE.search(line.text)
        if found:
            number, total = (int(value) for value in found.groups() if value)
            if 1 <= number <= total <= MOST_PAGES:
                return number, total, line
    for line in reversed(edges):
        found = PAGE_RE.search(line.text)
        if found and 0 < int(found[1] or found[2]) <= MOST_PAGES:
            return int(found[1] or found[2]), 0, line
    return 0, 0, None


def dates_in(text):
    for found in DAY_RE.finditer(text):
        part = found.groupdict()
        word = part['word'] or part['word4']
        year, day = part['year'] or part['year2'] or part['year3'] or part['year4'], part['day'] or part['day2'] or part['day3'] or part['day4']
        month = month_of(word) if word else part['month'] or part['month2']
        try:
            if month and 1900 <= int(year) <= 2100:
                yield date(int(year), int(month), int(day)).isoformat(), found[0]
        except ValueError:
            continue


def title_of(lines, usual, running):
    big = plain = None
    for number, line in enumerate(lines):
        text = ' '.join(line.text.split())
        if line.box[1] > TITLE_ZONE or sum(char.isalpha() for char in text) < FEWEST_IN_TITLE or len(text) > MOST_TITLE or SECTION_RE.match(text):
            continue
        tall, known = line.height >= usual * BIG, KIND_RE.match(folded(text))
        if line in running and not tall:
            continue
        if known and (tall or number < EARLY and not FINISHED_RE.search(text) and line.box[2] - line.box[0] < 0.6):
            return text, True, tall
        if tall and not big and not SENDER_RE.search(folded(text)):
            big = text
        if not plain and line not in running and not OPENING_RE.search(folded(text)):
            plain = text
    return big or plain or '', False, bool(big)


def facts_of(page):
    lines = page.lines
    if not lines:
        return Facts()
    number, total, counted = page_number(lines)
    rest = [line for line in lines if line is not counted]
    head = [line for line in rest if line.box[3] <= TOP]
    foot = [line for line in rest if line.box[1] >= BOTTOM]
    body = [line for line in rest if line not in head and line not in foot] or rest
    usual = statistics.median(line.height for line in lines)
    title, kind, big = title_of(rest, usual, head)
    text = page.text
    plain = [(line, folded(line.text)) for line in rest]
    dates = list(dates_in(text))
    opened = [day for line, words in plain if line.box[1] < OPENING_ZONE and OPENING_RE.search(words) for day, _ in dates_in(line.text)]
    return Facts(
        number, total, words_of(head), words_of(foot), any(SENDER_RE.search(folded(line.text)) for line in head), title, kind, big,
        any(OPENING_RE.search(words) for line, words in plain if line.box[1] < OPENING_ZONE), any(CLOSING_RE.search(words) for _, words in plain[len(plain) // 3:]),
        body[0].text if body else '', body[-1].text if body else '', [int(next(filter(None, found.groups()))) for line in body if (found := SECTION_RE.match(line.text))],
        {(found[1] or found[2]).casefold().rstrip('./-') for found in NUMBER_RE.finditer(text)} | {solid(found[0]) for found in IBAN_RE.finditer(text)},
        list(dict.fromkeys(solid(found[0]) for found in NIP_RE.finditer(text) if is_nip(solid(found[0])))), dates, (opened or [day for day, _ in dates] or [''])[0],
    )
