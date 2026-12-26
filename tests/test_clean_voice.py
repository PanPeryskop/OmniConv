import hashlib
import io
import subprocess
import tempfile
import tracemalloc
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy

from app.services import clean_voice, ffmpeg
from app.services.sound_models import SOUND_PACKS
from app.services.steps import Item, checked_steps, expected_types, run_steps
from app.services.steps.core import Context, StepsStopped
from app.services.worker import WorkerFailed
from app.utils.disk import DiskFullError
from app.workers import clean as worker
from tests import other_browser
from tests.test_steps import StepsCase

RATE = worker.RATE
LATE = 2000


class FakeCleaner:
    share = 0.0

    def __init__(self, _model):
        self.kept = numpy.zeros(0, numpy.float32)

    def run(self, sound):
        self.kept = numpy.concatenate([self.kept, sound])
        ready, self.kept = self.kept[:-LATE], self.kept[-LATE:]
        return ready * self.share

    def flush(self):
        return self.kept * self.share


def speech(seconds, rate=RATE, noise=0.02):
    time = numpy.arange(int(seconds * rate)) / rate
    words = numpy.sin(2 * numpy.pi * 220 * time) * (numpy.sin(2 * numpy.pi * 1.5 * time) > -0.3) * 0.2
    return (words + noise * numpy.random.default_rng(1).standard_normal(len(time))).astype(numpy.float32)


def pcm(sound):
    return (numpy.clip(sound, -1, 1) * 32767).round().astype('<i2').tobytes()


def decoded(path, *options):
    command = [ffmpeg.ffmpeg_path(), '-v', 'error', '-i', str(path), *options, '-f', 's16le', '-']
    return numpy.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout, '<i2')


def picture(path):
    command = [ffmpeg.ffmpeg_path(), '-v', 'error', '-i', str(path), '-map', '0:v:0', '-c', 'copy', '-f', 'framemd5', '-']
    lines = subprocess.run(command, capture_output=True, check=True, text=True).stdout.splitlines()
    return [line.split(',')[1:] for line in lines if not line.startswith('#')]


class WorkerCase(StepsCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(worker, 'Cleaner', FakeCleaner))
        self.enterContext(mock.patch.object(worker, 'speech_parts', lambda path: [(0.0, Path(path).stat().st_size / 2 / worker.VOICE_RATE)]))
        self.enterContext(mock.patch.object(SOUND_PACKS['clean'], 'file', return_value='x'))
        self.enterContext(mock.patch.object(Context, 'worker', lambda _context, _script, task, on_share=None: self.ask(task)))
        self.asked = []

    def ask(self, task):
        found = {}
        self.asked.append(task)
        with mock.patch.object(worker, 'send', lambda event, **values: found.update(values)), redirect_stdout(io.StringIO()):
            worker.TASKS[task['task']](task)
        return found

    def sound(self, name, seconds=8, rate=RATE, channels=1, sound=None, options=()):
        raw, path = self.folder / 'source.raw', self.folder / name
        sound = speech(seconds, rate) if sound is None else sound
        raw.write_bytes(pcm(numpy.repeat(sound[:, None], channels, axis=1)))
        ffmpeg.run(['-f', 's16le', '-ar', str(rate), '-ac', str(channels), '-i', str(raw), *options, str(path)])
        return path

    def cleaned(self, path, **options):
        context = self.context()
        made = run_steps(checked_steps([{'id': 'clean', 'options': options}]), [Item(str(path), path.name)], context)[0]
        return made, context


