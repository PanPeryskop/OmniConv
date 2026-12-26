import math
import os
import shutil
from pathlib import Path

from ..utils.disk import DiskFullError, free_bytes
from . import ffmpeg
from .silence import KEPT_SOUND, VOICE_RATE
from .sound_models import clean_model
from .worker import WorkerFailed

WORKER = Path(__file__).parents[1] / 'workers' / 'clean.py'
RATE = 48000
LIMITS = {'gentle': 12, 'strong': 20}
CLEAN_NOISE = 25
CLEAN_CHANGE = -12
TARGET_LEVEL = -20
MOST_LOUDER = 20
MOST_QUIETER = -6
LITTLE_LOUDER = 3
PEAK = 0.89
TOLD_SHARE = 0.1
PREVIEW_SECONDS = 15
PREVIEW_WINDOW = 60
PREVIEW_PLACES = (0.3, 0.5, 0.7, 0.1, 0.9, 0)
ENOUGH_SPEECH = 9
AAC = ['-c:a:0', 'aac', '-b:a:0', '160k']
FILM_SOUND = {
    'webm': ['-c:a:0', 'libopus', '-b:a:0', '128k'], 'avi': ['-c:a:0', 'libmp3lame', '-b:a:0', '192k'], 'wmv': ['-c:a:0', 'wmav2', '-b:a:0', '192k'],
    **dict.fromkeys(('mpeg', 'mpg', 'vob'), ['-c:a:0', 'mp2', '-b:a:0', '256k']),
}


class Recording:
    def __init__(self, path, folder):
        info = ffmpeg.probe(path)
        if not info['audio']:
            raise WorkerFailed('This file has no sound', code='err_speech_no_audio')
        self.path, self.info = path, info
        self.channels = 1 if info['audio']['channels'] == 1 else 2
        self.rate = min(RATE, info['audio']['rate'] or RATE)
        self.sound, self.voice, self.made = (os.path.join(folder, name) for name in ('sound.raw', 'voice.raw', 'clean.raw'))
        free = free_bytes(folder)
        if free is not None and free < info['duration'] * (RATE * self.channels * 4 + VOICE_RATE * 2):
            raise DiskFullError()

    def decode(self, on_share, stopped, start=None, seconds=0):
        cut = [] if start is None else ['-ss', str(start), '-t', str(seconds)]
        steady = 'aresample=async=1:first_pts=0'
        return ffmpeg.run([
            *cut, '-i', self.path,
            '-map', '0:a:0', '-af', steady, '-ac', str(self.channels), '-ar', str(RATE), '-f', 's16le', self.sound,
            '-map', '0:a:0', '-af', steady, '-ac', '1', '-ar', str(VOICE_RATE), '-f', 's16le', self.voice,
        ], seconds or self.info['duration'], on_share, stopped)

    def task(self, name, **details):
        return {'task': name, 'audio': self.sound, 'channels': self.channels, 'model': clean_model.file('model.onnx'), **details}

    def raw(self, path):
        return ['-f', 's16le', '-ar', str(RATE), '-ac', str(self.channels), '-i', path]

    def samples(self):
        return os.path.getsize(self.sound) // (2 * self.channels)


def is_clean(found):
    return found['level'] - found['floor'] >= CLEAN_NOISE and found['removed'] <= CLEAN_CHANGE


def louder_by(level):
    change = max(MOST_QUIETER, min(MOST_LOUDER, TARGET_LEVEL - level))
    return round(change, 2) if abs(change) >= LITTLE_LOUDER else 0


def evened(change):
    return f'volume={change}dB,alimiter=limit={PEAK}:level=false:latency=true'


def sound_type(extension):
    return extension if extension in KEPT_SOUND else 'mp3'


def result_type(extension, film):
    return extension if film else sound_type(extension)


