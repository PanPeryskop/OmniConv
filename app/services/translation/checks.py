import re
from collections import Counter

from ...utils.language import WORDS, spoken_words
from ..doc_search import stem, words
from .dates import take_dates, take_times
from .tagged import plain, problems

DECIMAL_COMMA = ('pl', 'de', 'es', 'fr', 'it', 'uk', 'cs', 'pt', 'ru')
DOT_GROUPS = ('de', 'es', 'it', 'pt')
RAISED = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉', '01234567890123456789')
RAISED_RUN = re.compile('[⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉]+')
NUMBER = re.compile(r"((?<![\w)\]])[-−–])?(\d{1,3}(?:[ \u00a0\u202f'’]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)*)")
GROUP_MARKS = re.compile(r"[ \u00a0\u202f'’]")
MONEY = {
    'PLN': (r'(?<!\w)zł(?!\w)|\bPLN\b', r'\bz[lł]ot|\bzł|злот'),
    'EUR': (r'€|\bEUR\b', r'\beuro|\bевро|\bєвро'),
    'USD': (r'\$|\bUSD\b', r'\bdol+ar|\bdólar|\bдолар|\bдоллар'),
    'GBP': (r'£|\bGBP\b', r'\bpound|\bfunt|\bpfund|\blibra|\bfunt|\bsterlin|\blivre|\bliber|фунт'),
    'CZK': (r'\bKč\b|\bCZK\b', r'\bkoron|\bcrown|\bkrone|\bcorona|\bcouronne|\bkorun|крон'),
    'UAH': (r'₴|\bUAH\b|\bгрн\b', r'\bhr[yi]vn|\bhrywn|гривн|гривень'),
    'CHF': (r'\bCHF\b', r'\bfran|\bfrank|франк'),
}
MONEY = {code: (re.compile(sure), re.compile(f'{sure}|{maybe}', re.I)) for code, (sure, maybe) in MONEY.items()}
COMMON = {
    **WORDS,
    'fr': {'le', 'les', 'et', 'est', 'dans', 'une', 'des', 'du', 'pour', 'qui', 'sur', 'pas', 'avec', 'par', 'sont', 'ce', 'cette', 'aux', 'ou', 'être'},
    'it': {'il', 'di', 'che', 'è', 'gli', 'della', 'per', 'una', 'sono', 'con', 'non', 'del', 'nel', 'alla', 'dei', 'più', 'anche', 'questo', 'essere', 'dal'},
    'uk': {'і', 'та', 'в', 'у', 'на', 'що', 'не', 'з', 'до', 'є', 'для', 'за', 'це', 'від', 'або', 'як', 'про', 'який', 'його', 'під'},
    'cs': {'a', 'je', 'se', 'na', 'že', 'v', 's', 'jsou', 'nebo', 'který', 'podle', 'pro', 'není', 'při', 'také', 'být', 'však', 'jako', 'ale', 've'},
}
OWN_LETTERS = {'pl': set('ąęłńśźż'), 'de': set('ßäöü'), 'es': set('ñ'), 'cs': set('ěřůťď'), 'uk': set('іїєґ')}
ROMAN = re.compile(r'(?<![\w.-])(?=[IVX]{2,}|[VX])(X{0,3}(?:IX|IV|V?I{0,3}))(?![\w-])')
ROMAN_VALUES = {'I': 1, 'V': 5, 'X': 10}
SHORTEST, LONGEST = 0.4, 2.5
FEW_LETTERS = 20
ROOM = 30
LANGUAGE_WORDS = 5
ACRONYM = 5
INNER_NAME = re.compile(r'(?<=[^\W\d_][ ,;(])[^\W\d_]{3,}|(?<=[^\W\d_], )[^\W\d_]{3,}')
REASONS = ('missing', 'number', 'date', 'currency', 'name', 'tag', 'style', 'term', 'length', 'language')