class WorkerTest(WorkerCase):
    def test_parts_done_at_once_give_the_same_sound_as_one_part(self):
        sound = speech(20)
        source, one, many = (self.folder / name for name in ('a.raw', 'one.raw', 'many.raw'))
        source.write_bytes(pcm(sound))
        task = {'task': 'clean', 'audio': str(source), 'channels': 1, 'model': 'x', 'limit': 12, 'weights': [1.0], 'parts': [[0, 20]]}
        with mock.patch.object(FakeCleaner, 'share', 1.0):
            self.ask({**task, 'output': str(one)})
            with mock.patch.object(worker, 'SHORTEST_PART', RATE * 3), mock.patch.object(worker, 'LEAD', RATE), mock.patch.object(worker, 'threads', return_value=4):
                self.ask({**task, 'output': str(many)})
        first, second = (numpy.fromfile(path, '<i2').astype(int) for path in (one, many))
        self.assertEqual((len(first), len(second)), (len(sound), len(sound)))
        self.assertLessEqual(numpy.abs(first - numpy.frombuffer(pcm(sound), '<i2')).max(), 2)
        self.assertLessEqual(numpy.abs(first - second).max(), 2)

    def test_the_strength_limits_how_much_is_taken_away(self):
        source, made = self.folder / 'a.raw', self.folder / 'b.raw'
        source.write_bytes(pcm(speech(5)))
        for limit in clean_voice.LIMITS.values():
            self.ask({'task': 'clean', 'audio': str(source), 'channels': 1, 'model': 'x', 'limit': limit, 'weights': [1.0], 'parts': [], 'output': str(made)})
            before, after = (numpy.sqrt(numpy.mean(numpy.fromfile(path, '<i2').astype(float) ** 2)) for path in (source, made))
            self.assertAlmostEqual(20 * numpy.log10(before / after), limit, delta=0.2)

    def test_both_channels_stay_and_opposite_ones_do_not_cancel(self):
        source, made = self.folder / 'a.raw', self.folder / 'b.raw'
        sound = speech(5)
        source.write_bytes(pcm(numpy.stack([sound * 0.5, -sound], axis=1)))
        found = self.ask({'task': 'look', 'audio': str(source), 'voice': str(self.folder / 'a.raw'), 'channels': 2, 'model': 'x'})
        self.assertEqual(found['weights'], [0, 1])
        self.ask({'task': 'clean', 'audio': str(source), 'channels': 2, 'model': 'x', 'limit': 12, 'weights': found['weights'], 'parts': [], 'output': str(made)})
        left, right = numpy.fromfile(made, '<i2').reshape(-1, 2).T.astype(int)
        self.assertLessEqual(numpy.abs(left * 2 + right).max(), 3)

    def test_speech_that_almost_disappears_is_counted(self):
        spoken = numpy.ones(1000, bool)
        before, after = numpy.ones(1000), numpy.ones(1000)
        after[:100] = 0.001
        self.assertAlmostEqual(worker.quieter_share(before, after, spoken), 0.1)
        self.assertEqual(worker.quieter_share(before, after, ~spoken), 0)


