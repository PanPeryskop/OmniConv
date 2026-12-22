import re
from difflib import SequenceMatcher

from . import anki_bold
from .anki_source import letters
from .card_text import spaced, with_mathjax

PREVIOUS_CHARS = 400
CHUNK_CHARS = 5000
MIN_QUOTE = 10
QUOTE_MATCH = 0.6
MIN_FORMULA = 3
CLOZE_RE = re.compile(r'\{\{c(\d+)::(.+?)(?:::([^{}]*?))?\}\}', re.S)
TAG_RE = re.compile(r'</?(?:material|instructions|outline|previous)>', re.I)
MATH_CONTROL = {
    '\x08': ('\\b', 'eta|ar|egin|inom|oldsymbol|ullet|ig'), '\x0c': ('\\f', 'rac|orall'),
    '\t': ('\\t', 'ext|imes|heta|an|au|frac|riangle|o'), '\r': ('\\r', 'ight|ho|angle|m'),
}
MATH_RE = re.compile(r'\\\(.+?\\\)|\\\[.+?\\\]', re.S)
PLAIN_MATH_RE = re.compile(r'\\\(\s*\\text\{([^{}\\$^_]*)\}\s*\\\)')
ELLIPSIS_RE = re.compile(r'\[?(?:\.{3}|…)\]?')
GREEK = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'Delta': 'Δ', 'epsilon': 'ε', 'eta': 'η', 'theta': 'θ', 'lambda': 'λ',
    'mu': 'μ', 'nu': 'ν', 'pi': 'π', 'rho': 'ρ', 'sigma': 'σ', 'Sigma': 'Σ', 'tau': 'τ', 'phi': 'φ', 'varphi': 'φ', 'omega': 'ω', 'Omega': 'Ω',
}
LATEX_RE = re.compile(r'\\[a-zA-Z]{2,}|\^\{')
POWER_RE = re.compile(r'[\d.,]+(?:\s*[·⋅×]\s*\d+)?\^\{[^{}]*\}')
LOOSE_MATH_RE = re.compile(r'(?:[\w({\[⟨][^\s\\]*\s*(?:[=+\-−<>·→]\s*)?)?\\[a-zA-Z]{2,}(?:[^\w\s,.;]|\{[^{}]*\}|[\w^_]|\s*\\[a-zA-Z]+|\s*[=+\-−<>·→]\s*|\s+(?=[\w(]{1,3}(?:[\s^_=+)]|$)))*')
BREAKS = ('\n\n', '\n', '. ', ' ')


def split_text(text, limit):
    parts = []
    while len(text) > limit:
        cut = next((at + len(mark) for mark in BREAKS if (at := text.rfind(mark, limit // 2, limit)) > 0), limit)
        parts.append(text[:cut].strip())
        text = text[cut:]
    parts.append(text.strip())
    return [part for part in parts if letters(part)]


def chapter_at(source, unit):
    return next((chapter for chapter in source['chapters'] if chapter['start'] <= unit <= chapter['end']), None)


def place_of(passage):
    place = {key: passage.get(key) for key in ('file', 'file_id', 'page', 'chapter', 'unit')}
    return place if passage.get('time') is None else {**place, 'time': passage['time']}


def build_chunks(sources, limit=CHUNK_CHARS):
    chunks, size, place = [], 0, None
    for number, source in enumerate(sources):
        for segment in source['segments']:
            chapter = chapter_at(source, segment['unit'])
            group = (number, chapter['start'] if chapter else None)
            for text in split_text(TAG_RE.sub('', segment['text']), limit):
                if not chunks or size + len(text) > limit or group != place:
                    chunks.append([])
                    size, place = 0, group
                chunks[-1].append({
                    'file': source['name'], 'page': segment['page'], 'chapter': chapter['title'] if chapter else '',
                    'text': text, 'unit': segment['unit'], 'file_id': source.get('id'), 'group': group,
                    'bold': anki_bold.spans(text, segment.get('bold', ())), 'time': segment.get('time'),
                })
                size += len(text)
    return chunks


def previous_text(chunks, index):
    if not index:
        return ''
    before, after = chunks[index - 1][-1], chunks[index][0]
    if before['group'][0] != after['group'][0] or after['unit'] - before['unit'] > 1:
        return ''
    return before['text'][-PREVIOUS_CHARS:]


def normalized(text):
    return ''.join(char for char in (text or '').casefold() if char.isalnum())


def plain_cloze(text):
    return CLOZE_RE.sub(r'\2', text)


def plain_math(text):
    text = re.sub(r'\\(?:frac|tfrac|dfrac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}', r'\1/\2', text)
    return re.sub(r'\\([a-zA-Z]+)', lambda match: GREEK.get(match.group(1), ''), text)


def compact(text):
    return re.sub(r'[\s{}()\[\]$\\⋅·*_^]+', '', text).casefold()


def is_formula(text):
    return '=' in text and len(normalized(text)) >= MIN_FORMULA


def locate(quote, passages, hint=None):
    quote = plain_math(restore_math(quote or ''))
    order = list(range(len(passages)))
    if isinstance(hint, int) and 1 <= hint <= len(passages):
        order.insert(0, order.pop(hint - 1))
    if is_formula(quote):
        found = next((i for i in order if compact(quote) in compact(passages[i]['text'])), None)
        if found is not None:
            return passages[found]
    pieces = [piece for piece in (normalized(part) for part in ELLIPSIS_RE.split(quote)) if len(piece) >= MIN_QUOTE]
    if len(pieces) < 2:
        return locate_text(normalized(quote), passages, order)
    found = [locate_text(piece, passages, order) for piece in pieces]
    return found[0] if all(found) else None


def locate_text(needle, passages, order):
    haystacks = [normalized(passage['text']) for passage in passages]
    for index in order:
        if needle in haystacks[index] and len(needle) >= min(MIN_QUOTE, len(haystacks[index])):
            return passages[index]
    if len(needle) < MIN_QUOTE * 1.5:
        return None
    best = None
    for index in order:
        size = SequenceMatcher(None, needle, haystacks[index], autojunk=False).find_longest_match().size
        if size >= len(needle) * QUOTE_MATCH and (best is None or size > best[0]):
            best = (size, index)
    return passages[best[1]] if best else None


def restore_math(text):
    for char, (escape, commands) in MATH_CONTROL.items():
        text = re.sub(f'{re.escape(char)}(?=(?:{commands}))', lambda _, escape=escape: escape, text)
    text = MATH_RE.sub(lambda match: re.sub(r'\n(?=(?:u|eq|abla|e|i|ot)\b)', r'\\n', match.group()), text)
    text = MATH_RE.sub(lambda match: spaced(match.group()), with_mathjax(text))
    if LATEX_RE.search(MATH_RE.sub('', text)):
        text = wrap_math(text)
    return PLAIN_MATH_RE.sub(lambda match: match.group(1).strip(), text)


def loose_math(text):
    pattern = LOOSE_MATH_RE if re.search(r'\\[a-zA-Z]{2,}', text) else POWER_RE
    return pattern.sub(lambda match: f'\\({match.group()}\\)', text)


def wrap_math(text):
    parts = [part for part in re.split(r'(\\\(.+?\\\)|\\\[.+?\\\])', text, flags=re.S) if part]
    return ''.join(part if MATH_RE.fullmatch(part) else loose_math(part) for part in parts)


def numbers(text):
    return {number.replace(',', '.') for number in re.findall(r'\d+(?:[.,]\d+)?', text) if len(number) > 1}
