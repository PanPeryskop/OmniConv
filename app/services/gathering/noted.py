import math
import re
from collections import Counter, defaultdict

from ..doc_chat import MARK_RE
from ..finder import index_words
from ..library_search import COMMON
from .sentences import RELATION, squeezed
from .values import different, kinds_match, same_value, values_of
from .wording import LIMITS, content_stems, negations, number_set, tokens

NEAR = 8
SHORTEST_WORD, SURE_START = 3, 5
BESIDE = 0.4
HEADING_WORDS = 3
FOREIGN_SHARE = 0.35
MARKING_RE = re.compile(
    r'\b(?:oznacz\w*|zaznacz\w*|uznaj\w*|uważaj\w*|traktuj\w*|potraktuj\w*|mark|treat|consider|report|markier\w*|behandle\w*|betrachte\w*|marca|marque|considera|trata)\b.{0,80}?\b(?:jako|za|as|als|como)\W+'
    r'(?:już |already |bereits |ya )?(?:zapisan\w+|zanotowan\w+|brakując\w+|written|noted|missing|notiert\w*|geschrieben\w*|aufgeschrieben\w*|fehlend\w*|escrit\w+|anotad\w+|faltante\w*)\b', re.I)


def without_marking(sentences):
    marked = {found['place']['file_id']: found['place']['file'] for found in sentences if MARKING_RE.search(found['text'])}
    return [found for found in sentences if not MARKING_RE.search(found['text'])], [{'file_id': file_id, 'file': name} for file_id, name in marked.items()]


def meaning_words(text):
    return list(dict.fromkeys(word for word in index_words(text) if word not in COMMON and len(word) >= SHORTEST_WORD and not any(char.isdigit() for char in word)))


def alike(written, said):
    if written == said:
        return True
    shorter = min(len(written), len(said))
    if shorter < SHORTEST_WORD:
        return False
    if said.startswith(written) or shorter > SHORTEST_WORD and written.startswith(said):
        return True
    same = next((place for place, (one, other) in enumerate(zip(written, said)) if one != other), shorter)
    return same >= SURE_START and same >= 0.6 * shorter


def rounded_same(first, second):
    return kinds_match(first['kind'], second['kind']) and same_value(first, second, first['kind'] not in ('year', 'date', 'hour'))


class Notes:
    def __init__(self, sentences):
        self.lines = sentences
        self.words = [meaning_words(line['text']) for line in sentences]
        self.starts, self.numbers, self.known = defaultdict(lambda: defaultdict(set)), defaultdict(set), {}
        for number, line in enumerate(sentences):
            for word in self.words[number]:
                self.starts[word[:SHORTEST_WORD]][word].add(number)
            for value in number_set(line['text']):
                self.numbers[value].add(number)
        self.values = [value for line in sentences for value in values_of(line['text'])]
        self.size = sum(len(line['text']) + 8 for line in sentences)

    def lines_with(self, word):
        if word not in self.known:
            self.known[word] = {number for other, numbers in self.starts.get(word[:SHORTEST_WORD], {}).items() if alike(other, word) for number in numbers}
        return self.known[word]

    def foreign_to(self, sentences):
        said = {word[:SHORTEST_WORD + 1] for found in sentences for word in meaning_words(found['text'])}
        own = {word[:SHORTEST_WORD + 1] for words in self.words for word in words}
        return bool(own) and len(own & said) < FOREIGN_SHARE * len(own)

    def near(self, text, limit=NEAR):
        scores = Counter()
        for found in [self.lines_with(word) for word in meaning_words(text)] + [self.numbers.get(value, set()) for value in number_set(text)]:
            for number in found:
                scores[number] += math.log(1 + len(self.lines) / len(found))
        spread = {near: scores[near] + BESIDE * max(scores[near - 1], scores[near + 1]) for number in list(scores) for near in (number - 1, number, number + 1) if 0 <= near < len(self.lines)}
        return sorted(spread, key=lambda number: (-spread[number], number))[:limit]

    def beside(self, number, reach=1):
        return [near for near in range(max(0, number - reach), min(len(self.lines), number + reach + 1)) if self.lines[near]['place']['file_id'] == self.lines[number]['place']['file_id']]

    def chosen(self, texts, room, without=()):
        if self.size <= room:
            return [number for number in range(len(self.lines)) if number not in without]
        ranked, taken, left = [self.near(text) for text in texts], set(), room
        for turn in range(NEAR):
            for order in ranked:
                for number in self.beside(order[turn]) if turn < len(order) else ():
                    size = len(self.lines[number]['text']) + 8
                    if number not in taken and number not in without and size <= left:
                        taken.add(number)
                        left -= size
        return sorted(taken)

    def parts(self, room):
        made, left = [], 0
        for number, line in enumerate(self.lines):
            if not made or len(line['text']) + 8 > left:
                made.append([])
                left = room
            made[-1].append(number)
            left -= len(line['text']) + 8
        return made

    def shown(self, numbers):
        return '\n'.join(f'{number + 1}. {MARK_RE.sub("", self.lines[number]["text"])}' for number in numbers)

    def share(self, text, numbers):
        words, around = meaning_words(text), set(numbers)
        return sum(not self.lines_with(word).isdisjoint(around) for word in words) / len(words) if words else 0

    def linked(self, text, number, quote):
        above = [near for near in self.beside(number) if near < number and self.heading(near)]
        said, quoted = meaning_words(text), meaning_words(quote)
        if self.share(text, above) or any(alike(written, word) for written in quoted for word in said) or number_set(text) & number_set(quote):
            return True
        formula, part = squeezed(text).casefold(), squeezed(quote).casefold()
        return bool(RELATION.search(part)) and (part in formula or formula in part)

    def heading(self, number):
        text = self.lines[number]['text']
        return text.endswith(':') or len(text.split()) <= HEADING_WORDS

    def quoted(self, quote, hint, numbers):
        wanted = squeezed(MARK_RE.sub('', quote)).casefold().strip('"„”.…')
        if sum(char.isalnum() for char in wanted) < 2:
            return None
        order = sorted(numbers, key=lambda number: number != hint - 1)
        return next((number for number in order if wanted in squeezed(MARK_RE.sub('', self.lines[number]['text'])).casefold()), None)

    def thin(self, number):
        text = self.lines[number]['text']
        return len(index_words(text)) < 2 and not RELATION.search(text) and not number_set(text)

    def repeats(self, text, number):
        line = self.lines[number]['text']
        if RELATION.search(text):
            return squeezed(text).casefold().rstrip('.') in squeezed(line).casefold()
        stems = content_stems(text)
        said = set(tokens(line))
        return (
            len(stems) > 1 and stems <= content_stems(line) and number_set(text) <= number_set(line) and not (negations(text) - negations(line)) % 2
            and all(word in said for word in tokens(text) if word in LIMITS) and not different(values_of(text), values_of(line)))

    def copy_of(self, text):
        return next((number for number in (range(len(self.lines)) if RELATION.search(text) else self.near(text)) if self.repeats(text, number)), None)

    def absent_value(self, text):
        for value in values_of(text):
            if not any(char.isdigit() for char in value['text']) or any(rounded_same(value, other) for other in self.values):
                continue
            plain = number_set(value['text'])
            percent = {f'{value["value"] / 100:g}', f'{value["value"] * 100:g}'} if isinstance(value['value'], (int, float)) else set()
            known = {number.replace(',', '.') for number in self.numbers}
            if plain <= set(self.numbers) or percent & known or value['kind'] == 'year' and str(value['value'])[2:] in known:
                continue
            return value['text']
        return ''
