import hashlib
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from pathlib import Path

import requests

from ..utils.exceptions import ConversionError
from ..utils.remote import MIN_FREE_BYTES
from . import captions, ffmpeg

logger = logging.getLogger(__name__)

MODELS = {
    'large-v3': {
        'repo': 'Systran/faster-whisper-large-v3', 'revision': 'edaa852ec7e145841d8ffdb056a99866b5f0a478', 'size': 3087284237,
        'sha256': '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1',
    },
    'large-v3-turbo': {
        'repo': 'dropbox-dash/faster-whisper-large-v3-turbo', 'revision': '0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf', 'size': 1617884929,
        'sha256': 'e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da',
    },
}
MODEL_FILES = ('config.json', 'preprocessor_config.json', 'tokenizer.json', 'vocabulary.json', 'model.bin')
LANGUAGES = ('auto', 'pl', 'en', 'de', 'es', 'fr', 'it', 'uk', 'cs')
WORKER = Path(__file__).parents[1] / 'workers' / 'speech.py'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LARGE_MODEL_MEMORY = 7000
SAMPLE_RATE = 16000
MAX_HINT_CHARS = 450
CUE_CHARS = 84
CUE_SECONDS = 6.0
CUE_PAUSE = 0.8
SILENT = 0.5
CHUNK = 1024 * 1024
SENTENCE_END = ('.', '?', '!', '…')
INVENTED_RE = re.compile(r'amara\.org|napisy (?:stworzone|wykonane|by)|zdjęcia i montaż|subtitles by|thanks for watching|dziękuję za (?:uwagę|oglądanie)|untertitel', re.I)
TERM_RE = re.compile(r"[^\W\d_][\w'-]{4,}")


class SpeechError(ConversionError):
    code = 'err_speech_failed'


class SpeechCancelled(Exception):
    pass


