import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

from ..quote_facts import month_of, plain_word
from ..translation.checks import detect, facts, money
from .finding import ENDS, MARKER, SECTION, squashed, text_of

IMPORTANT, MISREAD, WORDS, LAYOUT = 'important', 'misread', 'words', 'layout'
GROUPS = (IMPORTANT, MISREAD, WORDS, LAYOUT)
LAYOUT_KINDS = ('moved', 'numbering', 'spacing')
CLAUSE_WORDS = 8
SENTENCE_WORDS = 3
REWRITTEN = 12
LONGEST_LEAD = 40
LIKE_WORD = 0.79
CONDITIONS = {name: re.compile(rf'(?:{pattern})', re.I) for name, pattern in {
    'not': r'nie|ani|bez|żad\w+|not|no|nor|never|without|none|cannot|\w+n[\'’]t|nicht|kein\w*|ohne|nie(?:mals)?|weder|sin|ni|nunca|ning[uú]n\w*|tampoco',
    'only': r'wyłączn\w+|jedyn\w+|tylko|only|solely|exclusive\w*|nur|ausschließlich\w*|allein\w*|solo|sólo|solamente|exclusiv\w+|únicamente',
    'may': r'może|mogą|można|mógł\w*|may|might|can|could|kann|können|könnte\w*|darf|dürfen|puede|pueden|podrá\w*|podría\w*',
    'must': r'musi|muszą|należy|powinien|powinn[aoiy]\w*|must|shall|should|muss|müssen|soll|sollen|sollte\w*|debe|deben|deberá\w*',
    'duty': r'zobowiązan\w*|obowiązkow\w*|obowiązek|obowiązan\w*|obligat\w+|obliged|required|mandatory|verpflicht\w*|obligad\w*|obligaci\w*|obligatori\w*',
    'right': r'praw[oa]|uprawnion\w*|dobrowoln\w*|entitled|optional\w*|voluntar\w*|berechtigt\w*|freiwillig\w*|derecho|voluntari\w*',
    'or': r'lub|albo|bądź|or|oder|o|u', 'and': r'i|oraz|and|und|y|e',
    'soon': r'niezwłoczn\w*|natychmiast\w*|immediate\w*|promptly|unverzüglich\w*|sofort\w*|umgehend\w*|inmediat\w*',
    'except': r'oprócz|poza|chyba|wyjątk\w+|except|unless|außer|sofern|salvo|excepto',
    'limit': r'najwyżej|maksymaln\w*|maksimum|minimaln\w*|minimum|najmniej|najpóźniej|maximum|maximal|maximale[nrs]?|mindestens|höchstens|spätestens|least|most|máxim\w+|mínim\w+|nieograniczon\w*|unlimited|unbegrenzt\w*|ilimitad\w*',
    'before': r'przed|before|vor|antes', 'after': r'po|after|nach|después|tras',
    'net': r'nett?o|net|netos?|netas?', 'gross': r'brutt?o|gross|brut[oa]s?',
    'working': r'robocz\w+|working|business|werktag\w*|arbeitstag\w*|hábil\w*|laborables?', 'calendar': r'kalendarzow\w+|calendar|kalendertag\w*|natural(?:es)?',
    'every': r'każd\w+|every|each|jede[nmrs]?|cada',
}.items()}
WEAK_CONDITIONS = ('and', 'every', 'after', 'before')
TERMS = {name: re.compile(rf'(?:{pattern})', re.I) for name, pattern in {
    'hour': r'godzin\w*|hours?|stunden?|horas?', 'day': r'dni\w*|dzień|dnia|dniach|days?|tage?n?|d[ií]as?', 'week': r'tydzień|tygod\w+|weeks?|wochen?|semanas?', 'month': r'miesi[ąa]c\w*|miesięcy|months?|monate?n?s?|mes|meses',
    'quarter': r'kwarta\w+|quarters?|quartale?n?s?|trimestres?', 'year': r'rok\w*|lat|lata\w*|years?|jahre?n?s?|años?',
}.items()}
COUNTED = re.compile(
    r'(?:dwa|dwie|dwó?ch|dwoma|trzy|trzech|trzema|cztery|czterech|pię[ćc]\w*|sześ[ćc]\w*|siedem\w*|siedmiu\w*|osiem\w*|ośmiu\w*|dziewię[ćc]\w*|dziesię[ćc]\w*|jedenaś\w+|dwanaś\w+|dwunast\w+|trzynaś\w+|czternaś\w+|piętnaś\w+'
    r'|dwadzie\w+|dwudziest\w+|trzydzie\w+|trzydziest\w+|czterdzie\w+|sto|stu|dwieście|trzysta|czterysta|tysi[ąa]c\w*|milion\w*|połow\w+|podwójn\w+|potrójn\w+'
    r'|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|ninety|hundred|thousand|million|half|double|triple|twice'
    r'|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|\w+zehn|\w+zig|dreißig|hundert|tausend|million\w*|halb\w*|hälfte|doppelt\w*'
    r'|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|quince|veinte|treinta|cuarenta|cincuenta|sesenta|noventa|cien|ciento|mil|mill[oó]n\w*|mitad|doble|triple)', re.I)
