import re
from difflib import SequenceMatcher

WORDS = {
    'pl': {'i', 'w', 'z', 'na', 'się', 'nie', 'jest', 'do', 'że', 'to', 'oraz', 'są', 'dla', 'przez', 'jak', 'od', 'po', 'lub', 'który', 'która'},
    'en': {'the', 'and', 'of', 'to', 'in', 'is', 'that', 'for', 'with', 'as', 'are', 'this', 'by', 'from', 'or', 'which', 'be', 'it', 'on', 'was'},
    'de': {'der', 'die', 'und', 'das', 'ist', 'nicht', 'mit', 'den', 'ein', 'eine', 'von', 'für', 'auf', 'zu', 'im', 'sich', 'dem', 'des', 'werden', 'oder'},
    'es': {'el', 'los', 'las', 'y', 'es', 'del', 'por', 'más', 'pero', 'también', 'muy', 'su', 'sus', 'según', 'está', 'hay', 'fue', 'cuando', 'desde', 'entre'},
}
SAMPLE = 20000
SPOKEN = re.compile(r'[^\W\d_]{2,}|(?<!\S)[^\W\d_](?=\s+[\w„“”"«(])')


def spoken_words(text):
    return [word.lower() for word in SPOKEN.findall(text[:SAMPLE]) if len(word) > 1 or word.islower()]


def guess_language(text, default='und'):
    words = spoken_words(text)
    counts = {language: sum(word in common for word in words) for language, common in WORDS.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= max(2, len(words) * 0.05) else default


def digits(text):
    return ''.join(char for char in text if char.isdigit())


def trusted_term(source, term, target):
    source, own = source.casefold(), re.findall(r'\w{3,}', term.casefold())
    mixed = term.casefold() == target.casefold() and term.casefold() not in source and len(own) > 1 and all(word in source for word in own)
    if mixed or digits(term) != digits(target):
        return False
    starts = '|'.join(re.escape(word[:5]) for word in own)
    near = ' '.join(part for part in re.split(r'[.!?\n]', source) if starts and re.search(rf'\b(?:{starts})', part))
    for word in re.findall(r'\w{3,}', target):
        small = word.casefold()
        alike = small in term.casefold() or word.islower() and any(SequenceMatcher(None, small, mine).ratio() >= 0.75 for mine in own)
        if not alike and re.search(rf'\b{re.escape(small)}', near if word.islower() else source):
            return False
    return True
