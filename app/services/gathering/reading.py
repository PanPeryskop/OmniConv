from .. import anki_bold
from ..doc_search import chapter_at
from ..library_chat import without_commands
from . import originals, pieces
from .sentences import RELATION, spans, squeezed

MAX_SENTENCE = 420
MIN_LETTERS = 3
SHORT_WORDS = 4


def commandless(text):
    cleaned, left_out = without_commands({'text': text, 'parts': [{'text': text}]})
    return cleaned['text'] if left_out else text, left_out


def one_line(text):
    return ' '.join(text.split())


def sentence(text, place, before, bold, **more):
    return {'text': one_line(text), 'before': before, 'bold': bold, 'place': place, **more}


def with_equations(segment_text, known, place, used):
    for number, equation in enumerate(known.get('equations', ())):
        anchor = equation['said'] or equation['before']
        if number in used or anchor and squeezed(anchor) not in squeezed(segment_text):
            continue
        used.add(number)
        text = pieces.plain(equation['pieces'])
        if RELATION.search(text):
            yield {**sentence(text, place, '' if equation['said'] else equation['after'], False), 'pieces': equation['pieces'], 'quote': anchor, 'formula': True}


def note_spans(text):
    made = []
    for start, end in spans(text):
        before = text[made[-1][0]:start] if made else ''
        shortcut = before and '\n' not in before and (len(before.split()) < SHORT_WORDS or not text[start].isalnum() or text[start].islower())
        if shortcut:
            made[-1] = (made[-1][0], end)
        else:
            made.append((start, end))
    return made


def shorter_parts(text, start, end):
    while end - start > MAX_SENTENCE:
        space = text.rfind(' ', start, start + MAX_SENTENCE)
        middle = space if space > start else start + MAX_SENTENCE
        yield start, middle
        start = middle
    yield start, end


def read_file(name, file_id, path, material, added=None, everything=False):
    known, used, left_out, made = originals.read_originals(path, material), {}, 0, []
    for segment in material['segments']:
        chapter = chapter_at(material, segment['unit'])
        place = {'file': name, 'file_id': file_id, 'page': segment['page'], 'chapter': chapter['title'] if chapter else '', 'unit': segment['unit'], 'added': added}
        if segment.get('time') is not None:
            place['time'] = segment['time']
        text, dropped = commandless(segment['text'])
        left_out += dropped
        bold = anki_bold.spans(text, segment.get('bold', ()))
        here = known.get(segment['page'], {})
        hidden = {part for picture in here.get('pictures', ()) for part in picture['squeezed']}
        equations = {squeezed(equation['said']) for equation in here.get('equations', ()) if equation['said']}
        before = ''
        for start, end in [part for span in note_spans(text) for part in shorter_parts(text, *span)] if everything else spans(text):
            said, key = text[start:end], squeezed(text[start:end])
            if not everything and sum(char.isalpha() for char in said) < MIN_LETTERS and not RELATION.search(said) or key in equations:
                before = one_line(said) or before
                continue
            if RELATION.search(said) and any(key in part or len(part) > 4 and RELATION.search(part) and part in key for part in hidden):
                continue
            if len(said) <= MAX_SENTENCE:
                shaped = here.get('scripts', {}).get(key) or pieces.of_text(one_line(said))
                made.append(sentence(said, place, before, any(low < end and high > start for low, high in bold), **({'pieces': shaped} if shaped else {})))
            before = one_line(said)
        for picture in here.get('pictures', ()):
            if segment['page'] is not None and not picture.get('taken') and not commandless(picture['text'])[1]:
                picture['taken'] = True
                made.append({**sentence(picture['text'], place, '', False), 'picture': picture['picture'], 'formula': True})
        for equation in with_equations(text, here, place, used.setdefault(segment['page'], set())):
            if not commandless(equation['text'])[1]:
                made.append(equation)
    return made, left_out