class ResultTest(WorkerCase):
    def test_the_length_stays_the_same_to_one_sample(self):
        for name, rate, channels in (('a.wav', 44100, 2), ('b.wav', 22050, 1), ('c.flac', 48000, 2), ('d.wav', 8000, 1), ('e.wav', 16000, 1)):
            with self.subTest(name=name, rate=rate):
                path = self.sound(name, 3.3337, rate, channels)
                made, _context = self.cleaned(path)
                info = ffmpeg.probe(made.path)['audio']
                self.assertEqual((len(decoded(made.path)), info['rate'], info['channels']), (len(decoded(path)), rate, channels))
                self.assertEqual(made.name, f'{path.stem}_czysty_glos{path.suffix}')

    def test_the_sound_does_not_move(self):
        path = self.sound('a.mp3', 6, options=['-metadata', 'title=Wykład'])
        made, _context = self.cleaned(path)
        before, after = (decoded(file, '-ar', str(RATE), '-ac', '1').astype(float) for file in (path, made.path))
        size = 1 << 20
        match = numpy.fft.irfft(numpy.fft.rfft(after, size) * numpy.conj(numpy.fft.rfft(before, size)), size)
        self.assertEqual(int(numpy.argmax(match)), 0)
        self.assertEqual(len(before), len(after))

    def test_a_film_gets_new_sound_and_the_same_picture(self):
        sound = self.sound('a.wav', 6)
        extras = {'mp4': ['-c:v', 'libx264', '-c:a', 'aac'], 'mkv': ['-c:v', 'libx264', '-c:a', 'flac'], 'webm': ['-c:v', 'libvpx', '-c:a', 'libopus'], 'avi': ['-c:v', 'mpeg4', '-c:a', 'libmp3lame'], 'mov': ['-c:v', 'libx264', '-c:a', 'pcm_s16le'], 'wmv': ['-c:v', 'wmv2', '-c:a', 'wmav2'], 'mpg': ['-c:v', 'mpeg2video', '-c:a', 'mp2'], 'ts': ['-c:v', 'libx264', '-c:a', 'aac']}
        for extension, codecs in extras.items():
            with self.subTest(extension=extension):
                path = self.folder / f'film.{extension}'
                ffmpeg.run(['-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=6', '-i', str(sound), *codecs, '-pix_fmt', 'yuv420p', str(path)])
                made, _context = self.cleaned(path)
                self.assertEqual(made.name, f'film_czysty_glos.{extension}')
                self.assertEqual([row[-1] for row in picture(made.path)], [row[-1] for row in picture(path)])
                before, after = ffmpeg.probe(path), ffmpeg.probe(made.path)
                self.assertAlmostEqual(after['duration'], before['duration'], delta=0.15)
                self.assertNotEqual(hashlib.md5(decoded(path).tobytes()).digest(), hashlib.md5(decoded(made.path).tobytes()).digest())

    def test_other_sound_tracks_and_subtitles_stay(self):
        text, path = self.folder / 'a.srt', self.folder / 'film.mkv'
        text.write_text('1\n00:00:00,000 --> 00:00:02,000\nTak\n', encoding='utf-8')
        sound = self.sound('a.wav', 4)
        ffmpeg.run(['-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=4', '-i', str(sound), '-i', str(sound), '-i', str(text), '-map', '0', '-map', '1', '-map', '2', '-map', '3', '-c:v', 'libx264', '-c:a:0', 'aac', '-c:a:1', 'flac', str(path)])
        made, _context = self.cleaned(path)
        info = ffmpeg.probe(made.path)
        self.assertEqual(([track['codec'] for track in info['audios']], len(info['subtitles'])), (['aac', 'flac'], 1))

    def test_a_quiet_recording_becomes_louder_without_clipping(self):
        path = self.sound('quiet.wav', sound=speech(8) * 0.05)
        with mock.patch.object(FakeCleaner, 'share', 1.0):
            made, _context = self.cleaned(path)
        before, after = decoded(path).astype(float), decoded(made.path).astype(float)
        self.assertGreater(20 * numpy.log10(after.std() / before.std()), 15)
        self.assertLess(numpy.abs(after).max(), 32767 * 0.9)

    def test_a_clear_recording_is_left_as_it_is_and_this_is_told(self):
        path = self.sound('clear.wav', sound=speech(8, noise=0.0001) * 0.9)
        with mock.patch.object(FakeCleaner, 'share', 1.0):
            made, context = self.cleaned(path)
        self.assertEqual(Path(made.path).read_bytes(), path.read_bytes())
        self.assertEqual([note['code'] for note in context.notes], ['note_clean_already'])
        self.assertEqual([task['task'] for task in self.asked], ['look'])

    def test_a_clear_but_quiet_recording_only_gets_louder(self):
        path = self.sound('clear.wav', sound=speech(8, noise=0.0001) * 0.1)
        with mock.patch.object(FakeCleaner, 'share', 1.0):
            made, context = self.cleaned(path)
        self.assertEqual([note['code'] for note in context.notes], ['note_clean_louder'])
        self.assertGreater(decoded(made.path).std(), decoded(path).std() * 3)

    def test_lost_speech_is_told(self):
        path = self.sound('a.wav')
        _made, context = self.cleaned(path)
        self.assertEqual([(note['code'], note['count']) for note in context.notes], [('note_clean_quieter', 100)])

    def test_problems_are_told(self):
        silent = self.folder / 'silent.mp4'
        ffmpeg.run(['-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=1', str(silent)])
        with self.assertRaises(WorkerFailed) as caught:
            self.cleaned(silent)
        self.assertEqual(caught.exception.code, 'err_speech_no_audio')
        path = self.sound('a.wav')
        with mock.patch.object(worker, 'speech_parts', return_value=[]), self.assertRaises(WorkerFailed) as caught:
            self.cleaned(path)
        self.assertEqual(caught.exception.code, 'err_speech_none')
        with mock.patch.object(clean_voice, 'free_bytes', return_value=1000), self.assertRaises(DiskFullError):
            self.cleaned(path)

    def test_a_stop_ends_the_work(self):
        path, context = self.sound('a.wav'), self.context()
        context.cancel()
        with self.assertRaises(StepsStopped):
            clean_voice.clean_voice(Item(str(path), 'a.wav'), {'strength': 'gentle'}, context)

    def test_the_step_knows_what_it_gives_and_needs(self):
        steps = checked_steps([{'id': 'clean', 'options': {'strength': 'other'}}, {'id': 'transcript'}])
        self.assertEqual(steps[0]['options'], {'strength': 'gentle'})
        self.assertEqual(expected_types(steps[:1], ['mp4', 'wma', 'wav'])[0], {'mp4', 'mp3', 'wav'})


