import argparse
import json
import re
import shutil
import tempfile
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import numpy

from app.services import clean_voice, ffmpeg
from app.services.sound_models import clean_model
from app.services.speech import SpeechService, speech_models
from app.services.steps import Item
from app.services.steps.core import Context

RATE = 48000
SOUNDS = ('.wav', '.mp3', '.flac', '.m4a', '.ogg')
CONDITIONS = {'clean': None, 'noise 15 dB': (15, 0), 'noise 5 dB': (5, 0), 'back row': (5, 0.8)}


def words(text):
    plain = unicodedata.normalize('NFC', text).lower()
    return re.findall(r'\w+', plain)


def mistakes(expected, found):
    row = list(range(len(found) + 1))
    for at, word in enumerate(expected, 1):
        above, row[0] = row[0], at
        for place, other in enumerate(found, 1):
            above, row[place] = row[place], min(row[place] + 1, row[place - 1] + 1, above + (word != other))
    return row[-1]


def convolved(sound, room):
    size = 1 << (len(sound) + len(room)).bit_length()
    return numpy.fft.irfft(numpy.fft.rfft(sound, size) * numpy.fft.rfft(room, size), size)[:len(sound)]


def spoiled(sound, noise, echo):
    chance = numpy.random.default_rng(7)
    if echo:
        time_line = numpy.arange(int(RATE * echo)) / RATE
        room = chance.standard_normal(len(time_line)) * 10 ** (-3 * time_line / echo) * 0.06
        room[0] = 1
        sound = convolved(sound, room)
    low = numpy.fft.rfft(chance.standard_normal(len(sound)))
    pitch = numpy.maximum(numpy.fft.rfftfreq(len(sound), 1 / RATE), 50)
    hiss = numpy.fft.irfft(low / numpy.sqrt(pitch), len(sound))
    hiss *= numpy.sqrt(numpy.mean(sound ** 2) / numpy.mean(hiss ** 2)) * 10 ** (-noise / 20)
    mixed = sound + hiss
    return mixed * min(1, 0.9 / max(numpy.abs(mixed).max(), 1e-9))


def prepare(source, target, condition, folder):
    raw = Path(folder, 'source.raw')
    ffmpeg.run(['-i', str(source), '-ac', '1', '-ar', str(RATE), '-f', 's16le', str(raw)])
    sound = numpy.fromfile(raw, '<i2') / 32768
    if condition:
        sound = spoiled(sound, *condition)
    (numpy.clip(sound, -1, 1) * 32767).round().astype('<i2').tofile(raw)
    ffmpeg.run(['-f', 's16le', '-ar', str(RATE), '-ac', '1', '-i', str(raw), str(target)])


def cleaned(path, strength, folder):
    work = Path(folder, strength)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    context = Context(str(work))
    return clean_voice.clean_voice(Item(str(path), path.name), {'strength': strength}, context).path


def heard(path, language):
    return ' '.join(cue['text'] for cue in SpeechService().transcribe(str(path), language)['cues'])


def main():
    parser = argparse.ArgumentParser(description='Compares mistakes of transcription before and after cleaning the voice.')
    parser.add_argument('samples', help='folder with recordings and a text file of the same name next to each')
    parser.add_argument('--data', required=True, help='data folder with the speech model')
    parser.add_argument('--clean-data', help='data folder with the model that cleans the voice, when it is another one')
    parser.add_argument('--language', default='auto')
    parser.add_argument('--conditions', nargs='*', choices=CONDITIONS, default=list(CONDITIONS))
    parser.add_argument('--strengths', nargs='*', choices=clean_voice.LIMITS, default=list(clean_voice.LIMITS))
    parser.add_argument('--save')
    options = parser.parse_args()
    for models, data in ((speech_models, options.data), (clean_model, options.clean_data or options.data)):
        models.init_app(SimpleNamespace(config={'DATA_FOLDER': data}))
    pairs = [(path, path.with_suffix('.txt')) for path in sorted(Path(options.samples).iterdir()) if path.suffix.lower() in SOUNDS and path.with_suffix('.txt').is_file()]
    if not pairs:
        parser.error('no recordings with a text next to them')
    results, sides = [], ['before', *options.strengths]
    with tempfile.TemporaryDirectory() as folder:
        for source, text in pairs:
            expected = words(text.read_text(encoding='utf-8'))
            for condition in options.conditions:
                started, spoiled_sound = time.perf_counter(), Path(folder, 'recording.wav')
                prepare(source, spoiled_sound, CONDITIONS[condition], folder)
                wrong = {}
                for side in sides:
                    path = spoiled_sound if side == 'before' else cleaned(spoiled_sound, side, folder)
                    wrong[side] = mistakes(expected, words(heard(path, options.language)))
                results.append({'name': source.stem, 'condition': condition, 'words': len(expected), 'wrong': wrong})
                print(f'{source.stem:16}{condition:14}{len(expected):5} words  ' + '  '.join(f'{side} {count}' for side, count in wrong.items()) + f'  ({time.perf_counter() - started:.1f} s)', flush=True)
    print('\nword mistakes in percent')
    print(f'{"":14}' + ''.join(f'{side:>10}' for side in sides))
    for condition in options.conditions:
        group = [result for result in results if result['condition'] == condition]
        total = sum(result['words'] for result in group)
        print(f'{condition:14}' + ''.join(f'{sum(result["wrong"][side] for result in group) * 100 / max(1, total):10.1f}' for side in sides))
    if options.save:
        Path(options.save).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
