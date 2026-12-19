import math
import re
import unicodedata
from collections import Counter, defaultdict

from .anki_cards import TAG_RE, chapter_at, split_text

PASSAGE_CHARS = 1200
NEIGHBOURS_OF = 3
K1 = 1.2
B = 0.6
WORD_RE = re.compile(r'\w+')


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

    def rank(self, terms):
        scores = Counter()
        for wanted in {stem(word) for term in terms for word in words(term)}:
            found = self.matches(wanted)
            rarity = math.log(1 + (len(self.passages) - len(found) + 0.5) / (len(found) + 0.5))
            for number, count in found.items():
                scores[number] += rarity * count * (K1 + 1) / (count + K1 * (1 - B + B * self.lengths[number] / self.average))
        return [number for number, _score in scores.most_common()]

    def best(self, terms, room, skip=()):
        ranked = [number for number in self.rank(terms) if number not in skip]
        order = [near for number in ranked[:NEIGHBOURS_OF] for near in (number, number + 1, number - 1)] + (ranked or list(range(len(self.passages))))
        chosen = set()
        for number in order:
            if number in chosen or number in skip or not 0 <= number < len(self.passages):
                continue
            room -= len(self.passages[number]['text'])
            if room < 0:
                break
            chosen.add(number)
        return sorted(chosen)
