import re

WORDS = {
    'pl': {'i', 'w', 'z', 'na', 'się', 'nie', 'jest', 'do', 'że', 'to', 'oraz', 'są', 'dla', 'przez', 'jak', 'od', 'po', 'lub', 'który', 'która'},
    'en': {'the', 'and', 'of', 'to', 'in', 'is', 'that', 'for', 'with', 'as', 'are', 'this', 'by', 'from', 'or', 'which', 'be', 'it', 'on', 'was'},
    'de': {'der', 'die', 'und', 'das', 'ist', 'nicht', 'mit', 'den', 'ein', 'eine', 'von', 'für', 'auf', 'zu', 'im', 'sich', 'dem', 'des', 'werden', 'oder'},
    'es': {'el', 'los', 'las', 'y', 'es', 'del', 'por', 'más', 'pero', 'también', 'muy', 'su', 'sus', 'según', 'está', 'hay', 'fue', 'cuando', 'desde', 'entre'},
}
SAMPLE = 20000


def guess_language(text, default='und'):
    words = re.findall(r'[^\W\d_]+', text[:SAMPLE].lower())
    counts = {language: sum(word in common for word in words) for language, common in WORDS.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= max(2, len(words) * 0.05) else default
