import contextlib
import os
import shutil
import tempfile

from flask import current_app, request

from .exceptions import ConversionError
from .remote import MIN_FREE_BYTES

SMALL_UPLOAD = 1024 ** 2
SPARE_BYTES = 50 * 1024 ** 2
RESULT_SHARE = 10
MOST_NEEDED = 100 * 1024 ** 2
DRAIN_BYTES = 1024 ** 2
ROOMY_UPLOADS = ('convert.upload_file', 'convert.upload_archive')


class DiskFullError(ConversionError, OSError):
    code = 'err_disk_full'

    def __init__(self):
        super().__init__('Not enough free disk space', 507)


def upload_fits(folder, size, spare):
    temporary = tempfile.gettempdir()
    if os.stat(folder).st_dev == os.stat(temporary).st_dev:
        return shutil.disk_usage(folder).free >= 2 * size + spare
    return shutil.disk_usage(folder).free >= size + spare and shutil.disk_usage(temporary).free >= size + SPARE_BYTES


def refuse_too_large_upload():
    size = request.content_length or 0
    if size < SMALL_UPLOAD or request.mimetype != 'multipart/form-data':
        return
    fits = True
    with contextlib.suppress(OSError):
        fits = upload_fits(str(current_app.config['UPLOAD_FOLDER']), size, MIN_FREE_BYTES if (request.endpoint or '').endswith(ROOMY_UPLOADS) else SPARE_BYTES)
    if not fits:
        while request.stream.read(DRAIN_BYTES):
            continue
        raise DiskFullError()


def free_bytes(folder):
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def check_room_for_work(folder, paths):
    needed, free = min(MOST_NEEDED, sum(os.path.getsize(path) for path in paths) // RESULT_SHARE), free_bytes(folder)
    if free is not None and free < needed:
        raise DiskFullError()


def check_room_for_copies(folder, paths):
    place = os.stat(folder).st_dev
    needed, free = sum(os.path.getsize(path) for path in paths if os.stat(path).st_dev != place), free_bytes(folder)
    if free is not None and free < needed:
        raise DiskFullError()


def init_disk_guard(app):
    app.before_request(refuse_too_large_upload)