def graphics_memory():
    try:
        found = subprocess.run(
            ['nvidia-smi', '--query-gpu=memory.total,memory.free', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW,
        )
        rows = [[int(value) for value in line.split(',')] for line in found.stdout.splitlines() if line.strip()]
        return max(rows, key=lambda row: row[1], default=[0, 0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return [0, 0]


class SpeechModels:
    def __init__(self):
        self.folder = None
        self.chosen = None
        self.lock = threading.Lock()

    def init_app(self, app):
        self.folder = Path(app.config['DATA_FOLDER'], 'models')
        self.chosen = None

    def name(self):
        wanted = os.environ.get('WHISPER_MODEL')
        if wanted in MODELS:
            return wanted
        if not self.chosen:
            self.chosen = 'large-v3' if graphics_memory()[0] >= LARGE_MODEL_MEMORY else 'large-v3-turbo'
        return self.chosen

    def path(self, name):
        return self.folder / f'faster-whisper-{name}'

    def has(self, name):
        model = self.path(name) / 'model.bin'
        return all((self.path(name) / file).is_file() for file in MODEL_FILES) and model.stat().st_size == MODELS[name]['size']

    def usable(self):
        name = self.name()
        return next((found for found in (name, *MODELS) if self.has(found)), None)

    def status(self):
        name = self.name()
        return {'ready': self.usable() is not None, 'model': name, 'size': MODELS[name]['size']}

    def download(self, on_progress, stopped):
        name = self.name()
        with self.lock:
            if self.has(name):
                return True
            folder, details = self.path(name), MODELS[name]
            folder.mkdir(parents=True, exist_ok=True)
            for file in MODEL_FILES:
                if (folder / file).is_file() and file != 'model.bin':
                    continue
                address = f'https://huggingface.co/{details["repo"]}/resolve/{details["revision"]}/{file}'
                if not self.fetch(address, folder / file, details if file == 'model.bin' else None, on_progress, stopped):
                    return False
        return True

    @staticmethod
    def fetch(address, target, details, on_progress, stopped):
        part = target.with_name(f'{target.name}.part')
        have = part.stat().st_size if part.is_file() else 0
        digest = hashlib.sha256()
        if details and have:
            with open(part, 'rb') as handle:
                while block := handle.read(CHUNK):
                    digest.update(block)
        if not details:
            have = 0
        if not details or have < details['size']:
            if details and shutil.disk_usage(target.parent).free < details['size'] - have + MIN_FREE_BYTES:
                raise SpeechError('Not enough free disk space for the speech model', code='err_disk_full')
            try:
                with requests.get(address, stream=True, timeout=30, headers={'Range': f'bytes={have}-'} if have else {}) as response:
                    response.raise_for_status()
                    if have and response.status_code != 206:
                        have, digest = 0, hashlib.sha256()
                    with open(part, 'ab' if have else 'wb') as handle:
                        for block in response.iter_content(CHUNK):
                            if stopped():
                                return False
                            handle.write(block)
                            digest.update(block)
                            have += len(block)
                            if details:
                                on_progress(have * 100 / details['size'])
            except requests.RequestException as error:
                raise SpeechError('The speech model could not be downloaded', code='err_speech_download') from error
        if details and digest.hexdigest() != details['sha256']:
            part.unlink(missing_ok=True)
            raise SpeechError('The downloaded speech model is damaged', code='err_speech_download')
        os.replace(part, target)
        return True


speech_models = SpeechModels()


def hint_from(texts):
    counts, shown = Counter(), {}
    for text in texts:
        for word in TERM_RE.findall(text):
            key = word.casefold()
            counts[key] += 1
            shown.setdefault(key, word)
    ranked = sorted((key for key in counts), key=lambda key: (-min(counts[key], 4) * len(key), key))
    chosen, size = [], 0
    for key in ranked:
        size += len(key) + 2
        if size > MAX_HINT_CHARS:
            break
        chosen.append(shown[key])
    return ', '.join(chosen)


def invented(segment):
    return bool(INVENTED_RE.search(segment['text'])) and (segment['silence'] > SILENT or len(segment['text']) < 60)


def cues_from(segments):
    cues = []
    for segment in segments:
        words = segment.get('words') or [[segment['start'], segment['end'], f' {segment["text"]}']]
        current = None
        for start, end, text in words:
            full = current and (
                len(current['text']) + len(text) > CUE_CHARS or end - current['start'] > CUE_SECONDS or start - current['end'] > CUE_PAUSE
                or (current['text'].endswith(SENTENCE_END) and len(current['text']) > CUE_CHARS // 3)
            )
            if not current or full:
                current = {'start': start, 'end': end, 'text': text.lstrip()}
                cues.append(current)
            else:
                current['text'] += text
                current['end'] = end
    for cue, following in zip(cues, cues[1:]):
        cue['end'] = max(cue['start'] + 0.2, min(cue['end'], following['start']))
    return [cue for cue in cues if cue['text'].strip()]


class SpeechService:
    turn = threading.Lock()

    def __init__(self, on_progress=None, stopped=None):
        self.on_progress = on_progress or (lambda **_: None)
        self.cancelled = False
        self.stopped = lambda: self.cancelled or bool(stopped and stopped())
        self.process = None

    def cancel(self):
        self.cancelled = True

    def check(self):
        if self.stopped():
            raise SpeechCancelled()

    def transcribe(self, path, language='auto', hint=''):
        name = speech_models.usable()
        if not name:
            raise SpeechError('The speech model is not downloaded yet', code='err_speech_model_missing')
        info = ffmpeg.probe(path)
        if not info['audio']:
            raise SpeechError('This file has no sound', code='err_speech_no_audio')
        with tempfile.TemporaryDirectory(prefix='omniconv_speech_', ignore_cleanup_errors=True) as folder:
            sound = os.path.join(folder, 'sound.raw')
            self.on_progress(phase='sound', progress=1)
            finished = ffmpeg.run(
                ['-i', path, '-vn', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 's16le', sound], info['duration'],
                lambda share: self.on_progress(phase='sound', progress=1 + share * 4), self.stopped,
            )
            if not finished:
                raise SpeechCancelled()
            while not self.turn.acquire(timeout=0.3):
                self.check()
                self.on_progress(phase='waiting', progress=5)
            try:
                return self.run_worker({
                    'audio': sound, 'model': str(speech_models.path(name)), 'language': None if language == 'auto' else language,
                    'hotwords': hint or None, 'device': os.environ.get('WHISPER_DEVICE', 'auto'), 'free_memory': graphics_memory()[1],
                }, os.path.getsize(sound) / 2 / SAMPLE_RATE)
            finally:
                self.turn.release()

    def run_worker(self, task, duration):
        self.on_progress(phase='loading', progress=5)
        with tempfile.TemporaryFile() as errors:
            self.process = subprocess.Popen(
                [sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                text=True, encoding='utf-8', creationflags=NO_WINDOW, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
            )
            lines = queue.Queue()
            threading.Thread(target=self.read_lines, args=(self.process, lines), daemon=True).start()
            try:
                self.process.stdin.write(json.dumps(task) + '\n')
                self.process.stdin.flush()
                return self.collect(lines, duration)
            except OSError as error:
                raise SpeechError('The speech program stopped') from error
            finally:
                if self.process.poll() is None:
                    try:
                        self.process.wait(timeout=0 if self.stopped() else 10)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait()
                errors.seek(0)
                trouble = errors.read().decode('utf-8', 'replace').strip()
                if self.process.returncode and not self.stopped():
                    logger.warning('Speech program ended with %s: %s', self.process.returncode, trouble[-1500:])

    @staticmethod
    def read_lines(process, lines):
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def collect(self, lines, duration):
        segments, language = [], None
        while True:
            self.check()
            try:
                line = lines.get(timeout=0.3)
            except queue.Empty:
                continue
            if line is None:
                raise SpeechError('The speech program stopped')
            try:
                found = json.loads(line)
            except ValueError:
                continue
            event = found.pop('event', None)
            if event == 'loaded':
                logger.info('Speech model runs on %s (%s)', found['device'], found['compute'])
                self.on_progress(phase='listening', progress=8)
            elif event == 'retry':
                logger.warning('Speech model is tried with smaller settings: %s', found['message'])
                segments = []
            elif event == 'info':
                language = found['language']
            elif event == 'segment':
                if found['text'] and not invented(found):
                    segments.append(found)
                self.on_progress(phase='listening', progress=8 + min(1, found['end'] / max(1, duration)) * 90, heard=found['end'], text=found['text'])
            elif event == 'error':
                raise SpeechError(found['message'])
            elif event == 'done':
                if not segments:
                    raise SpeechError('No speech was found', code='err_speech_none')
                return {'language': language, 'duration': round(duration, 1), 'cues': cues_from(segments)}


def compact_sound(path, target, stopped):
    if not ffmpeg.run(['-i', path, '-vn', '-ac', '1', '-c:a', 'aac', '-b:a', '64k', '-movflags', '+faststart', target], is_cancelled=stopped):
        raise SpeechCancelled()
    return target


def clock(seconds, millis=None):
    whole = int(seconds)
    text = f'{whole // 3600:02}:{whole % 3600 // 60:02}:{whole % 60:02}'
    return text if millis is None else f'{text}{millis}{int(round((seconds - whole) * 1000)) % 1000:03}'


def short_clock(seconds):
    whole = int(seconds)
    return f'{whole // 3600}:{whole % 3600 // 60:02}:{whole % 60:02}' if whole >= 3600 else f'{whole // 60}:{whole % 60:02}'


def two_lines(text):
    text = ' '.join(text.split())
    if len(text) <= CUE_CHARS // 2:
        return text
    cut = min((at for at, char in enumerate(text) if char == ' '), key=lambda at: abs(at - len(text) / 2), default=None)
    return text if cut is None else f'{text[:cut]}\n{text[cut + 1:]}'


def as_srt(cues):
    return '\n'.join(f'{number}\n{clock(cue["start"], ",")} --> {clock(cue["end"], ",")}\n{two_lines(cue["text"])}\n' for number, cue in enumerate(cues, 1))


def as_vtt(cues):
    return 'WEBVTT\n\n' + '\n'.join(f'{clock(cue["start"], ".")} --> {clock(cue["end"], ".")}\n{two_lines(cue["text"])}\n' for cue in cues)


def paragraphs(cues):
    blocks, current = [], None
    for cue in cues:
        long_enough = current and (
            cue['start'] - current['start'] >= captions.PARAGRAPH_SECONDS
            or (cue['start'] - current['start'] >= captions.SENTENCE_SECONDS and current['text'].endswith(SENTENCE_END))
        )
        if not current or long_enough:
            current = {'start': cue['start'], 'end': cue['end'], 'text': cue['text'].strip()}
            blocks.append(current)
        else:
            current['text'] += f' {cue["text"].strip()}'
            current['end'] = cue['end']
    return blocks


def as_text(cues):
    return '\n\n'.join(block['text'] for block in paragraphs(cues)) + '\n'


def as_markdown(title, cues):
    blocks = [f'**{short_clock(block["start"])}** {captions.escaped(block["text"])}' for block in paragraphs(cues)]
    return '\n\n'.join([f'# {captions.escaped(title)}', *blocks]) + '\n'