CURRENCIES = ('PLN', 'EUR', 'USD', 'GBP', 'CHF', 'CZK')
BIGGER = {'sixty', 'seventy', 'eighty', 'ninety'}
ROMAN = re.compile(r'(?=[IVXLC])(?:X{0,3}(?:IX|IV|V?I{0,3})|[LC]X{0,3}(?:IX|IV|V?I{0,3}))')
SIDES = re.compile(
    r'(?:zamawiając|wykonawc|zleceniodawc|zleceniobiorc|kupując|sprzedając|sprzedawc|nabywc|zbywc|najemc|wynajmując|dzierżawc|wydzierżawiając|pracodawc|pracownik|pożyczkodawc|pożyczkobiorc|usługodawc|usługobiorc|dostawc|odbiorc|licencjodawc|licencjobiorc|inwestor|klient'
    r'|customer|client|contractor|supplier|seller|buyer|purchaser|vendor|landlord|tenant|lessor|lessee|employer|employee|lender|borrower|licensor|licensee|provider'
    r'|auftraggeber|auftragnehmer|käufer|verkäufer|vermieter|mieter|verpächter|pächter|arbeitgeber|arbeitnehmer|lieferant|kunde|darlehensgeber|darlehensnehmer|lizenzgeber|lizenznehmer'
    r'|contratista|comprador|vendedor|arrendador|arrendatari|cliente|proveedor|prestador|empleador|trabajador|prestamista|prestatari|licenciante|licenciatari)', re.I)
CALLED = re.compile(r'(?:zwan\w+\s+(?:dalej|w dalszej części(?: umowy)?)|hereinafter(?: referred to as| called)?|nachfolgend|im folgenden|en adelante|denominad\w+)\W+(?:the\s+|der\s+|die\s+|el\s+|la\s+)?([^\W\d_]{3,})', re.I)
TITLED = re.compile(r'(?:Herr\w*|Frau|Firma|Dr\.?|Pan\w*|Pani\w*|Mr\.?|Mrs\.?|Ms\.?|Sr\.?|Sra\.?|Don|Doña)')
COMPANY = re.compile(r'(?:sp\.|z|o\.o\.|S\.?A\.?|S\.?C\.?|S\.?K\.?A?\.?|GmbH|AG|KG|OHG|UG|e\.K\.|Ltd\.?|LLC|Inc\.?|plc|S\.?L\.?U?\.?)[,;.]*', re.I)
ADDRESS = re.compile(r'\S+@\S+|https?://\S+|www\.\S+', re.I)
NEGATED = ('nie', 'un', 'in', 'im', 'ir', 'il', 'non', 'dis', 'des')
LOOKS = str.maketrans({'0': 'o', 'Q': 'o', '1': 'l', '|': 'l', '!': 'l', 'I': 'l', '5': 's', '$': 's', '§': 's', '8': 'b', '6': 'b', '2': 'z', 'ł': 'l', 'Ł': 'l', 'ß': 'b', 'ı': 'l'})
BLURRED = str.maketrans({'t': 'l', 'f': 'l', 'i': 'l', 'j': 'l', '/': 'l'})
TRIMMED = '.,;:'
PAIRS = (('rn', 'm'), ('vv', 'w'), ('cl', 'd'))


def bare(word):
    return word.key.strip('.,;:!?()[]"\'„”»«').casefold()