def finish(recording, source, change, made, on_share, stopped):
    film, extension = recording.info['video'], made.extension
    if film:
        filters = f'{evened(change)},aresample={RATE}'
        others = [value for number in range(1, len(recording.info['audios'])) for value in ('-map', f'0:a:{number}')]
        arguments = [
            '-i', recording.path, *recording.raw(source), '-map', '0:v', '-map', '1:a:0', *others, '-map', '0:s?', '-map_metadata', '0', '-map_chapters', '0',
            '-c', 'copy', *FILM_SOUND.get(extension, AAC), '-filter:a:0', filters, *(['-movflags', '+faststart'] if extension in ('mp4', 'mov', 'm4v') else []), made.path,
        ]
    else:
        length = math.floor(recording.samples() * recording.rate / RATE)
        filters = f'{evened(change)},aresample={recording.rate},apad=whole_len={length},atrim=end_sample={length}'
        arguments = [
            *recording.raw(source), '-i', recording.path, '-map', '0:a:0', '-map_metadata', '1', '-map_chapters', '1', '-af', filters, '-ar', str(recording.rate),
            *KEPT_SOUND[extension], made.path,
        ]
    return ffmpeg.run(arguments, recording.info['duration'], on_share, stopped)


def clean_voice(item, options, context):
    recording = Recording(item.path, os.path.dirname(context.target('sound.raw')))
    with context.part(0, 0.1) as part:
        if not recording.decode(part.report, context.stopped):
            context.check()
    found = context.worker(WORKER, recording.task('look', voice=recording.voice))
    os.remove(recording.voice)
    if not found['spoken']:
        raise WorkerFailed('No speech was found', code='err_speech_none')
    made = context.product(item, result_type(item.extension, recording.info['video']), 'clean')
    source, level = recording.sound, found['level']
    already = is_clean(found)
    if already:
        context.note('note_clean_louder' if louder_by(level) else 'note_clean_already', file=item.name)
    else:
        with context.part(0.15, 0.7) as part:
            done = context.worker(WORKER, recording.task('clean', output=recording.made, limit=LIMITS[options['strength']], weights=found['weights'], parts=found['parts']), part.report)
        source, level = recording.made, done['level']
        if done['quieter'] >= TOLD_SHARE:
            context.note('note_clean_quieter', max(1, round(done['quieter'] * 100)), file=item.name)
    context.report(0.85)
    if already and not louder_by(level) and made.extension == item.extension:
        shutil.copyfile(item.path, made.path)
        return made
    with context.part(0.85, 0.15) as part:
        if not finish(recording, source, louder_by(level), made, part.report, context.stopped):
            context.check()
    return made


def preview(path, strength, folder, targets, worker, stopped):
    recording = Recording(path, folder)
    duration = recording.info['duration']
    places = [None] if duration <= PREVIEW_WINDOW else [round((duration - PREVIEW_WINDOW) * place, 3) for place in PREVIEW_PLACES]
    best = None
    for number, place in enumerate(places):
        if not recording.decode(None, stopped, place, PREVIEW_WINDOW if place is not None else 0):
            return None
        found = worker(WORKER, recording.task('look', voice=recording.voice))
        if best is None or found['heard'] > best[1]['heard']:
            best = (place, found)
        if found['heard'] >= ENOUGH_SPEECH:
            break
    place, found = best
    if not found['spoken']:
        raise WorkerFailed('No speech was found', code='err_speech_none')
    if place != places[number] and not recording.decode(None, stopped, place, PREVIEW_WINDOW):
        return None
    begin, clean = found['start'] / RATE, is_clean(found)
    source, at, level, quieter = recording.sound, begin, found['level'], 0
    if not clean:
        task = recording.task('clean', output=recording.made, limit=LIMITS[strength], weights=found['weights'], parts=found['parts'], start=found['start'], end=found['end'])
        done = worker(WORKER, task)
        source, at, level, quieter = recording.made, 0, done['level'], done['quieter']
    seconds, change = (found['end'] - found['start']) / RATE, louder_by(level)
    after = evened(change) if change or not clean else 'anull'
    for sound, first, filters, target in ((recording.sound, begin, 'anull', targets[0]), (source, at, after, targets[1])):
        if not ffmpeg.run([*recording.raw(sound), '-ss', f'{first:.5f}', '-t', f'{seconds:.5f}', '-af', filters, '-c:a', 'pcm_s16le', target], seconds, None, stopped):
            return None
    return {'start': round((place or 0) + begin, 1), 'seconds': round(seconds, 1), 'clean': clean, 'quieter': round(quieter * 100) if quieter >= TOLD_SHARE else 0}
