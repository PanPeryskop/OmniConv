import html
import json
import re

TEXT_FORMATS = ('json3', 'vtt', 'srt')
PARAGRAPH_SECONDS = 60
SENTENCE_SECONDS = 25
CUE_SECONDS = 8
UNTITLED = '<Untitled'
TIME_RE = re.compile(r'(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->')
TAG_RE = re.compile(r'<[^>]*>')
SENTENCE_END = ('.', '?', '!', '…')


def usable(tracks):
    for ext in TEXT_FORMATS:
        for track in tracks or []:
            if track.get('ext') == ext and track.get('url') and 'm3u8' not in (track.get('protocol') or ''):
                return track
    return None


def pick_track(info):
    language = (info.get('language') or '').split('-')[0]
    written = {key: track for key, tracks in (info.get('subtitles') or {}).items() if key != 'live_chat' and (track := usable(tracks))}
    spoken = {key: track for key, tracks in (info.get('automatic_captions') or {}).items() if (track := usable(tracks))}
    originals = [key for key in spoken if key.endswith('-orig')]
    original = next((key for key in originals if key.split('-')[0] == language), originals[0] if originals and not language else None)
    language = language or (original or '').split('-')[0]
    in_language = [key for key in written if language and key.split('-')[0] == language]
    if in_language:
        return written[in_language[0]]
    if original:
        return spoken[original]
    if language in spoken:
        return spoken[language]
    return next(iter(written.values()), None) or next(iter(spoken.values()), None)


def read_json3(text):
    for event in json.loads(text).get('events') or []:
        line = ''.join(segment.get('utf8') or '' for segment in event.get('segs') or [])
        yield (event.get('tStartMs') or 0) / 1000, line


def read_timed_text(text):
    start, lines = None, []
    for line in [*text.replace('\r\n', '\n').split('\n'), '']:
        match = TIME_RE.match(line.strip())
        if match:
            hours, minutes, seconds, thousandths = (int(value or 0) for value in match.groups())
            start, lines = hours * 3600 + minutes * 60 + seconds + thousandths / 1000, []
        elif start is not None and line.strip():
            lines.append(html.unescape(TAG_RE.sub('', line)))
        elif start is not None:
            for item in lines:
                yield start, item
            start, lines = None, []


def read_cues(text, ext):
    cues, last = [], None
    for start, line in (read_json3 if ext == 'json3' else read_timed_text)(text):
        line = ' '.join(line.split())
        if not line or line == last:
            continue
        last = line
        if cues and start - cues[-1][0] < CUE_SECONDS:
            cues[-1][1] += f' {line}'
        else:
            cues.append([round(start, 1), line])
    return cues


def paragraphs(cues):
    parts, current, start = [], [], 0
    for at, line in cues:
        long_enough = at - start >= PARAGRAPH_SECONDS or (at - start >= SENTENCE_SECONDS and current and current[-1].endswith(SENTENCE_END))
        if current and long_enough:
            parts.append(' '.join(current))
            current = []
        if not current:
            start = at
        current.append(line)
    return parts + ([' '.join(current)] if current else [])


def escaped(text):
    text = re.sub(r'([\\`*_\[\]#])', r'\\\1', html.escape(text, quote=False))
    return re.sub(r'^(\d*)([.)+-])', r'\1\\\2', text)


def as_markdown(title, cues, chapters):
    starts = sorted((chapter.get('start_time') or 0, ' '.join(str(chapter.get('title') or '').split())) for chapter in chapters or [])
    cues = [(at, escaped(line)) for at, line in cues]
    blocks = [f'# {escaped(title)}']
    if len(starts) < 2:
        return '\n\n'.join(blocks + paragraphs(cues))
    for index, (start, name) in enumerate(starts):
        begin = 0 if index == 0 else start
        end = starts[index + 1][0] if index + 1 < len(starts) else float('inf')
        found = paragraphs([cue for cue in cues if begin <= cue[0] < end])
        if found:
            blocks += [f'## {escaped(title if not name or name.startswith(UNTITLED) else name)}', *found]
    return '\n\n'.join(blocks)
