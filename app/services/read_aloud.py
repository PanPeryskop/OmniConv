import json
import os
import re
from collections import Counter

from . import ffmpeg
from .anki_text import TAG_RE
from .worker import WorkerFailed

LANGUAGES = ('pl', 'en', 'de', 'es', 'fr', 'it', 'pt', 'cs', 'uk', 'ru')
VOICES = {'woman': 6, 'man': 0}
SPEEDS = {'slow': 0.9, 'normal': 1.05, 'fast': 1.25}
STEPS = 8
MAX_PART = 260
PAUSES = {'sentence': 0.12, 'paragraph': 0.45, 'chapter': 1.1}
EDGE_SHARE = 0.4
SENTENCE_RE = re.compile(r'(?<=[.!?…])["”»)]*\s+(?=["„«(]?[A-ZĄĆĘŁŃÓŚŹŻÄÖÜÁÉÍÑÚ¿¡0-9А-ЯІЇЄҐ])')
ABBREVIATION_RE = re.compile(r'\b(?:np|tzn|tj|itd|itp|dr|prof|mgr|inż|ul|str|rys|tab|wg|ok|św|nr|ang|łac|vs|e\.g|i\.e|Fig|Abb|z\.B|bzw|ca)\.$', re.I)
CLEANERS = (
    (re.compile(r'https?://\S+|www\.\S+|\S+@\S+\.\w+'), ' '),
    (re.compile(r'\\[()\[\]]|\$+'), ' '),
    (re.compile(r'\\(?:frac|sqrt|text|mathrm|left|right|cdot|times)\b'), ' '),
    (re.compile(r'\[\d+(?:\s*[,–-]\s*\d+)*\]'), ' '),
    (re.compile(r'\s*[•▪●◦‣\ue000-\uf8ff]+\s*'), '\n\n'),
    (re.compile(r'(?m)^\s*(?:[-*]|\d{1,3}[.)])\s+'), '\n'),
    (re.compile(r'[*_`#|~^{}<>\\]+'), ' '),
    (re.compile(r'\.{3,}|…+|(?:\. ){3,}'), '. '),
    (re.compile(r'(\w)-\n(\w)'), r'\1\2'),
    (re.compile(r'[ \t]+([,.;:!?])'), r'\1'),
)


def edge_lines(segments):
    counts = Counter()
    for segment in segments:
        lines = [line.strip() for line in segment['text'].split('\n') if line.strip()]
        counts.update({re.sub(r'\d+', '#', line) for line in (*lines[:2], *lines[-2:])})
    return {line for line, count in counts.items() if len(segments) > 3 and count >= max(3, len(segments) * EDGE_SHARE)}


def spoken_text(text, repeated=frozenset()):
    lines = [line for line in TAG_RE.sub('', text).split('\n') if re.sub(r'\d+', '#', line.strip()) not in repeated and not re.fullmatch(r'\s*[-–]?\s*\d{1,4}\s*[-–]?\s*', line)]
    text = '\n'.join(lines)
    for pattern, value in CLEANERS:
        text = pattern.sub(value, text)
    return text


def paragraphs(text):
    blocks, current, last = [], '', 0
    lines = [' '.join(line.split()) for line in text.split('\n')]
    sizes = sorted(len(line) for line in lines if line)
    usual = sizes[int(len(sizes) * 0.8)] if sizes else 0
    for line in lines:
        if not line:
            blocks.append(current)
            current = ''
            continue
        if current and last < usual * 0.8 and line[:1].isupper() and not current.endswith((',', ';', '-')):
            blocks.append(current)
            current = line
        else:
            current = f'{current} {line}'.strip()
        last = len(line)
    return [block for block in (*blocks, current) if sum(char.isalnum() for char in block) > 1]


def sentences(block):
    found = []
    for piece in SENTENCE_RE.split(block):
        if found and ABBREVIATION_RE.search(found[-1]):
            found[-1] += f' {piece}'
        else:
            found.append(piece)
    return found


def split_long(sentence):
    while len(sentence) > MAX_PART:
        cut = max((sentence.rfind(mark, 60, MAX_PART) for mark in ('; ', ', ', ': ', ' - ', ' – ')), default=-1)
        cut = cut + 1 if cut > 0 else sentence.rfind(' ', 60, MAX_PART)
        cut = cut if cut > 0 else MAX_PART
        yield sentence[:cut].strip()
        sentence = sentence[cut:].strip()
    if sentence:
        yield sentence


