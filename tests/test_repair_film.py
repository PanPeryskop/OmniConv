import random
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np

from app.services import ffmpeg
from app.services.repair import repair
from app.services.repair.film.rebuild import shown_times, times_of
from app.services.repair.film.whole import seconds_of
from app.services.steps import Item, checked_steps, run_steps
from app.utils.exceptions import CodedError, error_code_of
from tests import broken_files as broken
from tests.test_steps import StepsCase

FRAME = 1024


def pictures(path):
    with av.open(str(path)) as film:
        return [(frame.time, frame.reformat(64, 48, 'gray').to_ndarray().astype(int)) for frame in film.decode(video=0)]


def heard(path):
    with av.open(str(path)) as film:
        return np.concatenate([frame.to_ndarray().mean(0) for frame in film.decode(audio=0)])


class FilmCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.folder = Path(cls.place.name)
        cls.film = broken.recording(cls.folder / 'film.mp4')
        cls.voice = broken.recording(cls.folder / 'voice.m4a', picture=False, seconds=12)

    @classmethod
    def tearDownClass(cls):
        cls.place.cleanup()

    def mend(self, data, claimed='mp4', samples=()):
        path, target = self.folder / f'broken.{claimed}', self.folder / f'mended.{claimed}'
        path.write_bytes(data)
        before = path.read_bytes()
        made, notes, changed = repair(str(path), str(target), claimed, samples=[str(sample) for sample in samples])
        self.assertEqual(path.read_bytes(), before)
        return target, {note['code']: note for note in notes}, made, changed

    def assert_code(self, code, *args, **values):
        with self.assertRaises(CodedError) as caught:
            self.mend(*args, **values)
        self.assertEqual(caught.exception.code, code)


class LostIndexTest(FilmCase):
    def assert_same(self, good, mended, least):
        first, second = pictures(good), pictures(mended)
        self.assertGreater(len(second), least)
        same = sum(np.abs(one[1] - other[1]).max() <= 2 for one, other in zip(first, second))
        self.assertGreaterEqual(same, len(second) - 1)
        self.assertLess(max(abs(one[0] - other[0]) for one, other in zip(first, second)), 0.12)

    def test_pictures_and_sound_come_back_in_time(self):
        target, notes, made, changed = self.mend(broken.interrupted(self.film), samples=[self.film])
        self.assert_same(self.film, target, 130)
        self.assertEqual((made, changed, list(notes)), ('mp4', True, ['note_film_built']))
        good, back = heard(self.film), heard(target)[1024:]
        self.assertGreater(np.corrcoef(good[48000:144000], back[48000:144000])[0, 1], 0.98)

    def test_pictures_saved_in_another_order(self):
        good = broken.recording(self.folder / 'order.mp4', order=2)
        self.assert_same(good, self.mend(broken.interrupted(good), samples=[good])[0], 130)

    def test_hevc(self):
        good = broken.recording(self.folder / 'hevc.mov', codec='libx265')
        self.assert_same(good, self.mend(broken.interrupted(good), 'mov', [good])[0], 130)

    def test_film_without_sound(self):
        good = broken.recording(self.folder / 'mute.mp4', sound=False)
        self.assert_same(good, self.mend(broken.interrupted(good), samples=[good])[0], 130)

    def test_hole_inside_is_reported(self):
        good = broken.recording(self.folder / 'large.mp4', size='1280x720', seconds=8)
        data = broken.interrupted(good)
        middle, size = len(data) // 2, len(data) // 5
        target, notes, *_ = self.mend(data[:middle] + bytes(size) + data[middle + size:], samples=[good])
        self.assertIn('note_film_built', notes)
        self.assertGreater(seconds_of(str(target)), 4)

    def test_dictaphone_with_damage_keeps_the_rest_in_place(self):
        data = broken.interrupted(self.voice, 1)
        middle = len(data) // 2
        data = data[:middle] + random.Random(3).randbytes(9000) + data[middle + 9000:]
        target, notes, made, _changed = self.mend(data, 'm4a', [self.voice])
        good, back = heard(self.voice), np.pad(heard(target)[FRAME:], (0, 2 * FRAME))
        self.assertEqual(made, 'm4a')
        self.assertGreater(np.corrcoef(good[48000:96000], back[48000:96000])[0, 1], 0.98)
        close = [np.corrcoef(good[480000:528000], back[480000 + moved:528000 + moved])[0, 1] for moved in range(-2 * FRAME, 2 * FRAME + 1, FRAME)]
        self.assertGreater(max(close), 0.98)
        self.assertIn('note_film_built', notes)

    def test_another_file_is_needed(self):
        data = broken.interrupted(self.film)
        self.assert_code('err_film_needs_sample', data)
        self.assert_code('err_film_needs_sample', broken.interrupted(self.voice), 'm4a')

    def test_file_from_another_camera_is_refused(self):
        data = broken.interrupted(self.film)
        larger = broken.recording(self.folder / 'larger.mp4', size='640x480', seconds=2)
        for sample in (larger, self.voice):
            with self.subTest(sample.name):
                self.assert_code('err_film_other_sample', data, samples=[sample])

    def test_the_right_file_is_found_among_others(self):
        target, notes, *_ = self.mend(broken.interrupted(self.film), samples=[self.voice, self.film])
        self.assertIn('note_film_built', notes)
        self.assertGreater(len(pictures(target)), 130)

    def test_junk(self):
        self.assert_code('err_repair_nothing', random.Random(1).randbytes(200_000), samples=[self.film])


