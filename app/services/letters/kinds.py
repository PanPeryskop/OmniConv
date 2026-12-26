import re

from ...utils.language import guess_language
from ..invoices.reading import folded
from .phrases import sentences

HEAD, FOOT = 1300, 700
PUBLIC = ('court', 'zus', 'tax', 'office', 'police')
FAMILIES = {name: re.compile(pattern, re.I) for name, pattern in {
    'other_court': r'\b(?:wojewodzk\w+|naczeln\w+)\s+sad\w*\s+administracyjn\w+|\bsad\w*\s+(?:najwyzsz|polubown|arbitraz)\w+',
    'court': r'\bsad(?:u|em|zie)?\s+(?:rejonow|okregow|apelacyjn)\w+',
    'zus': r'\bzaklad\w*\s+ubezpieczen\s+spolecznych|\bzus\b|\bkas[ay]\s+rolniczego\s+ubezpieczenia|\bkrus\b',
    'tax': r'\burz[ea]d\w*\s+skarbow\w+|\bizb\w+\s+administracji\s+skarbowej|\burz[ea]d\w*\s+celno',
    'police': r'\bkomend\w+\s+(?:\w+\s+){0,2}policji|\bkomisariat\w*|\bstraz\w*\s+(?:miejsk|gminn)\w+|\binspekt?\w+\s+transportu\s+drogowego',
    'bailiff': r'\bkomornik\w*\s+sadow\w+',
    'office': r'\b(?:wojt|burmistrz|prezydent\s+(?:miasta|m\.)|starosta|starostwo|wojewoda|marszalek\s+wojewodztwa|samorzadowe\s+kolegium|kuratorium|minister\w*|(?:miejski|gminny|powiatowy)\s+(?:osrodek|urzad|inspektor\w*|zarzad)|(?:wojewodzki|glowny|panstwowy)\s+inspektor\w*'
              r'|osrodek\s+pomocy|centrum\s+(?:pomocy|uslug\s+spolecznych)|urzad\s+(?:miast|gmin|miejsk|dzielnic|wojewodzk|marszalkowsk|statystyczn|prac|stanu)\w*)\b',
    'company': r'\bsp(?:\.|olka)\s*z\s*(?:o\.\s*o|ograniczona)|\bs\.\s?a\.|\bspolka\b|\bbank\b|\bsp\.\s*[kj]\b|\bgmbh\b|\bltd\b|\bs\.\s?l\.|\bfundusz\w*\s+inwestycyjn|\bkancelari\w+|\bwindykac\w+|\bubezpieczyciel\w*|\btowarzystwo\s+ubezpieczen',
}.items()}
NOT_AUTHOR_RE = re.compile(r'\b(?:do|przez|przed|w|ze|z|od|dla|pozew|skarg\w*|wniosek|odpis\w*)\s+$', re.I)
REGISTER_RE = re.compile(r'^.{0,160}?\b(?:krs|rejestr\w*)\b', re.I | re.S)
SPREAD_RE = re.compile(r'\b(?:[A-Z] ){3,}[A-Z]\b')
TITLES = {name: re.compile(pattern, re.I) for name, pattern in {
    'order': r'(?:odpis\s+)?nakaz\s+zaplaty\b',
    'demand': r'(?:(?:ostateczne|przedsadowe|ponowne|pierwsze|drugie|ostatnie|przedprocesowe|dobrowolne|i{1,3})[\s,.-]+(?:i\s+)?)*wezwanie\s+do\s+(?:dobrowolnej\s+)?zaplaty|upomnienie\b|monit\b|przypomnienie\s+o\s+(?:zaplacie|platnosci)',
    'missing': r'(?:wezwanie|zobowiazanie|zawiadomienie)\b(?!\s+do\s+zaplaty)[^\n]*',
    'fine': r'(?:odcinek\s+\w+\s+)?mandat\w*\s+karn\w+',
    'decision': r'decyzja(?=\s*(?:$|\n|[^\w\s])|\s+(?:nr|znak|z\s+dnia|o|w\s+sprawie|podatkow\w+|ustalajac\w+|wymiarow\w+|administracyjn\w+|ostateczn\w+|odmown\w+|\w*\d)\b)',
    'ruling': r'postanowienie(?=\s*(?:$|\n|[^\w\s])|\s+(?:nr|znak|z\s+dnia|o|w\s+sprawie|\w*\d)\b)',
    'termination': r'(?:oswiadczenie\s+(?:pracodawcy\s+)?o\s+)?(?:wypowiedzeni|rozwiazani)\w*(?:\s+\w+){0,3}?\s+umow\w+|wypowiedzenie\b',
    'complaint': r'(?:(?:dotyczy|dot\.|sprawa|temat|re)\s*:?\s*)?(?:odpowiedz\w*\s+na\s+|rozpatrzeni\w+\s+|decyzj\w+\s+w\s+sprawie\s+)?(?:(?:panstwa|pana|pani|zgloszon\w+)\s+){0,2}reklamacj\w+',
    'notice': r'(?:zawiadomieni|informacj|pouczeni)\w*',
}.items()}
AUTHORS = {'order': ('court',), 'decision': ('zus', 'tax', 'office', 'police'), 'ruling': ('zus', 'tax', 'office', 'police'), 'missing': ('court', 'zus', 'tax', 'office'), 'notice': ('zus', 'tax', 'office')}
GAPS_RE = re.compile(r'\bbrak\w*\s+formaln|\b(?:uzupelni|usuni|usun)\w*\s+(?:\w+\s+){0,3}?brak|\bbrak\w*\s+(?:podania|wniosku|pozwu|pisma)', re.I)
WORK_RE = re.compile(r'\bumow\w+\s+o\s+prace\b', re.I)
AGREED_RE = re.compile(r'\bporozumieni\w+\s+stron\b', re.I)
AGAIN_RE = re.compile(r'\bponowne\w*\s+rozpatrzeni\w+\s+sprawy', re.I)
ADMIN_COURT_RE = re.compile(r'\bskarg\w*\b.{0,120}\bsad\w*\s+administracyjn', re.I | re.S)
APPEAL_RE = re.compile(r'\b(?:sluzy|przysluguje|mozna\s+wniesc|wniesc|wnosi\s+sie)\b.{0,60}\bodwolani|\bodwolani\w*\b.{0,80}\b(?:sluzy|przysluguje|wnosi\s+sie|mozna\s+wniesc)', re.I | re.S)
NO_APPEAL_RE = re.compile(r'\bnie\s+(?:przysluguj\w+|sluzy|podlega)\b[^.]{0,80}\b(?:odwolan|zazalen|srod|zaskarz)|\bniezaskarzaln|\b(?:odwolani|zazaleni)\w+\s+nie\s+(?:przysluguje|sluzy)', re.I)
RULING_RE = re.compile(r'\bzazaleni', re.I)