def looks(text):
    text = ''.join(sign for sign in unicodedata.normalize('NFKD', text.translate(LOOKS)) if not unicodedata.combining(sign)).translate(LOOKS).casefold()
    for pair, one in PAIRS:
        text = text.replace(pair, one)
    return re.sub(r'[\W_]+', '', text)


def blurred(text):
    return looks(text.replace('/', 'l')).translate(BLURRED)


def only_marks_lost(one, two):
    first, second = re.sub(r'\D', '', one), re.sub(r'\D', '', two)
    letters = [re.sub(r'[\W\d_]+', '', text) for text in (one, two)]
    if not first or first != second or max(map(len, letters)) > 3 or ('%' in one) != ('%' in two) and any(letters):
        return False
    return max(map(len, letters)) <= 2 if not all(letters) else SequenceMatcher(None, *map(blurred, letters), autojunk=False).ratio() >= 0.5


def alike(one, two):
    first, second = re.sub(r'\D', '', one), re.sub(r'\D', '', two)
    return looks(one) == looks(two) and (first == second or len(first) != len(second))


def counted(words, patterns):
    found = Counter()
    for word in words:
        found.update(name for name, pattern in patterns.items() if pattern.fullmatch(bare(word)))
    return found


def same_counts(before, after):
    first, second = (sorted(plain_word(bare(word)) for word in words if COUNTED.fullmatch(bare(word))) for words in (before, after))
    return len(first) == len(second) and all(one == two or abs(len(one) - len(two)) < 3 and (one.startswith(two) or two.startswith(one)) and not {one, two} & BIGGER for one, two in zip(first, second))


def named_sides(words):
    text = ' '.join(word.key for word in words)
    return {found[1].casefold()[:6] for found in CALLED.finditer(text)}