class CutFilmTest(FilmCase):
    def remade(self, name, *codecs):
        path = self.folder / name
        ffmpeg.run(['-i', str(self.film), *codecs, str(path)])
        return path.read_bytes()

    def test_cut_files_open_again_and_say_how_much_is_left(self):
        cases = {'front.mp4': ('-c', 'copy', '-movflags', 'faststart'), 'film.mkv': ('-c', 'copy'), 'sound.mp3': ('-vn',)}
        for name, codecs in cases.items():
            with self.subTest(name):
                kind = name.rsplit('.', 1)[1]
                target, notes, made, changed = self.mend(broken.cut(self.remade(name, *codecs), 0.6), kind)
                self.assertEqual((made, changed, notes['note_film_part']['whole']), (kind, True, '0:06'))
                self.assertTrue(2 < seconds_of(str(target)) < 5)

    def test_cut_wav_has_the_right_length_again(self):
        target, notes, _made, changed = self.mend(broken.cut(self.remade('sound.wav', '-vn'), 0.5), 'wav')
        self.assertTrue(changed)
        self.assertIn('note_film_order', notes)
        self.assertAlmostEqual(ffmpeg.probe(str(target))['duration'], 3, delta=0.1)

    def test_good_files_are_copied_unchanged(self):
        for name, codecs in {'film.mkv': ('-c', 'copy'), 'film.avi': ('-c:v', 'mpeg4', '-c:a', 'mp3'), 'sound.wav': ('-vn',), 'sound.mp3': ('-vn',), 'film.ts': ('-c', 'copy')}.items():
            with self.subTest(name):
                data = self.remade(name, *codecs)
                target, notes, _made, changed = self.mend(data, name.rsplit('.', 1)[1])
                self.assertEqual((target.read_bytes() == data, changed, list(notes)), (True, False, ['note_repair_healthy']))

    def test_wrong_ending(self):
        _target, notes, made, _changed = self.mend(self.remade('film.mkv', '-c', 'copy'), 'mp4')
        self.assertEqual((made, notes['note_repair_type']['format']), ('mkv', 'MKV'))


class TimesTest(unittest.TestCase):
    def test_steady_film_keeps_the_rate_of_the_camera(self):
        points = [(30 * second, second + 0.02 * (second % 2)) for second in range(1, 20)]
        self.assertAlmostEqual(times_of(600, points, 30)[599], 599 / 30, places=6)

    def test_slower_pictures_follow_the_sound(self):
        points = [(30 * second, float(second)) for second in range(1, 21)] + [(600 + 15 * second, 20.0 + second) for second in range(1, 21)]
        times = times_of(900, points, 30)
        self.assertAlmostEqual(times[300], 10, delta=0.2)
        self.assertAlmostEqual(times[750], 30, delta=0.2)
        self.assertTrue((np.diff(times) > 0).all())

    def test_lost_pictures_still_get_a_place(self):
        self.assertEqual(sorted(shown_times([0, 2, 1, 5], 6)), list(range(6)))


class FilmStepTest(StepsCase):
    def test_good_film_in_the_same_batch_is_the_pattern(self):
        good = broken.recording(self.folder / 'good.mp4')
        bad = self.folder / 'bad.mp4'
        bad.write_bytes(broken.interrupted(good))
        context = self.context()
        made = run_steps(checked_steps([{'id': 'repair'}]), [Item(str(good), 'good.mp4'), Item(str(bad), 'bad.mp4')], context)
        self.assertEqual([item.name for item in made], ['bad_naprawiony.mp4'])
        self.assertEqual({note['code'] for note in context.notes}, {'note_film_sample', 'note_film_built'})
        self.assertGreater(len(pictures(made[0].path)), 130)

    def test_two_good_films_are_both_kept(self):
        good = broken.recording(self.folder / 'good.mp4', seconds=2)
        made = run_steps(checked_steps([{'id': 'repair'}]), [Item(str(good), 'a.mp4'), Item(str(good), 'b.mp4')], self.context())
        self.assertEqual(len(made), 2)

    def test_converting_a_damaged_film_says_what_is_wrong(self):
        good = broken.recording(self.folder / 'good.mp4', seconds=2)
        from app.services import AudioCompressor, AudioConverter, VideoCompressor, VideoConverter
        bad = self.folder / 'bad.mp4'
        bad.write_bytes(broken.interrupted(good))
        for work in (lambda: VideoConverter().convert(str(bad), str(self.folder / 'a.mkv'), 'mkv'), lambda: AudioConverter().convert(str(bad), str(self.folder / 'a.mp3'), 'mp3'),
                     lambda: VideoCompressor().compress(str(bad), str(self.folder / 'b.mp4'), 0.001, {}), lambda: AudioCompressor().compress(str(bad), str(self.folder / 'b.mp3'), 0.001, {})):
            with self.assertRaises(Exception) as caught:
                work()
            self.assertEqual(error_code_of(caught.exception, 'err_conversion_failed'), 'err_film_damaged')


if __name__ == '__main__':
    unittest.main()
