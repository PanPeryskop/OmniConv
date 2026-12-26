import re

from . import captions
from .speech import CUE_CHARS, CUE_PAUSE, CUE_SECONDS, SENTENCE_END, short_clock, two_lines, clock, readable

PERSON = {'en': 'Person', 'pl': 'Osoba', 'de': 'Person', 'es': 'Persona'}
THRESHOLD = 0.7
FAR = 2.0
MIN_TURN_WORDS = 2
MAX_NAMES = 12


def speaker_at(turns, start, end):
    best, score = None, 0.0
    middle = (start + end) / 2
    for begin, finish, speaker in turns:
        shared = min(end, finish) - max(start, begin)
        if shared > score:
            best, score = speaker, shared
    if best is not None:
        return best
    near = min(turns, key=lambda turn: max(turn[0] - middle, middle - turn[1], 0), default=None)
    return near[2] if near and max(near[0] - middle, middle - near[1], 0) <= FAR else None


def words_of(segments):
    for segment in segments:
        yield from segment.get('words') or [[segment['start'], segment['end'], f' {segment["text"]}']]


def label_words(segments, turns):
    labelled, last = [], None
    for start, end, text in words_of(segments):
        speaker = speaker_at(turns, start, end)
        last = speaker if speaker is not None else last
        labelled.append([start, end, text, last])
    runs = []
    for word in labelled:
        if runs and runs[-1][0][3] == word[3]:
            runs[-1].append(word)
        else:
            runs.append([word])
    for number in range(1, len(runs)):
        run, before = runs[number], runs[number - 1]
        ends = before[-1][2].strip().endswith(SENTENCE_END)
        if not ends and len(run) < MIN_TURN_WORDS:
            for word in run:
                word[3] = before[-1][3]
    return labelled


def cues_with_speakers(segments, turns):
    cues = []
    for start, end, text, speaker in label_words(segments, turns):
        current = cues[-1] if cues else None
        full = current and (
            current['speaker'] != speaker or len(current['text']) + len(text) > CUE_CHARS or end - current['start'] > CUE_SECONDS or start - current['end'] > CUE_PAUSE
            or (current['text'].endswith(SENTENCE_END) and len(current['text']) > CUE_CHARS // 3)
        )
        if not current or full:
            cues.append({'start': start, 'end': end, 'text': text.lstrip(), 'speaker': speaker})
        else:
            current['text'] += text
            current['end'] = end
    return [cue for cue in cues if cue['text'].strip()]


def names_for(cues, given, language):
    given = [name.strip() for name in re.split(r'[,;]', given or '') if name.strip()][:MAX_NAMES]
    order = list(dict.fromkeys(cue['speaker'] for cue in cues if cue['speaker'] is not None))
    return {speaker: given[number] if number < len(given) else f'{PERSON.get(language, PERSON["en"])} {number + 1}' for number, speaker in enumerate(order)}


def turns_of(cues):
    blocks = []
    for cue in cues:
        long_enough = blocks and cue['start'] - blocks[-1]['start'] >= captions.PARAGRAPH_SECONDS and blocks[-1]['text'].endswith(SENTENCE_END)
        if not blocks or blocks[-1]['speaker'] != cue['speaker'] or long_enough:
            blocks.append({**cue, 'text': cue['text'].strip()})
        else:
            blocks[-1]['text'] += f' {cue["text"].strip()}'
            blocks[-1]['end'] = cue['end']
    return blocks


def as_text(cues, names):
    return '\n\n'.join(f'{names.get(block["speaker"], "?")}: {block["text"]}' for block in turns_of(cues)) + '\n'


def as_markdown(title, cues, names):
    blocks = [f'**{captions.escaped(names.get(block["speaker"], "?"))}** ({short_clock(block["start"])}): {captions.escaped(block["text"])}' for block in turns_of(cues)]
    return '\n\n'.join([f'# {captions.escaped(title)}', *blocks]) + '\n'


def as_srt(cues, names):
    lines, last = [], None
    for number, cue in enumerate(readable(cues), 1):
        who = f'{names.get(cue["speaker"], "?")}: ' if cue['speaker'] != last else ''
        last = cue['speaker']
        lines.append(f'{number}\n{clock(cue["start"], ",")} --> {clock(cue["end"], ",")}\n{two_lines(who + cue["text"])}\n')
    return '\n'.join(lines)
