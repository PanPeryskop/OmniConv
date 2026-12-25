import errno
import io
import sqlite3
import time
import unittest
from unittest import mock

from app.routes.api_common import conversion_jobs
from app.services.ffmpeg import FFmpegError
from app.services.speech import SpeechError
from app.utils.exceptions import CodedError, ConversionError, error_code_of
from tests.test_anki import FACTS, pdf_bytes, png_bytes
from tests.test_steps import StepsCase


def full_disk():
    return OSError(errno.ENOSPC, 'No space left on device')


def wrapped(cause, error):
    try:
        try:
            raise cause
        except type(cause):
            raise error
    except type(error) as found:
        return found


class ReasonTest(unittest.TestCase):
    def test_the_real_reason_is_found(self):
        database = sqlite3.OperationalError('database or disk is full')
        cases = [
            (full_disk(), 'err_disk_full'),
            (database, 'err_disk_full'),
            (OSError('Not enough free disk space'), 'err_disk_full'),
            (FFmpegError('Error writing trailer: No space left on device'), 'err_disk_full'),
            (wrapped(full_disk(), ConversionError('Image conversion failed')), 'err_disk_full'),
            (MemoryError(), 'err_memory'),
            (FFmpegError('Cannot allocate memory'), 'err_memory'),
            (RuntimeError('Unable to allocate 3.1 GiB for an array'), 'err_memory'),
            (SpeechError('RuntimeError: CUDA failed with error out of memory'), 'err_graphics_memory'),
            (SpeechError('MemoryError: '), 'err_memory'),
            (SpeechError('No speech was found', code='err_speech_none'), 'err_speech_none'),
            (SpeechError('The speech program stopped'), 'err_speech_failed'),
            (wrapped(MemoryError(), CodedError('err_cancelled')), 'err_cancelled'),
            (FileNotFoundError(errno.ENOENT, 'No such file', 'a.pdf'), 'err_other'),
            (ValueError('odd'), 'err_other'),
        ]
        for error, wanted in cases:
            with self.subTest(repr(error)):
                self.assertEqual(error_code_of(error, 'err_other'), wanted)

    def test_a_missing_program_is_named(self):
        from app.services import ffmpeg
        ffmpeg.ffmpeg_path.cache_clear()
        self.addCleanup(ffmpeg.ffmpeg_path.cache_clear)
        with mock.patch('shutil.which', return_value=None), mock.patch.dict('sys.modules', imageio_ffmpeg=None), self.assertRaises(FFmpegError) as failed:
            ffmpeg.ffmpeg_path()
        self.assertEqual(error_code_of(failed.exception, 'err_other'), 'err_ffmpeg_missing')


class JobReasonTest(StepsCase):
    def failed_job(self, url, target, error, **data):
        with mock.patch(target, side_effect=error):
            job_id = self.call('post', url, **data)['job_id']
            end = time.time() + 10
            while time.time() < end:
                listed = next(job for job in self.client.get('/api/jobs').get_json()['data']['jobs'] if job['id'] == job_id)
                if listed['status'] != 'running':
                    break
                time.sleep(0.05)
        return listed, conversion_jobs[job_id]

    def test_every_kind_of_work_tells_the_reason(self):
        picture, paper = self.upload('a.png', png_bytes('a')), self.upload('a.pdf', pdf_bytes(FACTS))
        kinds = {
            'steps': ('/api/steps/run', 'app.services.step_jobs.engine.run_steps', {'steps': [{'id': 'compress'}], 'file_ids': [paper]}),
            'convert': ('/api/convert', 'app.services.image.ImageConverter.convert', {'file_id': picture, 'output_format': 'jpg'}),
            'compress': ('/api/compress', 'app.services.compressor.ImageCompressor.compress', {'file_id': picture, 'target_size_mb': 0.01}),
            'pdf': ('/api/pdf/process', 'app.services.pdf_tools.PdfTools.run', {'tool': 'metadata', 'file_id': paper, 'options': {}}),
        }
        for kind, (url, target, data) in kinds.items():
            for error, code in ((full_disk(), 'err_disk_full'), (MemoryError(), 'err_memory')):
                with self.subTest(kind=kind, code=code):
                    listed, job = self.failed_job(url, target, error, **data)
                    self.assertEqual((listed['status'], listed['error_code'], job['error_code']), ('failed', code, code))
                    self.assertNotEqual(job['error'], 'Cancelled')

    def test_an_upload_without_space_says_so(self):
        for url, name in (('/api/upload', 'a.png'), ('/api/upload-archive', 'a.zip')):
            with self.subTest(url), mock.patch('app.routes.api_convert.save_uploaded_file', side_effect=full_disk()):
                response = self.client.post(url, data={'file': (io.BytesIO(b'x'), name)}, content_type='multipart/form-data')
                self.assertEqual(response.get_json()['error']['code'], 'err_disk_full')