class Judge:
    def __init__(self, left, right):
        self.left, self.right = left, right
        self.language = detect(' '.join(word.key for word in [*left.words, *right.words]))
        self.sides = named_sides(left.words) | named_sides(right.words)
        self.known = {'left': {bare(word) for word in left.words}, 'right': {bare(word) for word in right.words}}

    def judge(self, item):
        if item['kind'].startswith('picture_'):
            return {**item, 'group': WORDS, 'reasons': []}
        words = item.pop('words', None) or self.words_of(item['span'])
        around = self.around(item)
        item = {key: value for key, value in item.items() if key != 'span'}
        scan = any(word.scan for side in (self.left, self.right) for word in side.words[:1] + side.words[-1:]) or any(word.scan for side in words for word in side)
        reasons = [] if item['kind'] in LAYOUT_KINDS else self.reasons(*words, item)
        if item['kind'] in LAYOUT_KINDS or item.get('lone') and not reasons:
            return {**item, 'group': LAYOUT, 'reasons': []}
        doubt = self.misread(*words) if scan else ''
        if doubt:
            return {**item, 'group': MISREAD, 'reasons': reasons, 'doubt': doubt}
        if reasons:
            return {**item, 'group': IMPORTANT, 'reasons': reasons, **around}
        if item['kind'] == 'changed' and self.only_capitals(*words):
            return {**item, 'group': LAYOUT, 'reasons': []}
        return {**item, 'group': WORDS, 'reasons': []}

    def around(self, item):
        if item['cell'] or not item['span']:
            return {}
        (i, a, j, b), left, right = item['span'], self.left.words, self.right.words
        lead, rest = (left[max(0, i - LONGEST_LEAD):i], left[a:a + LONGEST_LEAD]) if i else (right[max(0, j - LONGEST_LEAD):j], right[b:b + LONGEST_LEAD])
        changed = left[i:a] or right[j:b]
        whole = ends_sentence(changed[-1].key) if changed else False
        return {'lead': own_sentence(text_of(lead)), 'rest': '' if whole else first_sentence(text_of(rest))}

    def words_of(self, span):
        i, a, j, b = span
        return self.left.words[i:a], self.right.words[j:b]

    @staticmethod
    def only_capitals(before, after):
        one, two = squashed(before), squashed(after)
        return one.casefold() == two.casefold() and (one.isupper() or two.isupper()) and len(one) > 1

    def reasons(self, before, after, item):
        found = []
        one, two = text_of(before), text_of(after)
        first, second = facts(one, self.language), facts(two, self.language)
        if first != second:
            found.append(self.kind_of_number(item, one, two, first, second))
        if money(one, False) != money(two, False) and 'amount' not in found:
            found.append('amount')
        if counted(before, TERMS) != counted(after, TERMS) or not same_counts(before, after):
            found.append('term')
        if not (first[0] and first[0] == second[0]) and self.months(before, item) != self.months(after, item):
            found.append('date')
        if self.conditions(before, after):
            found.append('condition')
        if self.names(before, after, item):
            found.append('name')
        if Counter(self.romans(before)) != Counter(self.romans(after)):
            found.append('number')
        if Counter(ADDRESS.findall(one)) != Counter(ADDRESS.findall(two)):
            found.append('contact')
        if self.whole_clause(before, after, item):
            found.append('clause')
        return list(dict.fromkeys(found))

    @staticmethod
    def months(words, item):
        near = [*item['context'].split()[-1:], *(word.key for word in words), *item['following'].split()[:1]]
        dated = any(sign.isdigit() for text in near for sign in text)
        named = [(bare(word), month_of(bare(word))) for word in words]
        return Counter(month for text, month in named if month and (dated or len(text) > 4))

    @staticmethod
    def kind_of_number(item, one, two, first, second):
        around = f'{one} {two}'
        if first[0] != second[0] or first[1] != second[1]:
            return 'date'
        if '%' in around or re.match(r'\s*%', item['following']) or re.search(r'procent|percent|prozent|por ciento', f'{around} {item["following"]}', re.I):
            return 'percent'
        if money(around, False) or re.search(r'\d[.,]\d\d(?!\d)', around):
            return 'amount'
        if any(pattern.search(around) for pattern in (TERMS['day'], TERMS['month'], TERMS['week'], TERMS['year'], TERMS['hour'])):
            return 'term'
        return 'number'

    @staticmethod
    def conditions(before, after):
        one, two = counted(before, CONDITIONS), counted(after, CONDITIONS)
        if one != two:
            different = (one - two) + (two - one)
            replaced = bool(before) and bool(after)
            return any(name not in WEAK_CONDITIONS for name in different) or replaced and len(before) + len(after) <= 4 or len(different) > 1 and replaced
        pairs = list(zip(map(bare, before), map(bare, after))) if len(before) == len(after) else []
        return any(one != two and (two.removeprefix(prefix).lstrip('-') == one or one.removeprefix(prefix).lstrip('-') == two) for one, two in pairs for prefix in NEGATED if min(len(one), len(two)) > 2)

    def is_side(self, word):
        text = bare(word)
        return bool(SIDES.match(text)) or text[:6] in self.sides

    @staticmethod
    def side_of(text):
        found = SIDES.match(text)
        return found[0] if found else text[:6]

    def names(self, before, after, item):
        sides = [Counter(self.side_of(bare(word)) for word in words if self.is_side(word)) for words in (before, after)]
        if sides[0] != sides[1]:
            return True
        return self.proper(before, item, after) != self.proper(after, item, before)

    def proper(self, words, item, others):
        found = []
        for number, word in enumerate(words):
            text = word.key.strip('.,;:!?()[]"\'„”»«')
            if not (len(text) > 1 and text[0].isupper()) or MARKER.fullmatch(word.key) or text in CURRENCIES:
                continue
            previous = words[number - 1].key if number else (item['context'].split() or ['.'])[-1]
            if COMPANY.fullmatch(text) and text not in ('Z', 'z') and len(text) > 1:
                found.append(text.casefold())
            elif self.language == 'de' and not TITLED.fullmatch(previous) and text.casefold() not in self.sides:
                continue
            elif text.isupper() and len(text) > 4 and any(bare(other) == text.casefold() for other in others):
                continue
            elif not previous.endswith(ENDS) and not MARKER.fullmatch(previous) and previous != SECTION:
                found.append(text.casefold())
            elif number + 1 < len(words) and words[number + 1].key[:1].isupper() and self.language != 'de':
                found.append(text.casefold())
        return Counter(found)

    @staticmethod
    def romans(words):
        return [word.key.strip('.,;:()') for word in words if ROMAN.fullmatch(word.key.strip('.,;:()')) and word.key.strip('.,;:()') not in ('', 'I', 'C', 'L')]

    def whole_clause(self, before, after, item):
        real = [[word for word in words if any(sign.isalpha() for sign in word.key)] for words in (before, after)]
        if before and after:
            alike = SequenceMatcher(None, [word.key for word in before], [word.key for word in after], autojunk=False).ratio()
            return min(map(len, real)) + abs(len(real[0]) - len(real[1])) >= REWRITTEN and alike < 0.5 or abs(len(real[0]) - len(real[1])) >= CLAUSE_WORDS
        words, chosen = (real[0], before) if before else (real[1], after)
        if len(words) >= CLAUSE_WORDS:
            return True
        begins = not item['context'] or item['context'].endswith(ENDS) or bool(MARKER.fullmatch(chosen[0].key))
        return len(words) >= SENTENCE_WORDS and begins and chosen[-1].key.endswith(ENDS)

    def misread(self, before, after):
        if before and after and alike(text_of(before), text_of(after)):
            return 'alike'
        if before and after and only_marks_lost(text_of(before), text_of(after)):
            return 'alike'
        for words, others, name, whole in ((after, before, 'left', self.right), (before, after, 'right', self.left)):
            scanned = [word for word in words if word.scan]
            if not words and whole.words and whole.words[0].scan and len(text_of(others).strip('.,;:()')) <= 2:
                return 'unsure'
            if any(word.unsure for word in scanned):
                return 'unsure'
            if scanned and others and len(words) == len(others) and all(self.strange(one, two, name) for one, two in zip(words, others) if bare(one) != bare(two)):
                return 'alike'
        return ''

    def strange(self, word, other, side):
        one, two = bare(word), bare(other)
        first, second = blurred(one or word.key), blurred(two)
        if one in self.known[side] or any(sign.isdigit() for sign in one + two):
            return False
        return (first == second or min(len(one), len(two)) >= 5 and SequenceMatcher(None, first, second, autojunk=False).ratio() >= LIKE_WORD) and not any(two == f'{prefix}{one}' or one == f'{prefix}{two}' for prefix in NEGATED)


