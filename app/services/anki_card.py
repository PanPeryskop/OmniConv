import hashlib
import json
import re
from difflib import SequenceMatcher

from . import anki_bold, anki_gaps, anki_visual
from .agent_providers import FENCE_RE, check_schema
from .anki_prompts import item_schema
from .anki_source import letters
from .anki_text import CLOZE_RE, MATH_RE, locate, normalized, numbers, place_of, plain_cloze, restore_math

LONG_ANSWER = 220
MAX_LIST_ITEMS = 5
MAX_TERM = 80
MAX_HIDDEN = 3
MAX_FIELD = 2000
MAX_QUOTE = 400
DUPLICATE_RATIO = 0.92
SAME_ANSWER_RATIO = 0.65
ECHO_RATIO = 0.4
THINK_RE = re.compile(r'<think>.*?(?:</think>|\Z)', re.S | re.I)
VAGUE_RE = re.compile(
    r'\b(?:w|według|zgodnie z) (?:tekst\w*|fragmen\w*|materiał\w*|autor\w*)|\bpowyższ\w+|\b(?:this|the|above) (?:text|passage|material|author)\b'
    r'|\bsegún (?:el|este) (?:texto|fragmento|autor|material)\b|\b(?:im|laut|dem) (?:text|abschnitt|autor)\b|\bobig\w+', re.I)


def card_front(card):
    return plain_cloze(card.get('text') or card.get('front') or '')


def card_key(card):
    if card.get('type') == 'occlusion':
        return card['uid'], ''
    return normalized(card_front(card)), normalized(card.get('back') or '')


def build_cloze(text, hidden):
    terms = [term for term in hidden if isinstance(term, str)] or [match[1] for match in CLOZE_RE.findall(text)]
    text = plain_cloze(text).strip()
    spans = []
    for term in terms:
        term = plain_cloze(term).strip()
        if not letters(term) or '::' in term or '{{' in term or '}}' in term:
            continue
        for match in re.finditer(rf'(?<!\w){re.escape(term)}(?!\w)', text, re.I):
            if all(match.end() <= start or match.start() >= end for start, end in spans):
                spans.append(match.span())
                break
        if len(spans) == MAX_HIDDEN:
            break
    spans.sort()
    for number, (start, end) in reversed(list(enumerate(spans, 1))):
        text = f'{text[:start]}{{{{c{number}::{text[start:end]}}}}}{text[end:]}'
    return text if spans and letters(CLOZE_RE.sub('', text)) else None


def card_fields(card_type, raw):
    if card_type == 'cloze':
        text = build_cloze(restore_math(raw['text']), [restore_math(term) for term in raw['hidden']])
        return {'text': text} if text and len(text) <= MAX_FIELD else None
    front, back = restore_math(raw['front']).strip(), restore_math(raw['back']).strip()
    if not letters(front) or not back or max(len(front), len(back)) > MAX_FIELD or normalized(front) == normalized(back):
        return None
    return {'front': front, 'back': back}


def reverse_term(term, back):
    term = restore_math(term).strip()
    return term if letters(term) and len(term) <= MAX_TERM and normalized(term) not in normalized(back) else ''


def answers_itself(fields):
    front, back = (anki_gaps.squeeze(fields.get(name) or '') for name in ('front', 'back'))
    return bool(back) and back in front and len(back) >= ECHO_RATIO * len(front)


def make_card(card_type, raw, passages, reverse=False):
    raw = {'weight': 2, **({'term': ''} if reverse else {}), **raw} if isinstance(raw, dict) else raw
    raw, errors = check_schema(item_schema(card_type, reverse), raw, 'card')
    if errors:
        return None
    raw = {name: anki_bold.unmark(value) if isinstance(value, str) else value for name, value in raw.items()}
    if 'hidden' in raw:
        raw['hidden'] = [anki_bold.unmark(term) for term in raw['hidden']]
    fields = card_fields(card_type, raw)
    passage = locate(raw['quote'], passages, raw['passage'])
    if not fields or not passage or answers_itself(fields):
        return None
    card = {
        'type': card_type, **fields, 'weight': min(3, max(1, raw['weight'])),
        'source': place_of(passage),
        'quote': raw['quote'].strip()[:MAX_QUOTE],
    }
    term = reverse_term(raw['term'], fields['back']) if reverse else ''
    return {**card, **({'term': term} if term else {}), 'uid': card_id(card), 'weak': weak_reason(card, passage)}


def is_duplicate(key, keys):
    front, back = key
    for other_front, other_back in keys:
        if front == other_front:
            return True
        needed = SAME_ANSWER_RATIO if back and back == other_back else DUPLICATE_RATIO
        if 2 * min(len(front), len(other_front)) < needed * (len(front) + len(other_front)):
            continue
        if SequenceMatcher(None, front, other_front, autojunk=False).ratio() >= needed:
            return True
    return not front


def parse_cards(content):
    content = THINK_RE.sub('', content or '').strip()
    fenced = FENCE_RE.search(content)
    body = fenced.group(1) if fenced else content
    start = body.find('[')
    if start < 0:
        return None
    decoder, position, cards = json.JSONDecoder(), start + 1, []
    while True:
        position = next((i for i in range(position, len(body)) if body[i] not in ' \t\r\n,'), len(body))
        if position >= len(body) or body[position] == ']':
            return cards
        try:
            card, position = decoder.raw_decode(body, position)
        except ValueError:
            return cards or None
        cards.append(card)


def weak_reason(card, passage):
    if card['type'] == 'cloze':
        return 'vague' if VAGUE_RE.search(card['text']) else None
    back = MATH_RE.sub('', card['back'])
    if VAGUE_RE.search(card['front']):
        return 'vague'
    if len(re.split(r'[;\n•]|,\s', back)) > MAX_LIST_ITEMS:
        return 'list'
    if len(back) > LONG_ANSWER:
        return 'long'
    if numbers(back) - numbers(passage['text']):
        return 'number'
    return None


def graphic_card(raw, place, image):
    raw, errors = check_schema(anki_visual.SCHEMA, {'weight': 2, **raw} if isinstance(raw, dict) else raw, 'card')
    fields = None if errors else card_fields('basic', raw)
    if not fields or answers_itself(fields):
        return None
    card = {'type': 'basic', **fields, 'weight': min(3, max(1, raw['weight'])), 'source': place, 'quote': '', 'visual': True, 'image': image}
    return {**card, 'uid': card_id(card), 'weak': None}


def reversed_card(card):
    return {**{key: value for key, value in card.items() if key != 'term'}, 'front': card['back'], 'back': card['term'], 'uid': f'{card["uid"]}r', 'reversed': True}


def card_id(card):
    body = '|'.join((card['type'], normalized(card['source']['file']), normalized(card.get('quote')), normalized(card_front(card))))
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def occlusion_id(card):
    image = card['image']
    return hashlib.sha256(f'{card["source"]["file"]}|{image["page"]}|{image["crop"]}'.encode()).hexdigest()[:16]