class PreviewTest(WorkerCase):
    def heard(self, name, data, **options):
        with mock.patch('app.routes.api_steps.run_worker', lambda _script, task, stopped: self.ask(task)), mock.patch('app.services.abilities.require'):
            started = self.call('post', '/api/clean/preview', file_id=self.upload(name, data), **options)
            return started['job_id'], self.wait(f'/api/anki/jobs/{started["job_id"]}')

    def test_both_sides_have_the_same_place_and_length(self):
        path = self.sound('a.wav', 100, 8000)
        job_id, state = self.heard('a.wav', path.read_bytes(), strength='strong')
        found = state['result']
        self.assertEqual((found['seconds'], found['clean'], found['quieter']), (15, False, 100))
        self.assertEqual(self.asked[-1]['limit'], 20)
        sounds = [self.client.get(f'/api/clean/preview/{job_id}/{side}').data for side in ('before', 'after')]
        self.assertEqual(len(sounds[0]), len(sounds[1]))
        self.assertNotEqual(sounds[0], sounds[1])
        self.assertEqual(other_browser(self.app).get(f'/api/clean/preview/{job_id}/after').get_json()['error']['code'], 'err_file_missing')

    def test_a_clear_recording_sounds_the_same_on_both_sides(self):
        path = self.sound('clear.wav', sound=speech(8, noise=0.0001) * 0.9)
        with mock.patch.object(FakeCleaner, 'share', 1.0):
            job_id, state = self.heard('clear.wav', path.read_bytes())
        self.assertEqual((state['result']['clean'], state['result']['quieter']), (True, 0))
        before, after = (self.client.get(f'/api/clean/preview/{job_id}/{side}').data for side in ('before', 'after'))
        self.assertEqual(before, after)
        self.assertEqual([task['task'] for task in self.asked], ['look'])

    def test_a_place_with_speech_is_chosen_not_silence(self):
        sound = numpy.concatenate([numpy.zeros(8000 * 260, numpy.float32), speech(40, 8000)])
        path = self.sound('a.wav', rate=8000, sound=sound)

        def spoken(file):
            power = worker.powers(numpy.repeat(numpy.fromfile(file, '<i2').astype(numpy.float32), 3))
            return [(at / 50, (at + 1) / 50) for at in numpy.flatnonzero(power > 100)]
        with mock.patch.object(worker, 'speech_parts', spoken):
            _job, state = self.heard('a.wav', path.read_bytes())
        self.assertGreaterEqual(state['result']['start'], 255)

    def test_a_recording_without_speech_is_told(self):
        with mock.patch.object(worker, 'speech_parts', return_value=[]):
            _job, state = self.heard('a.wav', self.sound('a.wav', 5).read_bytes())
        self.assertEqual(state['error']['code'], 'err_speech_none')


class MemoryTest(unittest.TestCase):
    def test_cleaning_a_longer_recording_does_not_take_more_memory(self):
        peaks = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(worker, 'Cleaner', FakeCleaner), mock.patch.object(worker, 'send'), mock.patch.object(worker, 'threads', return_value=1):
            for minutes in (1, 6):
                path = Path(folder, f'{minutes}.raw')
                with open(path, 'wb') as handle:
                    handle.truncate(RATE * 4 * 60 * minutes)
                tracemalloc.start()
                worker.clean({'audio': str(path), 'channels': 2, 'model': 'x', 'limit': 12, 'weights': [0.5, 0.5], 'parts': [], 'output': str(Path(folder, 'made.raw'))})
                peaks.append(tracemalloc.get_traced_memory()[1])
                tracemalloc.stop()
        self.assertLess(peaks[1] - peaks[0], 5_000_000)

    def test_a_long_recording_is_read_in_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.raw'
            with open(path, 'wb') as handle:
                handle.truncate(RATE * 2 * 3600)
            sound = worker.Sound(str(path), 1)
            self.assertEqual({len(block) for block in sound.blocks()}, {RATE * 30})
            self.assertEqual(len(sound.read(sound.length - 10, 100)), 10)


if __name__ == '__main__':
    unittest.main()
