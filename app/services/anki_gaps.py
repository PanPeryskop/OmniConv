import re
from difflib import SequenceMatcher

MIN_OVERLAP = 12
MIN_SENTENCE = 15
MIN_MATCH = 0.6
SENTENCE_END = re.compile(r'(?<=[.!?…])["”’)]?\s+(?=[^\W\d_a-zà-öø-ÿąćęłńóśźż]|\d|[„“"(])|\n\s*\n|(?<=[.!?:…])\n')
DEFINITION = re.compile(
    r'\b(?:to|jest|są|nazywa\w*|oznacza\w*|polega\w*|stanowi\w*|określa\w*|definiuj\w*'
    r'|is|are|was|were|means|called|known as|defined|refers to|consists? of'
    r'|ist|sind|heißt|heißen|bezeichnet\w*|bedeutet|besteht|genannt|nennt)\b',
    re.I,
)
NUMBER = re.compile(r'\d')
FORMULA = re.compile(r'[=≈≤≥∝→⇒]|\\\(')
LISTING = re.compile(r'(?:^|\n)\s*(?:[-•*–]|\d{1,2}[.)])\s+\S|:\s')
PROPER_NAME = re.compile(r'(?<=[^.!?\n]\s)[A-ZĄĆĘŁŃÓŚŹŻÄÖÜ][\w-]{2,}')


def squeeze(text):
    return ''.join(char for char in text.casefold() if char.isalnum())


def sentences(text):
    parts, start = [], 0
    for match in SENTENCE_END.finditer(text):
        parts.append(text[start:match.start()])
        start = match.end()
    parts.append(text[start:])
    return [part.strip() for part in parts if len(squeeze(part)) >= MIN_SENTENCE]


def carries_fact(sentence):
    return any(pattern.search(sentence) for pattern in (NUMBER, FORMULA, LISTING, DEFINITION, PROPER_NAME))


def quote_span(quote, text):
    if not quote:
        return None
    at = text.find(quote)
    if at >= 0:
        return at, at + len(quote)
    match = SequenceMatcher(None, quote, text, autojunk=False).find_longest_match()
    return (match.b, match.b + match.size) if match.size >= len(quote) * MIN_MATCH else None


def passage_gaps(passage, quotes):
    text = squeeze(passage['text'])
    spans = [span for span in (quote_span(squeeze(quote), text) for quote in quotes) if span]
    total, missing, position, place = 0, [], 0, 0
    for sentence in sentences(passage['text']):
        body = squeeze(sentence)
        start = max(0, text.find(body, position))
        position = end = start + len(body)
        low = max(0, passage['text'].find(sentence, place))
        place = low + len(sentence)
        if not carries_fact(sentence) and not any(first < place and last > low for first, last in passage.get('bold', ())):
            continue
        total += 1
        if not any(min(end, high) - max(start, low) >= min(MIN_OVERLAP, high - low) for low, high in spans):
            missing.append(sentence)
    return total, missing


def find_gaps(chunks, cards):
    quotes = {}
    for card in cards:
        source = card.get('source') or {}
        quotes.setdefault((source.get('file'), source.get('unit')), []).append(card.get('quote') or '')
    groups = {}
    for passages in chunks:
        for passage in passages:
            total, missing = passage_gaps(passage, quotes.get((passage['file'], passage['unit']), []))
            group = groups.setdefault((passage['file'], passage['chapter']), {
                'file': passage['file'], 'chapter': passage['chapter'], 'total': 0, 'covered': 0, 'gaps': []})
            group['total'] += total
            group['covered'] += total - len(missing)
            group['gaps'] += [{'page': passage['page'], 'unit': passage['unit'], 'file_id': passage['file_id'], 'text': text, **({} if passage.get('time') is None else {'time': passage['time']})} for text in missing]
    return [group for group in groups.values() if group['total']]
