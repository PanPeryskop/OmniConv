import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy
from PIL import Image

from app import create_app
from app.services import ffmpeg, office, office_session
from app.services.compressor import ImageCompressor
from app.services.video import GRAPHICS, VideoConverter


class AssetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()

    def get(self, path, **headers):
        response = self.client.get(path, headers=headers)
        self.addCleanup(response.close)
        return response

    def versioned(self, filename):
        with self.app.test_request_context():
            return self.app.url_for('static', filename=filename)

    def test_versioned_files_are_kept_for_long(self):
        path = self.versioned('css/styles.css')
        self.assertIn('?v=', path)
        self.assertIn('immutable', self.get(path).headers['Cache-Control'])
        self.assertNotIn('immutable', self.get('/static/css/styles.css').headers['Cache-Control'])
        self.assertNotIn('immutable', self.get('/static/css/styles.css?v=old').headers['Cache-Control'])

    def test_text_is_packed_only_when_the_browser_can_read_it(self):
        plain = self.get('/static/js/anki.js')
        for _attempt in range(2):
            packed = self.get('/static/js/anki.js', **{'Accept-Encoding': 'gzip'})
            self.assertEqual(packed.headers['Content-Encoding'], 'gzip')
            self.assertEqual(gzip.decompress(packed.data), plain.data)
            self.assertLess(len(packed.data), len(plain.data) / 2)
        self.assertNotIn('Content-Encoding', plain.headers)
        self.assertEqual(self.get('/static/js/anki.js', **{'Accept-Encoding': 'gzip', 'If-None-Match': packed.headers['ETag']}).status_code, 304)
        self.assertEqual(self.get('/pdf', **{'Accept-Encoding': 'gzip'}).headers['Content-Encoding'], 'gzip')


class PictureTriesTest(unittest.TestCase):
    def test_a_small_target_needs_few_tries(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = os.path.join(folder, 'noise.jpg'), os.path.join(folder, 'small.jpg')
            Image.fromarray(numpy.random.default_rng(1).integers(0, 255, (1200, 1600, 3), dtype=numpy.uint8)).save(source, quality=95)
            compressor = ImageCompressor()
            with mock.patch.object(ImageCompressor, '_encode', side_effect=ImageCompressor._encode) as encode:
                wanted = 0.06
                result = compressor.compress(source, target, wanted)
            size = os.path.getsize(result)
            self.assertLessEqual(size, wanted * 1024 * 1024)
            self.assertGreater(size, wanted * 1024 * 1024 * 0.5)
            self.assertLessEqual(encode.call_count, 12)


class GraphicsEncoderTest(unittest.TestCase):
    def convert(self, available, fails=False):
        commands = []

        def run(args, *_rest):
            commands.append(args)
            if fails and 'h264_nvenc' in args:
                raise ffmpeg.FFmpegError('busy')
            return True

        info = {'video': {'codec': 'h264'}, 'audios': [], 'subtitles': [], 'duration': 1}
        with mock.patch.object(ffmpeg, 'has_graphics_encoder', return_value=available), mock.patch.object(ffmpeg, 'run', run), mock.patch.object(ffmpeg, 'probe', return_value=info):
            VideoConverter().convert('in.mkv', 'out.mp4', 'mp4', {'preset': GRAPHICS})
        return ['h264_nvenc' in command for command in commands]

    def test_the_card_is_used_and_the_processor_takes_over(self):
        self.assertEqual(self.convert(True), [True])
        self.assertEqual(self.convert(True, fails=True), [True, False])
        self.assertEqual(self.convert(False), [False])


class FakeSession:
    made = []

    def __init__(self, app):
        self.app, self.used, self.alive, self.ends = app, 0, True, []
        self.replies = []
        FakeSession.made.append(self)

    def send(self, source, target, code):
        self.used += 1
        Path(target).write_bytes(b'result')

    def answer(self, _timeout, _stopped):
        return self.replies.pop(0) if self.replies else 'DONE'

    def close(self, force=False):
        self.alive = False
        self.ends.append(force)


class CloseProgramsTest(unittest.TestCase):
    def test_a_program_someone_uses_is_never_closed(self):
        with mock.patch.object(office_session, 'still_open', return_value=True), mock.patch.object(office_session, 'shown_programs', return_value={7}), \
                mock.patch.object(office_session.subprocess, 'run') as run:
            office_session.close_programs([7], 0)
            run.assert_not_called()
            office_session.close_programs([7, 8], 0)
        self.assertEqual([call.args[0] for call in run.call_args_list], [['taskkill', '/PID', '8', '/F']])


class OfficeSessionTest(unittest.TestCase):
    def setUp(self):
        FakeSession.made = []
        self.runner = office.OfficeRunner()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = os.path.join(folder.name, 'out.pdf')
        patcher = mock.patch.object(office, 'OfficeSession', FakeSession)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_word(self, app='word'):
        return self.runner.run_office(app, 'in.docx', self.target, 17, None)

    def test_one_program_serves_many_files(self):
        for _file in range(3):
            self.assertTrue(self.run_word())
        self.assertEqual(len(FakeSession.made), 1)
        self.run_word('powerpoint')
        self.assertEqual([session.app for session in FakeSession.made], ['word', 'powerpoint'])
        self.assertEqual(FakeSession.made[0].ends, [False])

    def test_a_reused_program_that_fails_is_started_again(self):
        self.run_word()
        FakeSession.made[0].replies = ['ERROR gone']
        self.assertTrue(self.run_word())
        self.assertEqual(len(FakeSession.made), 2)

    def test_a_stopped_or_silent_program_is_closed_by_force(self):
        self.run_word()
        FakeSession.made[0].replies = [None]
        self.assertFalse(self.run_word())
        self.assertEqual(FakeSession.made[0].ends, [True])
        self.run_word()
        FakeSession.made[1].replies = ['']
        with self.assertRaises(office.OfficeError) as caught:
            self.run_word()
        self.assertEqual(caught.exception.code, 'err_office_timeout')


if __name__ == '__main__':
    unittest.main()
