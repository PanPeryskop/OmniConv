import base64
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy

from ..utils.exceptions import ConversionError
from ..utils.graphics import NO_WINDOW, graphics_memory
from ..utils.processes import start_child
from . import model_files

logger = logging.getLogger(__name__)

MODELS = {
    'embed': {
        'repo': 'sdadas/mmlw-retrieval-roberta-large-v2', 'revision': '13701958e518c47b1f3f91b4d2cdd5afb3eb9331', 'size': 1739890768,
        'sha256': 'e98286108a0dc6e4fd48a8a5e17043d94b14b6cbe493b1d204a1ab65e493ed20', 'limit': 512,
    },
    'rank': {
        'repo': 'sdadas/polish-reranker-roberta-v3', 'revision': '8943df3d4ffa6b829bd80acf3a9aca17c553da4e', 'size': 1771613516,
        'sha256': '3043a8d96704ebec7dc9921ba4bc97dee6ba24b9ced9c8ca9813b79e8ec2b535', 'limit': 1024,
    },
}
WEIGHTS = 'model.safetensors'
SOURCE_FILES = ('config.json', 'tokenizer.json', WEIGHTS)
WORKER = Path(__file__).parents[1] / 'workers' / 'search.py'
QUERY_PREFIX = '[query]: '
IDLE_SECONDS = 600
REPLY_SECONDS = 180
MEMORY_RE = re.compile(r'memor|alloc', re.I)
GRAPHICS_PLANS = ((3600, 'float16', 8192), (2200, 'int8_float16', 4096))


class SearchModelError(ConversionError):
    code = 'err_search_model_download'
    model = None


