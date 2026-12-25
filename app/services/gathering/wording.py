import re

from ..doc_search import stem
from ..finder import index_words
from ..library_search import COMMON
from ..quote_facts import NEGATIONS, plain_word

TOKEN_RE = re.compile(r'\d+(?:[.,]\d+)*|[^\W\d_]+')
NUMBER_RE = re.compile(r'\d+(?:[.,]\d+)*')
LIMITS = frozenset(
    'tylko wylacznie jesli jezeli gdy oprocz poza chyba ponad powyzej ponizej okolo najwyzej najmniej minimum maksimum prawie zwykle czasem rzadko czesto '
    'only if unless except over above below about most least almost usually sometimes rarely often when nur wenn ausser uber unter etwa hochstens mindestens fast meist manchmal selten '
    'solo si salvo excepto sobre bajo casi siempre veces cuando'.split())


def tokens(text):
    return [found[0] if found[0][0].isdigit() else plain_word(found[0]) for found in TOKEN_RE.finditer(text)]


def same_word(first, second):
    if first == second:
        return True
    if first[0].isdigit() or second[0].isdigit() or min(len(first), len(second)) < 5:
        return False
    return stem(first) == stem(second)


def left_out_only(short, text):
    wanted, given, place, skipped = tokens(short), tokens(text), 0, []
    for word in wanted:
        found = next((number for number in range(place, len(given)) if same_word(word, given[number])), None)
        if found is None:
            return None
        skipped += given[place:found]
        place = found + 1
    return skipped + given[place:]


def shortened(short, text, term=''):
    short = ' '.join(short.split())
    if not short or len(short) >= len(text):
        return None
    skipped = left_out_only(short, text)
    if skipped is None or any(word[0].isdigit() or word in NEGATIONS or word in LIMITS for word in skipped):
        return None
    if term and left_out_only(term, short) is None:
        return None
    return short


def content_stems(text):
    return {stem(word) for word in index_words(text) if word not in COMMON and len(word) > 2 and not any(char.isdigit() for char in word)}


def number_set(text):
    return set(NUMBER_RE.findall(text))


def negations(text):
    return sum(word in NEGATIONS for word in tokens(text))
