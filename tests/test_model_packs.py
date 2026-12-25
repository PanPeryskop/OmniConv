import hashlib
import io
import json
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.services import sound_models
from app.services.ocr import models as page_layout
from app.services.ocr.models import PageModelError, PageModels
from app.services.sound_models import PackError, SoundPack


def packed(names):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:bz2') as archive:
        for name in names:
            details = tarfile.TarInfo(f'inside/{name}')
            details.size = 5
            archive.addfile(details, io.BytesIO(b'model'))
    return data.getvalue()


class DownloadCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = SimpleNamespace(config={'DATA_FOLDER': folder.name})
        self.served, self.asked = {}, []
        case = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body, wanted = case.served[self.path], self.headers.get('Range')
                case.asked.append((self.path, wanted))
                start = int(wanted[6:-1]) if wanted else 0
                self.send_response(206 if wanted else 200)
                self.send_header('Content-Length', str(len(body) - start))
                self.end_headers()
                self.wfile.write(body[start:])

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def part(self, name, body, **details):
        self.served[f'/{name}'] = body
        return {'address': f'http://127.0.0.1:{self.server.server_port}/{name}', 'size': len(body), 'sha256': hashlib.sha256(body).hexdigest(), **details}

    def page_models(self):
        files = {'layout.onnx': self.part('layout', b'a' * 3000), 'head.onnx': self.part('head', b'b' * 1000)}
        self.enterContext(mock.patch.dict(page_layout.FILES, files, clear=True))
        models = PageModels()
        models.init_app(self.app)
        return models

    def sound_pack(self):
        parts = (self.part('pack', packed(['model.onnx', 'LICENSE']), folder='inside', keep=('model.onnx', 'LICENSE')), self.part('one', b'c' * 500, file='embedding.onnx'))
        self.enterContext(mock.patch.dict(sound_models.PACKS, {'speakers': parts}))
        pack = SoundPack('speakers')
        pack.init_app(self.app)
        return pack


class KeptBehaviourTest(DownloadCase):
    def test_page_models_are_fetched_once_into_their_folder(self):
        models, seen = self.page_models(), []
        self.assertEqual(models.status(), {'ready': False, 'size': 4000})
        self.assertTrue(models.download(seen.append, lambda: False))
        self.assertEqual(models.status(), {'ready': True, 'size': 4000})
        self.assertEqual(sorted(path.name for path in models.folder.iterdir()), ['head.onnx', 'layout.onnx'])
        self.assertEqual((models.folder.name, models.folder.parent.name), ('page-layout', 'models'))
        self.assertEqual((seen, len(self.asked)), ([75.0, 100.0], 2))
        self.assertTrue(models.download(seen.append, lambda: False))
        self.assertEqual(len(self.asked), 2)

    def test_a_stopped_download_goes_on_from_the_same_place(self):
        models = self.page_models()
        self.assertFalse(models.download(lambda _value: None, lambda: True))
        self.assertFalse(models.ready())
        (models.folder / 'layout.onnx.part').write_bytes(b'a' * 1200)
        self.assertTrue(models.download(lambda _value: None, lambda: False))
        self.assertIn(('/layout', 'bytes=1200-'), self.asked)
        self.assertEqual((models.folder / 'layout.onnx').read_bytes(), b'a' * 3000)

    def test_a_damaged_file_is_refused(self):
        models = self.page_models()
        self.served['/layout'] = b'x' * 3000
        with self.assertRaises(PageModelError) as caught:
            models.download(lambda _value: None, lambda: False)
        self.assertEqual(caught.exception.code, 'err_page_model_download')
        self.assertEqual(list(models.folder.iterdir()), [])

    def test_a_full_disk_is_told_before_the_download(self):
        for pack, failure in ((self.page_models(), PageModelError), (self.sound_pack(), PackError)):
            with self.subTest(failure=failure), mock.patch('shutil.disk_usage', return_value=mock.Mock(free=10)), self.assertRaises(failure) as caught:
                pack.download(lambda _value: None, lambda: False)
            self.assertEqual(caught.exception.code, 'err_disk_full')
        self.assertEqual(self.asked, [])

    def test_a_sound_pack_is_unpacked_and_then_marked_as_ready(self):
        pack, seen = self.sound_pack(), []
        self.assertTrue(pack.download(seen.append, lambda: False))
        self.assertEqual(sorted(path.name for path in pack.folder.iterdir()), ['LICENSE', 'embedding.onnx', 'model.onnx', 'ready'])
        self.assertEqual((pack.folder.name, round(seen[-1])), ('sound-speakers', 100))
        self.assertEqual(Path(pack.file('model.onnx')).read_bytes(), b'model')


if __name__ == '__main__':
    unittest.main()