class SearchModels:
    def __init__(self):
        self.folder = None
        self.lock = threading.RLock()
        self.download_lock = threading.Lock()
        self.halt = threading.Event()
        self.progress = None
        self.stopping = lambda: False
        self.process = None
        self.lines = None
        self.device = None
        self.used_at = 0
        self.broken = set()

    def init_app(self, app):
        self.release()
        self.broken.clear()
        self.folder = Path(app.config['DATA_FOLDER'], 'models')

    def path(self, name):
        return self.folder / f'{MODELS[name]["repo"].split("/")[1]}-ct2'

    def has(self, name):
        return name not in self.broken and (self.path(name) / 'model.bin').is_file()

    def ready(self):
        return self.folder is not None and all(self.has(name) for name in MODELS)

    def status(self):
        return {'ready': self.ready(), 'broken': bool(self.broken), 'progress': None if self.stopping() else self.progress, 'size': sum(details['size'] for name, details in MODELS.items() if not self.has(name))}

    def download(self, on_progress, stopped):
        while not self.download_lock.acquire(timeout=0.5):
            if stopped():
                self.halt.set()
                return False
            on_progress(self.progress or 0)
        try:
            self.halt.clear()
            self.stopping = lambda: stopped() or self.halt.is_set()
            return self.prepare_all(on_progress, self.stopping)
        finally:
            self.progress = None
            self.download_lock.release()

    def prepare_all(self, on_progress, stopped):
        wanted = [name for name in MODELS if not self.has(name)]
        total, done = sum(MODELS[name]['size'] for name in wanted), 0

        def report(have):
            self.progress = round((done + have) * 100 / total, 1)
            on_progress(self.progress)

        for name in wanted:
            report(0)
            if not self.prepare(name, report, stopped):
                return False
            done += MODELS[name]['size']
        return True

    def prepare(self, name, on_bytes, stopped):
        details, target = MODELS[name], self.path(name)
        source, fresh = target.with_name(f'{target.name}.source'), target.with_name(f'{target.name}.new')
        source.mkdir(parents=True, exist_ok=True)
        for file in SOURCE_FILES:
            if not (source / file).is_file():
                address = f'https://huggingface.co/{details["repo"]}/resolve/{details["revision"]}/{file}'
                if not model_files.fetch(address, source / file, details if file == WEIGHTS else None, on_bytes, stopped, SearchModelError):
                    return False
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir()
        self.convert(source, fresh)
        shutil.copyfile(source / 'tokenizer.json', fresh / 'tokenizer.json')
        shutil.rmtree(target, ignore_errors=True)
        os.replace(fresh, target)
        self.broken.discard(name)
        shutil.rmtree(source, ignore_errors=True)
        return True

    @staticmethod
    def convert(source, target):
        task = json.dumps({'task': 'convert', 'source': str(source), 'target': str(target)})
        try:
            found = subprocess.run([sys.executable, str(WORKER)], input=f'{task}\n', capture_output=True, text=True, encoding='utf-8', timeout=900, creationflags=NO_WINDOW)
        except subprocess.SubprocessError as error:
            raise SearchModelError('The search model could not be prepared') from error
        if '"done"' not in found.stdout:
            logger.warning('Search model was not prepared: %s %s', found.stdout[-500:], found.stderr[-1000:])
            raise SearchModelError('The search model could not be prepared')

    @staticmethod
    def plans():
        free = 0 if os.environ.get('SEARCH_DEVICE') == 'cpu' else graphics_memory()[1]
        return [('cuda', compute, tokens) for needed, compute, tokens in GRAPHICS_PLANS if free >= needed] + [('cpu', 'int8', 2048)]

    def start(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                return
            for device, compute, tokens in self.plans():
                self.open(device, compute, tokens)
                try:
                    self.wait_for('ready')
                    self.device, self.used_at = device, time.monotonic()
                    logger.info('Search models run on %s (%s)', device, compute)
                    return
                except SearchModelError as error:
                    logger.warning('Search models did not start on %s: %s', device, error)
                    self.release()
                    if device == 'cpu' and error.model and not MEMORY_RE.search(str(error)):
                        self.broken.add(error.model)
            raise SearchModelError('The search models did not start')

    def open(self, device, compute, tokens):
        self.process = start_child(
            [sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', creationflags=NO_WINDOW, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        self.lines = queue.Queue()
        threading.Thread(target=self.read_lines, args=(self.process, self.lines), daemon=True).start()
        self.send({
            'task': 'serve', 'device': device, 'compute': compute, 'batch_tokens': tokens,
            'models': {name: {'folder': str(self.path(name)), 'limit': details['limit']} for name, details in MODELS.items()},
        })

    @staticmethod
    def read_lines(process, lines):
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def send(self, task):
        try:
            self.process.stdin.write(json.dumps(task) + '\n')
            self.process.stdin.flush()
        except OSError as error:
            raise SearchModelError('The search program stopped') from error

    def wait_for(self, wanted):
        until = time.monotonic() + REPLY_SECONDS
        while True:
            try:
                line = self.lines.get(timeout=max(0.1, until - time.monotonic()))
            except queue.Empty:
                raise SearchModelError('The search program does not answer') from None
            if line is None:
                raise SearchModelError('The search program stopped')
            try:
                found = json.loads(line)
            except ValueError:
                continue
            if found.get('event') == wanted:
                return found
            if found.get('event') in ('error', 'failed'):
                failure = SearchModelError(found['message'])
                failure.model = found.get('model')
                raise failure

    def run(self, task):
        with self.lock:
            self.start()
            try:
                self.send(task)
                return self.wait_for('done')
            except SearchModelError:
                self.release()
                raise
            finally:
                self.used_at = time.monotonic()

    def vectors(self, texts):
        found = self.run({'kind': 'embed', 'texts': texts})
        return numpy.frombuffer(base64.b64decode(found['vectors']), numpy.float16).reshape(-1, found['size'])

    def question_vectors(self, questions):
        return self.vectors([f'{QUERY_PREFIX}{question}' for question in questions])

    def scores(self, question, texts):
        return self.run({'kind': 'rank', 'question': question, 'texts': texts})['scores'] if texts else []

    def release(self):
        with self.lock:
            process, self.process = self.process, None
            if process and process.poll() is None:
                process.kill()
                process.wait()
            for stream in (process.stdin, process.stdout) if process else ():
                try:
                    stream.close()
                except OSError:
                    pass

    def release_idle(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.process and time.monotonic() - self.used_at > IDLE_SECONDS:
                self.release()
        finally:
            self.lock.release()


search_models = SearchModels()
