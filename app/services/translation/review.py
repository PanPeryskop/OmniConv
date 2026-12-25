import os
import re

from .. import reviews
from ..steps.core import SUFFIXES
from . import files
from .memory import translation_memory
from .run import Part, digest, pieces
from .tagged import TAG, plain, problems, repair

AROUND = 160
LABEL = 60
KIND = 'translation'
VIEW = 'view'


def group_id(segment):
    return digest(segment.source, sorted(segment.literals.items()), segment.limit)


def shown(text, literals):
    return TAG.sub(lambda tag: tag[0] if TAG.fullmatch(literals.get(int(tag[2]), tag[0])) else literals[int(tag[2])], text)


def hidden(text, literals):
    out = text
    for number, literal in sorted(literals.items(), key=lambda item: (-len(item[1]), item[0])):
        if not TAG.fullmatch(literal):
            out = out.replace(literal, f'<{number}/>', 1)
    return out


def items_of(segments, groups):
    texts = [segment.text for segment in segments]
    places = {id(segment): at for at, segment in enumerate(segments)}
    items = []
    for group in groups:
        first = group.first
        at, words = places[id(first)], ' '.join(first.text.split())
        items.append({
            'id': group_id(first), 'kind': 'text', 'label': f'{first.number}. {words[:LABEL]}{"…" if len(words) > LABEL else ""}', 'group': first.place,
            'before': shown(first.source, first.literals), 'value': shown(group.target, first.literals), 'quote': first.text, 'unsure': bool(group.reasons), 'reason': ' '.join(group.reasons),
            'place': {**(first.spot and {'file': VIEW, **first.spot} or {'file': None}), 'context': [f'{texts[at - 1][-AROUND:]}\n' if at else '', f'\n{texts[at + 1][:AROUND]}' if at + 1 < len(texts) else '']},
        })
    return items


def keep(context, item, path, segments, groups, languages, style, options, view=None):
    data = {'languages': languages, 'style': style, 'options': options, 'stem': item.base}
    return context.review(KIND, item.stem, items_of(segments, groups), {'source': (path, item.name), **({VIEW: (view, f'{item.base}.pdf')} if view else {})}, data)


def apply(review, folder):
    options, path = review.data['options'], review.files['source']['path']
    segments, waiting, approved = files.extract(path, options).segments, {item['id'] for item in review.unchecked()}, {}
    for segment in segments:
        name = group_id(segment)
        item = review.by_id.get(name)
        if not item:
            continue
        answer = hidden(review.final(item), segment.literals)
        segment.target = repair(segment.source, answer, segment.kept) if answer.strip() else segment.source
        segment.marked = name in waiting
        if item['state'] in ('accepted', 'edited') and segment.target != segment.source:
            approved[name] = segment
    suffix = SUFFIXES['translated'].get(review.language, SUFFIXES['translated']['en'])
    name = f'{review.data["stem"]}_{suffix}{options.get("picture") or os.path.splitext(path)[1]}'
    target = os.path.join(folder, name)
    files.apply(path, segments, target, options)
    if options.get('remember') and review.owner:
        translation_memory.keep(review.owner, review.data['languages'], review.data['style'], list(filter(None, map(pair, approved.values()))))
    return target, name


def pair(segment):
    if len(list(pieces(segment.source))) > 1:
        return None
    part = Part(segment.source, segment)
    if not part.worth or not segment.target.startswith(part.head) or not segment.target.endswith(part.tail):
        return None
    middle = segment.target[len(part.head):len(segment.target) - len(part.tail)]
    numbers = {old: new for new, old in part.back.items()}
    if any(int(tag[2]) not in numbers for tag in TAG.finditer(middle)):
        return None
    middle = re.sub(r'\s+', ' ', TAG.sub(lambda tag: f'<{tag[1]}{numbers[int(tag[2])]}{tag[3]}>', middle)).strip()
    return (part.text, middle) if plain(middle).strip() and not problems(part.text, middle) else None


reviews.register(KIND, apply, 'translate')
