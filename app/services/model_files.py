import hashlib
import os
import shutil

import requests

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