def spoken(text):
    language = guess_language(text)
    return 'pl' if language == 'und' and family_of(text)[0] in (*PUBLIC, 'other_court', 'bailiff') else language


def family_of(text):
    plain = folded(text)
    found = []
    for begin, part in ((0, plain[:HEAD]), (max(HEAD, len(plain) - FOOT), plain[max(HEAD, len(plain) - FOOT):])):
        for name, pattern in FAMILIES.items():
            for match in pattern.finditer(part):
                if NOT_AUTHOR_RE.search(part[max(0, match.start() - 20):match.start()]) or name == 'court' and REGISTER_RE.match(part[match.end():]):
                    continue
                found.append((begin + match.start(), name, begin + match.end()))
                break
        if found:
            break
    if not found:
        return '', None
    place, name, end = min(found)
    return name, (place, end)


def title_of(text, family):
    plain = folded(text)
    starts = [start for start, _end in sentences(text)]
    best = None
    for start in starts:
        if start > HEAD * 2:
            break
        line = SPREAD_RE.sub(lambda match: match[0].replace(' ', ''), plain[start:start + 200].lstrip('"\'„ \t'))
        for name, pattern in TITLES.items():
            if not pattern.match(line) or name in AUTHORS and family not in AUTHORS[name] or name == 'missing' and not GAPS_RE.search(plain):
                continue
            if name == 'complaint' and family in PUBLIC:
                continue
            best = name
            break
        if best:
            break
    return best or ''


def kind_of(text, language, family):
    if language != 'pl':
        return 'other'
    plain, title = folded(text), title_of(text, family)
    if title == 'order' and re.search(r'europejski\w*\s+nakaz', plain, re.I):
        return 'other'
    if title == 'termination':
        return 'dismissal' if WORK_RE.search(plain) else 'termination'
    return title or 'other'


def rule_of(text, kind, family, place='pl'):
    plain = folded(text)
    tax = family == 'tax'
    if kind == 'order':
        if place in ('eu', 'far'):
            return f'order_{place}'
        return 'order_nakazowe' if re.search(r'postepowani\w+\s+nakazow', plain, re.I) and not re.search(r'upominawcz', plain, re.I) else 'order_home'
    if kind == 'decision':
        if AGAIN_RE.search(plain):
            return 'decision_again'
        if ADMIN_COURT_RE.search(plain) and not APPEAL_RE.search(plain):
            return 'decision_final'
        return None if NO_APPEAL_RE.search(plain) else 'decision_zus' if family == 'zus' else 'decision_tax' if tax else 'decision'
    if kind == 'ruling':
        return None if NO_APPEAL_RE.search(plain) or not RULING_RE.search(plain) else 'ruling_tax' if tax else 'ruling'
    if kind == 'missing':
        return 'missing_court' if family == 'court' else 'missing_tax' if tax else 'missing_office'
    if kind == 'fine':
        return 'fine_absent' if re.search(r'\bzaoczn', plain, re.I) else 'fine' if re.search(r'\bkredytowan', plain, re.I) else None
    if kind == 'dismissal':
        return None if AGREED_RE.search(plain) else 'dismissal'
    return None


def remark_of(kind, text):
    if kind == 'complaint':
        return 'complaint'
    return 'no_appeal' if kind in ('decision', 'ruling') and NO_APPEAL_RE.search(folded(text)) else ''
