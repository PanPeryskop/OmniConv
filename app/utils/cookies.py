import contextlib
import glob
import os
import shutil
import tempfile
import time

from flask import current_app

from ..services.sharepoint_downloader import MAX_COOKIE_FILE_BYTES, parse_cookie_file
from .client import client_id

HEADER = '# Netscape HTTP Cookie File\n'


def copies_folder(app):
    return os.path.join(str(app.config['DATA_FOLDER']), 'cookies-in-use')


def clear_cookie_copies(app):
    shutil.rmtree(copies_folder(app), ignore_errors=True)
    for path in glob.glob(os.path.join(tempfile.gettempdir(), 'oc_cookies_*.txt')):
        if time.time() - os.path.getmtime(path) > 24 * 3600:
            remove_quietly(path)


def cookie_copy(data):
    folder = copies_folder(current_app)
    os.makedirs(folder, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix='oc_cookies_', suffix='.txt', dir=folder)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data)
    return path


def cookie_paths(owner=None):
    folder = os.path.join(str(current_app.config['DATA_FOLDER']), 'cookies')
    os.makedirs(folder, exist_ok=True)
    return tuple(os.path.join(folder, f'{owner or client_id()}{extension}') for extension in ('.bin', '.json'))


def delete_cookies(owner=None):
    paths = [path for path in cookie_paths(owner) if os.path.exists(path)]
    for path in paths:
        remove_quietly(path)
    return bool(paths)


def request_cookie_file(data):
    text = (data or {}).get('cookies')
    if not isinstance(text, str) or not text.strip() or len(text.encode('utf-8')) > MAX_COOKIE_FILE_BYTES:
        return None
    if not text.lstrip().startswith('# Netscape') and not text.lstrip().startswith('# HTTP Cookie File'):
        text = HEADER + text
    path = cookie_copy((text if text.endswith('\n') else text + '\n').encode('utf-8'))
    try:
        parse_cookie_file(path)
    except ValueError:
        remove_quietly(path)
        return None
    return path


def remove_quietly(path):
    with contextlib.suppress(OSError, TypeError):
        os.remove(path)
