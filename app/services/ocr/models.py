import gc
import importlib.util
import threading
from pathlib import Path

from ...utils.exceptions import ConversionError
from .. import model_files

HUB = 'https://huggingface.co'
LAYOUT, SPLITTER, HEAD = 'layout.onnx', 'eyes_splitter.onnx', 'head.onnx'
FILES = {
    LAYOUT: {
        'address': f'{HUB}/PaddlePaddle/PP-DocLayoutV4_onnx/resolve/beb3488e0d7f3a3610d5dc9c2277de8fbdf40d1c/inference.onnx',
        'size': 136832715, 'sha256': '47e158c877ba082674a00463e01a52aa84917f3ba5a2c77731688c85eb4b6e75',
    },
    SPLITTER: {
        'address': f'{HUB}/Torvexlabs/lynxtsr/resolve/9a985514171f39415ec3fbc7f21082254da95d97/eyes_splitter.onnx',
        'size': 43789130, 'sha256': '49fce9ac7aed286352c6590e5e3fd954039b309ada764f92d6a0c49566402198',
    },
    HEAD: {
        'address': f'{HUB}/Torvexlabs/lynxtsr/resolve/9a985514171f39415ec3fbc7f21082254da95d97/head.onnx',
        'size': 4194299, 'sha256': 'f1e88cd6255c7083ce0a49fbd0210949686a0be921984e21e5507d9b114103bb',
    },
}
THREADS = 4


class PageModelError(ConversionError):
    code = 'err_page_model_download'


class PageModels:
    def __init__(self):
        self.folder = None
        self.lock = threading.Lock()
        self.busy = threading.RLock()
        self.loaded = {}

    def init_app(self, app):
        self.folder = Path(app.config['DATA_FOLDER'], 'models', 'page-layout')

    def ready(self):
        return self.folder is not None and all((self.folder / name).is_file() for name in FILES)

    def reads_tables(self):
        return self.ready() and importlib.util.find_spec('lynxtsr') is not None

    def status(self):
        return {'ready': self.ready(), 'size': sum(part['size'] for part in FILES.values())}

    def download(self, on_progress, stopped):
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            total, done = sum(part['size'] for part in FILES.values()), 0
            for name, part in FILES.items():
                target = self.folder / name
                if not target.is_file() and not model_files.fetch(
                    part['address'], target, part, lambda have, start=done: on_progress((start + have) * 100 / total), stopped, PageModelError,
                ):
                    return False
                done += part['size']
        return True

    def layout(self):
        import onnxruntime
        with self.busy:
            if 'layout' not in self.loaded:
                options = onnxruntime.SessionOptions()
                options.intra_op_num_threads = THREADS
                options.log_severity_level = 3
                self.loaded['layout'] = onnxruntime.InferenceSession(str(self.folder / LAYOUT), options, providers=['CPUExecutionProvider'])
            return self.loaded['layout']

    def tables(self):
        from lynxtsr import TableReader
        with self.busy:
            if 'tables' not in self.loaded:
                self.loaded['tables'] = TableReader(weights=self.folder, device='cpu', build='fp32', threads=THREADS)
            return self.loaded['tables']

    def release(self):
        with self.busy:
            if self.loaded:
                self.loaded.clear()
                gc.collect()


page_models = PageModels()
