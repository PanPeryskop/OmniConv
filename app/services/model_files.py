import hashlib
import os
import shutil
import threading
from pathlib import Path

import requests

from ..utils.exceptions import CodedError, ConversionError
from ..utils.remote import MIN_FREE_BYTES

CHUNK = 1024 * 1024


def fetch(address, target, details, on_progress, stopped, failure):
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
            raise failure('Not enough free disk space for the model', code='err_disk_full')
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
                            on_progress(have)
        except requests.RequestException as error:
            raise failure('The model could not be downloaded') from error
    if details and digest.hexdigest() != details['sha256']:
        part.unlink(missing_ok=True)
        raise failure('The downloaded model is damaged')
    os.replace(part, target)
    return True


class ModelPack:
    failure = ConversionError

    def __init__(self, folder_name):
        self.folder_name = folder_name
        self.folder = None
        self.lock = threading.Lock()

    @property
    def parts(self):
        return ()

    def init_app(self, app):
        self.folder = Path(app.config['DATA_FOLDER'], 'models', self.folder_name)

    def ready(self):
        return self.folder is not None and all((self.folder / part['file']).is_file() for part in self.parts)

    def status(self):
        return {'ready': self.ready(), 'size': sum(part['size'] for part in self.parts)}

    def download(self, on_progress, stopped):
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            total, done = sum(part['size'] for part in self.parts), 0
            for part in self.parts:
                if not self.fetch(part, lambda have, start=done: on_progress((start + have) * 100 / total), stopped):
                    return False
                done += part['size']
            self.finish()
        return True

    def fetch(self, part, on_bytes, stopped):
        target = self.folder / part['file']
        return target.is_file() or fetch(part['address'], target, part, on_bytes, stopped, self.failure)

    def finish(self):
        return None

    def release(self):
        return None

    def remove(self):
        if not self.lock.acquire(blocking=False):
            raise CodedError('err_model_in_use', 'The model is being downloaded')
        try:
            self.release()
            old = self.folder.with_name(f'{self.folder_name}.old')
            shutil.rmtree(old, ignore_errors=True)
            if self.folder.is_dir():
                os.replace(self.folder, old)
                shutil.rmtree(old, ignore_errors=True)
        except OSError as error:
            raise CodedError('err_model_in_use', 'The model is in use') from error
        finally:
            self.lock.release()
