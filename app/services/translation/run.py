import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from ...utils.exceptions import CodedError
from .checks import detect, names_of
from .engine import Translator
from .memory import translation_memory
from .tagged import TAG, core, cuts, plain, singles

VERSION = 2
BATCH_PARTS = 12
BATCH_CHARS = 3000
LONG = 1500
BEFORE = 2
PHRASES = 60
PHRASE_TIMES = 3
LEAST = 6
SHORTER = 'The translation in <before> is right but too long for its place. Write a shorter one with the same meaning, at most {limit} characters. Keep every number and name.'
WORTH = re.compile(r'[^\W\d_]{2,}')
SENTENCE_END = re.compile(r'[.!?…]["”»)]?\s+$')
PHRASE = re.compile(r'[^\W\d_]{3,}(?:[ -][^\W\d_]{2,}){0,2}')


@dataclass
class Group:
    segments: list
    target: str = None
    reasons: list = field(default_factory=list)
    known: bool = False

    @property
    def first(self):
        return self.segments[0]


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def renumbered(text, numbers=None):
    numbers = {} if numbers is None else numbers
    return TAG.sub(lambda tag: f'<{tag[1]}{numbers.setdefault(int(tag[2]), len(numbers) + 1)}{tag[3]}>', text), numbers


def pieces(text, limit=LONG):
    while len(text) > limit:
        places = [at for _count, at in cuts(text) if limit // 3 < at <= limit]
        sentences = [at for at in places if SENTENCE_END.search(text[:at])]
        if not places:
            places = [at for _count, at in cuts(text) if limit < at < len(text)][:1]
        if not places:
            break
        at = (sentences or places)[-1]
        yield text[:at]
        text = text[at:]
    yield text


class Part:
    def __init__(self, text, segment):
        self.head, middle, self.tail = core(text)
        self.text, numbers = renumbered(middle)
        self.back = {new: old for old, new in numbers.items()}
        self.kept = [numbers[number] for number in segment.kept if number in numbers]
        self.limit = segment.limit
        self.worth = bool(WORTH.search(plain(self.text)))
        self.id = digest(self.text, sorted(self.kept), self.limit)

    def whole(self, text):
        return self.head + TAG.sub(lambda tag: f'<{tag[1]}{self.back[int(tag[2])]}{tag[3]}>', text) + self.tail

    def described(self):
        return {'text': self.text, 'kept': self.kept, 'limit': self.limit}


def batches(parts):
    group, size = [], 0
    for part in parts:
        if group and (len(group) >= BATCH_PARTS or size + len(part.text) > BATCH_CHARS):
            yield group
            group, size = [], 0
        group.append(part)
        size += len(part.text)
    if group:
        yield group


def frequent(texts):
    found = Counter()
    for text in texts:
        for match in PHRASE.finditer(plain(text)):
            found[match[0]] += 1
    repeated = [phrase for phrase, times in found.items() if times >= PHRASE_TIMES and len(phrase) >= 5]
    return sorted(sorted(repeated, key=lambda phrase: (-found[phrase] * (1 + phrase.count(' ')), phrase))[:PHRASES])


def language_pair(segments, source, target):
    if source == 'auto':
        source = detect('\n'.join(segment.text for segment in segments))
        if source == target:
            raise CodedError('err_translate_same', 'The document is already in this language', language=target)
    elif source == target:
        raise CodedError('err_translate_same', 'The document is already in this language', language=target)
    return source, target


def run(segments, options, context, owner=None, terms=(), subtitles=False):
    languages = language_pair(segments, options['language'], options['target'])
    grouped = {}
    for segment in segments:
        grouped.setdefault((segment.source, tuple(sorted(segment.literals.items())), segment.limit), []).append(segment)
    split = {key: [Part(piece, group[0]) for piece in pieces(key[0])] for key, group in grouped.items()}
    unique = {part.id: part for parts in split.values() for part in parts if part.worth}
    if not unique:
        raise CodedError('err_translate_empty', 'There is no text to translate')
    style = digest([list(term) for term in terms], options['tone'], options['numbers'])
    remembered = translation_memory.find(owner, languages, style, [part.text for part in unique.values()]) if owner else {}
    done = {part.id: {'text': remembered[part.text], 'reasons': [], 'known': True} for part in unique.values() if part.text in remembered}
    styled = {plain(part.text): part.id for part in unique.values() if TAG.search(part.text) and not singles(part.text)}
    same = {part.id: styled[part.text] for part in unique.values() if part.id not in done and part.text in styled}
    waiting = list(batches([part for part in unique.values() if part.id not in done and part.id not in same]))
    translate(waiting, languages, options, context, terms, subtitles, done, [part.text for part in unique.values()])
    for part_id, other in same.items():
        found = done[other]
        done[part_id] = {**found, 'text': found['text'] and plain(found['text']), 'reasons': [name for name in found['reasons'] if name not in ('tag', 'style')]}
    results = []
    for key, group in grouped.items():
        parts = split[key]
        if not any(part.worth for part in parts):
            if any(segment.reasons for segment in group):
                results.append(Group(group, key[0]))
                for segment in group:
                    segment.target = key[0]
            continue
        answers = [done[part.id] if part.worth else {'text': part.text, 'reasons': []} for part in parts]
        reasons = list(dict.fromkeys(name for answer in answers for name in answer['reasons']))
        target = ''.join(part.whole(part.text if answer['text'] is None else answer['text']) for part, answer in zip(parts, answers))
        results.append(Group(group, target, reasons, all(answer.get('known') for part, answer in zip(parts, answers) if part.worth)))
        for segment in group:
            segment.target = target
    return languages, style, results


def translate(waiting, languages, options, context, terms, subtitles, done, texts):
    if not waiting:
        return
    translator = context.hold(Translator(languages, options, terms, subtitles, on_progress=lambda **_values: None))
    total = len(waiting) + 1
    about = [VERSION, languages, options['tone'], options['numbers'], options.get('title'), [list(term) for term in terms], subtitles]
    phrases = frequent(texts) if len(waiting) > 1 else []
    translator.names = names_of(texts)
    try:
        translator.hints = context.unit(['terms', digest(about, phrases)], lambda: translator.find_terms(phrases, '\n'.join(texts)), of=total)
        before = []
        for number, batch in enumerate(waiting):
            described = [part.described() for part in batch]
            key = ['part', number, digest(about, translator.hints, described, before)]
            answers = context.unit(key, lambda described=described, before=before: translator.translate(described, before), of=total)
            for part, answer in zip(batch, answers):
                done[part.id] = answer
            before = [[part.text, answer['text']] for part, answer in zip(batch, answers) if answer['text']][-BEFORE:]
            context.report((number + 1) / len(waiting))
    except CodedError as error:
        if error.code == 'err_cancelled':
            context.check()
        raise


def shorter(translator, part, text, limit):
    answer = translator.ask([{**part, 'limit': limit}], [[part['text'], text]], SHORTER.format(limit=limit)).get(1)
    before, after = translator.judge(part, text), translator.judge(part, answer)
    return answer if answer and len(plain(answer)) < len(plain(text)) and not set(after) - set(before) else None


def shorten(groups, shares, languages, options, context, terms=()):
    tight = [(group, min(shares[segment.key] for segment in group.segments if segment.key in shares)) for group in groups if any(segment.key in shares for segment in group.segments)]
    tight = [(group, share) for group, share in tight if group.target != group.first.source and len(list(pieces(group.first.source))) == 1]
    if not tight:
        return
    translator = context.hold(Translator(languages, options, terms, on_progress=lambda **_values: None))
    translator.names = names_of([group.first.source for group in groups])
    before, context.scope = context.scope, f'{context.scope}/shorter'
    try:
        for group, share in tight:
            part = Part(group.first.source, group.first)
            numbers = {old: new for new, old in part.back.items()}
            text = TAG.sub(lambda tag, numbers=numbers: f'<{tag[1]}{numbers[int(tag[2])]}{tag[3]}>' if int(tag[2]) in numbers else '', group.target[len(part.head):len(group.target) - len(part.tail)])
            limit = max(LEAST, int(len(plain(text)) * share))
            answer = context.unit(['shorter', digest(part.id, text, limit)], lambda part=part, text=text, limit=limit: shorter(translator, part.described(), text, limit), of=len(tight))
            if answer:
                group.target = part.whole(answer)
                group.reasons.append('shorter')
                for segment in group.segments:
                    segment.target = group.target
    except CodedError as error:
        if error.code == 'err_cancelled':
            context.check()
        raise
    finally:
        context.scope = before
