import json
import logging
import os
import time

from flask import Blueprint, current_app, jsonify, render_template, request

from ..services.sharepoint_downloader import MAX_COOKIE_FILE_BYTES, SharePointDownloaderService, parse_cookie_file
from ..services.video_downloader import DownloadError
from ..utils.client import client_id
from ..utils.cookies import HEADER, cookie_copy, cookie_paths, delete_cookies, remove_quietly, request_cookie_file
from ..utils.protect import read_protected, write_protected
from .api_common import json_body, text_field
from .media_jobs import MediaJobs, crash, download_failure, failure, invalid_url, request_url, url_error

logger = logging.getLogger(__name__)

sharepoint_bp = Blueprint('sharepoint', __name__)

downloads = MediaJobs('sharepoint', 2)
downloads.add_routes(sharepoint_bp)
JOBS = downloads.jobs
COOKIE_DAYS = 30
MODES = {'auto', 'audio', 'format', 'file'}


def _cookie_meta(path):
    try:
        with open(path, encoding='utf-8') as fh:
            meta = json.load(fh)
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def _cookie_status(owner=None):
    copy = _snapshot_cookies(owner or client_id())
    if not copy:
        return {'present': False}
    try:
        return {**_cookie_meta(cookie_paths(owner)[1]), **parse_cookie_file(copy), 'present': True, 'kept_days': COOKIE_DAYS}
    except ValueError:
        return {'present': False}
    finally:
        remove_quietly(copy)


def _snapshot_cookies(owner):
    path, _ = cookie_paths(owner)
    if not os.path.exists(path):
        return None
    try:
        data = read_protected(path)
    except OSError:
        logger.warning('Saved SharePoint cookies could not be read')
        return None
    return cookie_copy(data)


def expire_cookies(app):
    folder = os.path.join(str(app.config['DATA_FOLDER']), 'cookies')
    if not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name.endswith('.txt'):
            with open(path, 'rb') as fh:
                write_protected(os.path.splitext(path)[0] + '.bin', fh.read())
            remove_quietly(path)
        elif time.time() - os.path.getmtime(path) > COOKIE_DAYS * 24 * 3600:
            remove_quietly(path)


@sharepoint_bp.route('/sharepoint')
def index():
    return render_template('sharepoint.html')

@sharepoint_bp.route('/api/sharepoint/cookies', methods=['GET'])
def cookies_status():
    return jsonify({'success': True, **_cookie_status()})


@sharepoint_bp.route('/api/sharepoint/cookies', methods=['POST'])
def cookies_upload():
    upload = request.files.get('file')
    text = None
    if upload is None:
        text = json_body().get('content')
        if not text or not isinstance(text, str):
            return failure('No cookies file was sent.', 400, code='missing')

    data = upload.read(MAX_COOKIE_FILE_BYTES + 1) if upload is not None else text.encode('utf-8')
    if len(data) > MAX_COOKIE_FILE_BYTES:
        return failure('The file is too large for a cookies.txt.', 400, code='too_large')
    data = data.lstrip(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
    if not data.lstrip().startswith(b'#'):
        data = HEADER.encode() + data
    tmp = cookie_copy(data)
    try:
        try:
            summary = parse_cookie_file(tmp)
        except ValueError as e:
            code = str(e)
            messages = {
                'invalid': 'This is not a Netscape cookies.txt file.',
                'empty': 'The file contains no cookies.',
                'too_large': 'The file is too large for a cookies.txt.',
            }
            return failure(messages.get(code, messages['invalid']), 400, code=code)

        path, meta_path = cookie_paths()
        write_protected(path, data)
        meta = {
            'filename': (upload.filename if upload is not None else 'pasted.txt')[:200],
            'uploaded_at': time.time(),
        }
        with open(meta_path, 'w', encoding='utf-8') as fh:
            json.dump(meta, fh)
        return jsonify({'success': True, 'present': True, 'kept_days': COOKIE_DAYS, **meta, **summary})
    finally:
        remove_quietly(tmp)


@sharepoint_bp.route('/api/sharepoint/cookies', methods=['DELETE'])
def cookies_delete():
    delete_cookies()
    return jsonify({'success': True, 'present': False})

@sharepoint_bp.route('/api/sharepoint/info', methods=['POST'])
def info():
    payload = json_body()
    url = request_url(payload)
    problem = url_error(url)
    if problem:
        return invalid_url(problem)

    cookies = request_cookie_file(payload) or _snapshot_cookies(client_id())
    try:
        service = SharePointDownloaderService(current_app.config['OUTPUT_FOLDER'], cookies_file=cookies)
        data = service.get_info(url)
        return jsonify({'success': True, 'has_cookies': bool(cookies), **data})
    except DownloadError as e:
        return download_failure(e, has_cookies=bool(cookies))
    except Exception as e:
        logger.exception('SharePoint info failed')
        return crash(e, has_cookies=bool(cookies))
    finally:
        remove_quietly(cookies)


@sharepoint_bp.route('/api/sharepoint/download', methods=['POST'])
def download():
    data = json_body()
    url = request_url(data)
    mode = data.get('mode') or 'auto'
    format_id = text_field(data, 'format_id', 200) or None
    problem = url_error(url)
    if problem:
        return invalid_url(problem)
    if not isinstance(mode, str) or mode not in MODES or (mode == 'format' and not format_id):
        return failure('Unknown download mode.', 400)

    owner, cookie_file = client_id(), request_cookie_file(data)
    app = current_app._get_current_object()

    def fetch(is_cancelled, progress_hook):
        with app.app_context():
            saved = None if cookie_file else _snapshot_cookies(owner)
        try:
            service = SharePointDownloaderService(app.config['OUTPUT_FOLDER'], cookies_file=cookie_file or saved, is_cancelled=is_cancelled)
            return service.download(url, mode=mode, format_id=format_id, progress_hook=progress_hook)
        finally:
            remove_quietly(saved)

    label = {'auto': 'best', 'audio': 'mp3', 'file': 'file'}.get(mode, format_id or '')[:40]
    return downloads.start(url, text_field(data, 'title', 300), label, fetch, cookie_file)