def ends_sentence(word):
    return word.endswith(ENDS) and len(word) > 2 and not MARKER.fullmatch(word)


def first_sentence(text):
    words = text.split()
    stop = next((number + 1 for number, word in enumerate(words) if ends_sentence(word)), len(words))
    return ' '.join(words[:stop])


def own_sentence(context):
    words = context.split()
    start = next((number for number in range(len(words), 0, -1) if words[number - 1].endswith(ENDS) and len(words[number - 1]) > 2 or MARKER.fullmatch(words[number - 1])), 0)
    return ' '.join(words[start:])


def repeated(items):
    known, kept = {}, []
    for item in items:
        name = (item['before'].strip(TRIMMED), item['after'].strip(TRIMMED)) if item.get('doubt') == 'alike' and not item['reasons'] else None
        if name in known:
            first = known[name]
            first.update(times=first.get('times', 1) + 1, left=[*first['left'], *item['left']], right=[*first['right'], *item['right']])
            continue
        kept.append(item)
        if name:
            known[name] = item
    return kept


def judged(items, left, right):
    judge = Judge(left, right)
    return repeated([{**item, 'context': own_sentence(item['context'])} for item in map(judge.judge, items)])



MIRROR = {'added': 'removed', 'removed': 'added', 'picture_added': 'picture_removed', 'picture_removed': 'picture_added'}


def mirrored(result):
    changes = []
    for item in result['changes']:
        turned = {**item, 'kind': MIRROR.get(item['kind'], item['kind']), 'before': item['after'], 'after': item['before']}
        for name in ('', '_at', '_crop'):
            turned[f'left{name}'], turned[f'right{name}'] = item[f'right{name}'], item[f'left{name}']
        turned.pop('about', None)
        changes.append(turned)
    changes.sort(key=lambda item: (item['right_at']['page'], item['right_at']['y']))
    return {
        **result, 'changes': changes, 'described': False, 'swaps': result.get('swaps', 0) + 1, 'left': result['right'], 'right': result['left'], 'counts': {MIRROR.get(kind, kind): count for kind, count in result['counts'].items()},
        'anchors': sorted(({'left': item['right'], 'right': item['left']} for item in result['anchors']), key=lambda item: (item['right']['page'], item['right']['y'])),
    }