def detect(text, by_letters=True):
    found = spoken_words(text)
    own = OWN_LETTERS if by_letters else {}
    counts = {language: sum(word in common or bool(own.get(language, set()) & set(word)) for word in found) for language, common in COMMON.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= max(2, len(found) * 0.05) and list(counts.values()).count(counts[best]) == 1 else 'und'


def values(token, language):
    grouped, body = bool(GROUP_MARKS.search(token)), GROUP_MARKS.sub('', token)
    marks = re.findall('[.,]', body)
    if not marks:
        return {body}
    parts = re.split('[.,]', body)
    threes = 1 <= len(parts[0]) <= 3 and all(len(part) == 3 for part in parts[1:]) and not parts[0].startswith('0')
    whole, decimal = ''.join(parts), f'{"".join(parts[:-1])}.{parts[-1]}'
    if len(marks) > 1:
        if len(set(marks)) == 1:
            return {whole} if threes else {'.'.join(parts)}
        return {decimal} if len(set(marks[:-1])) == 1 and marks[-1] != marks[0] else {body}
    if grouped or not threes:
        return {decimal}
    if language == 'und':
        return {whole, decimal}
    if marks[0] == (',' if language in DECIMAL_COMMA else '.'):
        return {decimal}
    return {whole} if language == 'en' or language in DOT_GROUPS else {whole, decimal}


def facts(text, language):
    text = RAISED_RUN.sub(lambda found: f' {found[0].translate(RAISED)} ', text)
    text, dates = take_dates(text, language)
    text, times = take_times(text)
    numbers = [frozenset(f'-{value}' if sign else value for value in values(token, language)) for sign, token in NUMBER.findall(text)]
    return Counter(dates), Counter(times), Counter(numbers)


def alike(first, second, loose):
    left, right = first - second, second - first
    if not left and not right:
        return True
    if not loose or sum(left.values()) != sum(right.values()):
        return False
    waiting = list(right.elements())
    for value in sorted(left.elements(), key=len):
        partner = next((other for other in waiting if value & other), None)
        if partner is None:
            return False
        waiting.remove(partner)
    return True


def money(text, sure):
    return {code for code, patterns in MONEY.items() if patterns[0 if sure else 1].search(text)}


def mentions(term, text):
    wanted, given = words(term), words(text)

    def same(first, second):
        return second.startswith(first) and len(second) <= len(first) + 3 if len(first) < 5 else second.startswith(stem(first))
    return bool(wanted) and any(all(same(first, second) for first, second in zip(wanted, given[at:])) for at in range(len(given) - len(wanted) + 1))


def untouched(source, text):
    if source.casefold().split() != text.casefold().split():
        return False
    found = [word for word in re.findall(r'[^\W\d_]+(?![^\W\d_]|[(_])' if '=' in source else r'[^\W\d_]+', source) if len(word) > 2]
    names = [word for word in found if (word.isupper() and len(word) <= ACRONYM) or (word[0].isupper() and not word.isupper() and len(found) > 1)]
    return len(found) > len(names)


def names_of(texts):
    shown = [plain(text) for text in texts]
    small = {word for text in shown for word in re.findall(r'[^\W\d_]{3,}', text) if word[0].islower()}
    return {word.casefold() for text in shown for word in INNER_NAME.findall(text) if word[0].isupper() and word[1:].islower() and word.casefold() not in small}


def strange_names(source, text, names, terms=()):
    own = words(' '.join([source, *(wanted for _term, wanted, *_kept in terms)]))
    given = {word for word in re.findall(r'[^\W\d_]{3,}', text) if word[0].isupper() and word.casefold() in names}
    return {word for word in given if not any(mine.startswith(stem(first)) or first.startswith(stem(mine)) for first in words(word) for mine in own if len(mine) > 2)}


def term_reasons(source, text, terms):
    for term, wanted, kept in terms:
        if kept and term in source and term not in text:
            return True
        if not kept and mentions(term, source) and not mentions(wanted, text):
            return True
    return False


def roman(text):
    found = []
    for word in ROMAN.findall(text):
        values = [ROMAN_VALUES[letter] for letter in word]
        found.append(str(sum(-value if value < following else value for value, following in zip(values, [*values[1:], 0]))))
    return Counter(frozenset({value}) for value in found)


def number_reasons(source, text, languages, notation='target'):
    first, second = languages
    before, after = facts(source, first), facts(text, first if notation == 'source' else second)
    loose = 'und' in languages
    found = []
    numbers = before[2] + (roman(source) & (after[2] - before[2])), after[2] + (roman(text) & (before[2] - after[2]))
    if not alike(*numbers, loose):
        found.append('number')
    if not alike(before[0], after[0], loose) or before[1] != after[1]:
        found.append('date')
    if money(source, True) - money(text, False) or money(text, True) - money(source, False):
        found.append('currency')
    return found


def check(source, text, languages, terms=(), notation='target', limit=None, kept=()):
    if not text.strip():
        return ['missing']
    before, after = plain(source), plain(text)
    found = number_reasons(before, after, languages, notation)
    broken = problems(source, text)
    if broken:
        lost = {int(re.search(r'\d+', problem)[0]) for problem in broken}
        found.append('tag' if lost & set(kept) or any(problem.startswith(('extra', 'order')) for problem in broken) else 'style')
    if term_reasons(before, after, terms):
        found.append('term')
    if limit and len(after) > limit * 1.15:
        found.append('length')
    elif len(before) >= FEW_LETTERS and not SHORTEST <= len(after) / len(before) <= LONGEST or len(before) < FEW_LETTERS and len(after) > len(before) * LONGEST + ROOM:
        found.append('length')
    if untouched(before, after):
        found.append('language')
    elif len(words(after)) >= LANGUAGE_WORDS and languages[0] != 'und' and detect(after, by_letters=False) == languages[0] != languages[1]:
        found.append('language')
    return found


def loops(text):
    tail = text[-1200:]
    for size in range(1, 201):
        times = max(4, 60 // size + 1)
        if len(tail) >= size * times and tail.endswith(tail[-size:] * times) and tail[-size:].strip():
            return True
    return False