def speech_parts(block):
    joined = []
    for sentence in sentences(block):
        for piece in split_long(sentence):
            if joined and len(joined[-1]) + len(piece) < MAX_PART // 2:
                joined[-1] += f' {piece}'
            else:
                joined.append(piece)
    return [piece if piece[-1:] in '.!?…:;,' else f'{piece}.' for piece in joined]


def reading_plan(material, title):
    segments, chapters = material['segments'], material['chapters']
    repeated = edge_lines(segments) if material['paged'] else frozenset()
    if not chapters and material['kind'] == 'pptx':
        chapters = [{'title': heading['title'], 'start': heading['page'], 'end': heading['page']} for heading in material['headings']]
    parts, marks = [], []
    chapter = None
    for segment in segments:
        entered = next((item for item in reversed(chapters) if item['start'] <= segment['unit'] <= item['end']), None)
        if entered is not chapter or not marks:
            chapter = entered
            if parts:
                parts[-1]['pause'] = PAUSES['chapter']
            marks.append({'title': chapter['title'] if chapter else title, 'part': len(parts)})
        for block in paragraphs(spoken_text(segment['text'], repeated)):
            pieces = speech_parts(block)
            parts += [{'text': piece, 'pause': PAUSES['sentence']} for piece in pieces]
            if pieces:
                parts[-1]['pause'] = PAUSES['paragraph']
    if len(marks) == 1 and material['pages'] and material['pages'] > 1 and len(parts) > 40:
        marks = page_marks(segments, repeated, title)
    return parts, [mark for mark in marks if mark['part'] < len(parts)]


def page_marks(segments, repeated, title):
    marks, count = [], 0
    for segment in segments:
        marks.append({'title': f'{title} - {segment["page"]}', 'part': count})
        count += sum(len(speech_parts(block)) for block in paragraphs(spoken_text(segment['text'], repeated)))
    return marks


def escaped(value):
    return re.sub(r'([=;#\\\n])', r'\\\1', value)


def write_marks(path, title, marks, starts, seconds):
    times = [starts[mark['part']] for mark in marks] + [seconds]
    lines = [';FFMETADATA1', f'title={escaped(title)}']
    for mark, start, end in zip(marks, times, times[1:]):
        lines += ['[CHAPTER]', 'TIMEBASE=1/1000', f'START={int(start * 1000)}', f'END={int(end * 1000)}', f'title={escaped(mark["title"][:120])}']
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')


def read_aloud(material, title, target, options, context, script, model_folder, language):
    parts, marks = reading_plan(material, title)
    if not parts:
        raise WorkerFailed('There is no text to read', code='err_listen_empty')
    folder = os.path.dirname(target)
    listing, sound, details = (os.path.join(folder, name) for name in ('parts.json', 'sound.raw', 'marks.txt'))
    with open(listing, 'w', encoding='utf-8') as handle:
        json.dump(parts, handle, ensure_ascii=False)
    with context.part(0, 0.93) as part:
        found = context.worker(script, {
            'task': 'voice', 'folder': str(model_folder), 'parts': listing, 'output': sound, 'voice': VOICES[options['voice']],
            'speed': SPEEDS[options['speed']], 'steps': STEPS, 'language': language,
        }, part.report)
    write_marks(details, title, marks, found['starts'], found['seconds'])
    codec = ['-c:a', 'libmp3lame', '-b:a', '80k', '-id3v2_version', '3'] if target.endswith('.mp3') else ['-c:a', 'aac', '-b:a', '80k', '-movflags', '+faststart']
    with context.part(0.93, 0.07) as part:
        finished = ffmpeg.run([
            '-f', 's16le', '-ar', str(found['rate']), '-ac', '1', '-i', sound, '-i', details, '-map', '0:a', '-map_metadata', '1', '-map_chapters', '1',
            '-af', 'loudnorm=I=-18:TP=-2:LRA=9', '-ar', '44100', *codec, target,
        ], found['seconds'], part.report, context.stopped)
    if not finished:
        context.check()
    for path in (listing, sound, details):
        os.remove(path)
    return found['seconds'], len(marks)
