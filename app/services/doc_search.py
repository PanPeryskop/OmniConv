import math
import re
import unicodedata
from collections import Counter, defaultdict

from .anki_source import letters
from .anki_text import TAG_RE, chapter_at, split_text

PASSAGE_CHARS = 1200
SEARCH_CHARS = 1000
OVERLAP_CHARS = 150
NEIGHBOURS_OF = 3
K1 = 1.2
B = 0.6
WORD_RE = re.compile(r'\w+')
SENTENCE_END_RE = re.compile(r'(?<=[.!?…;:])["”»)\]]*\s+|\n+')


def words(text):
    plain = unicodedata.normalize('NFKD', text.casefold().replace('ł', 'l'))
    return WORD_RE.findall(''.join(char for char in plain if not unicodedata.combining(char)))


def stem(word):
    if len(word) < 5 or any(char.isdigit() for char in word):
        return word
    return word[:min(7, max(4, len(word) - 2))]


def build_passages(sources, limit=PASSAGE_CHARS):
    passages = []
    for source in sources:
        for segment in source['segments']:
            chapter = chapter_at(source, segment['unit'])
            for text in split_text(TAG_RE.sub('', segment['text']), limit):
                passages.append({
                    'file': source['name'], 'file_id': source.get('id'), 'page': segment['page'], 'unit': segment['unit'],
                    'chapter': chapter['title'] if chapter else '', 'text': text, 'time': segment.get('time'),
                })
    return passages


def sentences(text, limit):
    ends = [match.end() for match in SENTENCE_END_RE.finditer(text)] + [len(text)]
    start = 0
    for end in ends:
        while end - start > limit:
            space = text.rfind(' ', start + limit // 2, start + limit)
            cut = space + 1 if space > 0 else start + limit
            yield text[start:cut]
            start = cut
        if end > start:
            yield text[start:end]
            start = end


def tail_of(pieces):
    kept, size = [], 0
    for place, text in reversed(pieces):
        room = OVERLAP_CHARS - size
        if len(text) > room:
            start = text.find(' ', len(text) - room) + 1
            return kept if kept or not start else [(place, text[start:])]
        kept.insert(0, (place, text))
        size += len(text)
    return kept


def joined(pieces):
    parts = []
    for place, text in pieces:
        if parts and parts[-1]['unit'] == place['unit']:
            parts[-1]['text'] += text
        else:
            parts.append({**place, 'text': text})
    return {**parts[0], 'text': '\n'.join(part['text'].strip() for part in parts), 'parts': parts}


def search_passages(sources):
    passages = []
    for source in sources:
        pieces, size, fresh, chapter = [], 0, False, None
        for segment in source['segments']:
            here = chapter_at(source, segment['unit'])
            place = {
                'file': source['name'], 'file_id': source.get('id'), 'page': segment['page'], 'unit': segment['unit'],
                'chapter': here['title'] if here else '', 'time': segment.get('time'),
            }
            if here != chapter:
                if fresh:
                    passages.append(joined(pieces))
                pieces, size, fresh, chapter = [], 0, False, here
            for text in sentences(TAG_RE.sub('', segment['text']), SEARCH_CHARS):
                if fresh and size + len(text) > SEARCH_CHARS:
                    passages.append(joined(pieces))
                    pieces = tail_of(pieces)
                    size = sum(len(piece) for _place, piece in pieces)
                pieces.append((place, text))
                size += len(text)
                fresh = True
        if fresh:
            passages.append(joined(pieces))
    return [passage for passage in passages if letters(passage['text'])]


class SearchIndex:
    def __init__(self, passages):
        self.passages = passages
        self.places = defaultdict(list)
        self.lengths = []
        for number, passage in enumerate(passages):
            counts = Counter(words(f'{passage["chapter"]} {passage["text"]}'))
            self.lengths.append(sum(counts.values()))
            for word, count in counts.items():
                self.places[word].append((number, count))
        self.average = sum(self.lengths) / max(1, len(self.lengths)) or 1

    def matches(self, wanted):
        found = Counter()
        exact = len(wanted) < 4 or any(char.isdigit() for char in wanted)
        for word in ([wanted] if exact else [word for word in self.places if word.startswith(wanted)]):
            for number, count in self.places.get(word, ()):
                found[number] += count
        return found

    def scores(self, terms):
        scores = Counter()
        for wanted in {stem(word) for term in terms for word in words(term)}:
            found = self.matches(wanted)
            rarity = math.log(1 + (len(self.passages) - len(found) + 0.5) / (len(found) + 0.5))
            for number, count in found.items():
                scores[number] += rarity * count * (K1 + 1) / (count + K1 * (1 - B + B * self.lengths[number] / self.average))
        return scores

    def rank(self, terms):
        return [number for number, _score in self.scores(terms).most_common()]

    def best(self, terms, room, skip=()):
        return within(self.passages, self.rank(terms), room, skip, NEIGHBOURS_OF)


def within(passages, ranked, room, skip=(), with_neighbours=0, best_first=False):
    ranked = [number for number in ranked if number not in skip]
    order = [near for number in ranked[:with_neighbours] for near in (number, number + 1, number - 1)] + (ranked or list(range(len(passages))))
    chosen = []
    for number in order:
        if number in chosen or number in skip or not 0 <= number < len(passages):
            continue
        room -= len(passages[number]['text'])
        if room < 0:
            break
        chosen.append(number)
    return chosen if best_first else sorted(chosen)