def place(free):
    return mock.patch('shutil.disk_usage', return_value=mock.Mock(free=free))


GIGABYTE = 1024 ** 3


class RoomTest(StepsCase):
    def test_a_large_upload_is_refused_before_it_is_received(self):
        body = b'x' * 2 * 1024 ** 2
        for url, free in (('/api/upload', GIGABYTE), ('/api/upload-archive', GIGABYTE), ('/api/anki/sources', 1024 ** 2)):
            with self.subTest(url), place(free), mock.patch('werkzeug.formparser.MultiPartParser.parse', side_effect=AssertionError('The file was stored')):
                response = self.client.post(url, data=body, content_type='multipart/form-data; boundary=a')
                self.assertEqual((response.status_code, response.get_json()['error']['code']), (507, 'err_disk_full'))

    def test_uploads_that_fit_are_received(self):
        picture = png_bytes('a')
        with place(GIGABYTE + 3 * len(picture)):
            self.upload('a.png', picture)
        with place(100 * 1024 ** 2):
            response = self.client.post('/api/anki/sources', data={'file': (io.BytesIO(b'Text ' * 400_000), 'a.txt')}, content_type='multipart/form-data')
            self.assertNotEqual(response.get_json().get('error', {}) and response.get_json()['error'].get('code'), 'err_disk_full')

    def test_work_that_cannot_fit_does_not_begin(self):
        picture, paper = self.upload('a.png', png_bytes('a')), self.upload('a.pdf', pdf_bytes(FACTS))
        calls = {
            '/api/convert': ('app.services.image.ImageConverter.convert', {'file_id': picture, 'output_format': 'jpg'}),
            '/api/compress': ('app.services.compressor.ImageCompressor.compress', {'file_id': picture, 'target_size_mb': 0.01}),
            '/api/steps/run': ('app.services.step_jobs.engine.run_steps', {'steps': [{'id': 'compress'}], 'file_ids': [paper]}),
        }
        for url, (target, data) in calls.items():
            with self.subTest(url), place(10), mock.patch(target) as work:
                job_id = self.call('post', url, **data)['job_id']
                state = self.client.get(f'/api/status/{job_id}').get_json()['data']
                end = time.time() + 10
                while state['status'] not in ('failed', 'completed') and time.time() < end:
                    time.sleep(0.05)
                    state = self.client.get(f'/api/status/{job_id}').get_json()['data']
                self.assertEqual((state['status'], state['error_code']), ('failed', 'err_disk_full'))
                work.assert_not_called()

    def test_a_job_that_cannot_be_copied_names_the_disk(self):
        paper = self.upload('a.pdf', pdf_bytes(FACTS))
        with mock.patch('app.services.step_jobs.keep_copy', side_effect=full_disk()):
            for url, data in (('/api/steps/run', {'steps': [{'id': 'compress'}], 'file_ids': [paper]}), ('/api/convert', {'file_id': paper, 'output_format': 'docx', 'tonight': True})):
                self.assertEqual(self.call('post', url, 507, **data)['code'], 'err_disk_full')


if __name__ == '__main__':
    unittest.main()
