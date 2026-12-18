import json
import logging
import os
import tempfile
import threading
import time
import uuid
from urllib.parse import urlparse

from flask import Blueprint, current_app, jsonify, render_template, request, send_file

from ..services.job_registry import registry
from ..services.sharepoint_downloader import MAX_COOKIE_FILE_BYTES, SharePointDownloaderService, parse_cookie_file
from ..services.video_downloader import DownloadCancelledError, DownloadError, wait_for_slot
from ..utils.client import client_id
from ..utils.cookies import remove_quietly, request_cookie_file
from ..utils.exceptions import public_message
from ..utils.protect import read_protected, write_protected
from .youtube import url_error
from .api_common import JobStore

logger = logging.getLogger(__name__)

sharepoint_bp = Blueprint('sharepoint', __name__)

JOBS = JobStore()
JOBS_LOCK = threading.Lock()
download_semaphore = threading.Semaphore(2)
COOKIE_DAYS = 30
MODES = {'auto', 'audio', 'format', 'file'}


def _cookie_dir():
    folder = os.path.join(str(current_app.config['DATA_FOLDER']), 'cookies')
    os.makedirs(folder, exist_ok=True)
    return folder


def _cookie_paths(owner=None):
    owner = owner or client_id()
    folder = _cookie_dir()
    return os.path.join(folder, f'{owner}.bin'), os.path.join(folder, f'{owner}.json')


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
        return {**_cookie_meta(_cookie_paths(owner)[1]), **parse_cookie_file(copy), 'present': True, 'kept_days': COOKIE_DAYS}
    except ValueError:
        return {'present': False}
    finally:
        remove_quietly(copy)


def _snapshot_cookies(owner):
    path, _ = _cookie_paths(owner)
    if not os.path.exists(path):
        return None
    try:
        data = read_protected(path)
    except OSError:
        logger.warning('Saved SharePoint cookies could not be read')
        return None
    fd, copy = tempfile.mkstemp(prefix='oc_cookies_', suffix='.txt')
    with os.fdopen(fd, 'wb') as fh:
        fh.write(data)
    return copy


def expire_cookies(app):
    folder = os.path.join(str(app.config['DATA_FOLDER']), 'cookies')
    if not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name.endswith('.txt') and not name.startswith('oc_cookies_upload_'):
            with open(path, 'rb') as fh:
                write_protected(os.path.splitext(path)[0] + '.bin', fh.read())
            remove_quietly(path)
        elif time.time() - os.path.getmtime(path) > COOKIE_DAYS * 24 * 3600:
            remove_quietly(path)


def _set(job_id, **values):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(values)


def _error_payload(e: DownloadError):
    return {'success': False, 'error': str(e), 'category': e.category, 'retry_possible': e.retry_possible}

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
        text = (request.get_json(silent=True) or {}).get('content')
        if not text or not isinstance(text, str):
            return jsonify({'success': False, 'error': 'No cookies file was sent.', 'code': 'missing'}), 400

    fd, tmp = tempfile.mkstemp(prefix='oc_cookies_upload_', suffix='.txt')
    os.close(fd)
    try:
        if upload is not None:
            data = upload.read(MAX_COOKIE_FILE_BYTES + 1)
        else:
            data = text.encode('utf-8')
        if len(data) > MAX_COOKIE_FILE_BYTES:
            return jsonify({'success': False, 'error': 'The file is too large for a cookies.txt.', 'code': 'too_large'}), 400
        data = data.lstrip(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
        if not data.lstrip().startswith(b'#'):
            data = b'# Netscape HTTP Cookie File\n' + data
        with open(tmp, 'wb') as fh:
            fh.write(data)
        try:
            summary = parse_cookie_file(tmp)
        except ValueError as e:
            code = str(e)
            messages = {
                'invalid': 'This is not a Netscape cookies.txt file.',
                'empty': 'The file contains no cookies.',
                'too_large': 'The file is too large for a cookies.txt.',
            }
            return jsonify({'success': False, 'error': messages.get(code, messages['invalid']), 'code': code}), 400

        path, meta_path = _cookie_paths()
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
    for path in _cookie_paths():
        remove_quietly(path)
    return jsonify({'success': True, 'present': False})

@sharepoint_bp.route('/api/sharepoint/info', methods=['POST'])
def info():
    payload = request.get_json(silent=True) or {}
    url = payload['url'].strip() if isinstance(payload.get('url'), str) else ''
    problem = url_error(url)
    if problem:
        return jsonify({'success': False, 'error': problem, 'category': 'invalid_url'}), 400

    cookies = request_cookie_file(payload) or _snapshot_cookies(client_id())
    try:
        service = SharePointDownloaderService(current_app.config['OUTPUT_FOLDER'], cookies_file=cookies)
        data = service.get_info(url)
        return jsonify({'success': True, 'has_cookies': bool(cookies), **data})
    except DownloadError as e:
        return jsonify({**_error_payload(e), 'has_cookies': bool(cookies)}), 400
    except Exception as e:
        logger.exception('SharePoint info failed')
        return jsonify({'success': False, 'error': f'Could not read this link: {public_message(e)[:200]}', 'category': 'unknown'}), 500
    finally:
        remove_quietly(cookies)

def _background_download(job_id, app, owner, url, mode, format_id, cookie_file=None):
    def is_cancelled():
        with JOBS_LOCK:
            return bool(JOBS.get(job_id, {}).get('cancel_requested'))

    acquired = False
    cookies = cookie_file
    try:
        _set(job_id, status_text='queued')
        acquired = wait_for_slot(download_semaphore, is_cancelled)
        if not acquired:
            raise DownloadCancelledError()
        with app.app_context():
            _set(job_id, status='downloading', progress=0, status_text=None)
            cookies = cookies or _snapshot_cookies(owner)
            service = SharePointDownloaderService(app.config['OUTPUT_FOLDER'], cookies_file=cookies, is_cancelled=is_cancelled)
            parts = {}

            def progress_hook(d):
                try:
                    name = d.get('filename') or d.get('tmpfilename') or 'file'
                    if d.get('status') == 'downloading':
                        total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                        parts[name] = (d.get('downloaded_bytes') or 0, total)
                        done = sum(p[0] for p in parts.values())
                        whole = sum(p[1] for p in parts.values())
                        if whole:
                            pct = min(done / whole * 100, 99)
                            _set(job_id, progress=pct, speed=d.get('speed'), eta=d.get('eta'),
                                 downloaded=done, total=whole, status_text=None)
                            registry.progress(job_id, pct)
                        else:
                            _set(job_id, speed=d.get('speed'), downloaded=done, status_text=None)
                    elif d.get('status') == 'finished':
                        total = d.get('total_bytes') or d.get('downloaded_bytes') or 0
                        parts[name] = (total, total)
                        _set(job_id, status_text='processing', speed=None, eta=None)
                except Exception:
                    logger.debug('progress hook failed', exc_info=True)

            path = service.download(url, mode=mode, format_id=format_id, progress_hook=progress_hook)
            if is_cancelled():
                remove_quietly(path)
                raise DownloadCancelledError()
            _set(job_id, status='completed', progress=100, path=path, filename=os.path.basename(path), status_text=None)
            registry.complete(job_id, path, title=os.path.splitext(os.path.basename(path))[0])

    except DownloadCancelledError:
        _set(job_id, status='cancelled', category='cancelled')
        registry.fail(job_id, error_code='err_cancelled', cancelled=True)
    except DownloadError as e:
        logger.error('SharePoint job %s failed (%s): %s', job_id, e.category, e)
        _set(job_id, status='error', error=str(e), category=e.category, retry_possible=e.retry_possible)
        registry.fail(job_id, str(e), e.category)
    except Exception as e:
        logger.exception('SharePoint job %s crashed', job_id)
        message = public_message(e).replace('ERROR:', '').strip()[:300]
        _set(job_id, status='error', error=message, category='unknown', retry_possible=True)
        registry.fail(job_id, message, 'unknown')
    finally:
        remove_quietly(cookies)
        if acquired:
            download_semaphore.release()


@sharepoint_bp.route('/api/sharepoint/download', methods=['POST'])
def download():
    data = request.get_json(silent=True) or {}
    url = data['url'].strip() if isinstance(data.get('url'), str) else ''
    mode = data.get('mode') or 'auto'
    format_id = (data.get('format_id') or '').strip() or None
    problem = url_error(url)
    if problem:
        return jsonify({'success': False, 'error': problem, 'category': 'invalid_url'}), 400
    if mode not in MODES or (mode == 'format' and not format_id):
        return jsonify({'success': False, 'error': 'Unknown download mode.'}), 400

    job_id = str(uuid.uuid4())
    owner = client_id()
    title = (data.get('title') or '').strip()[:300]
    with JOBS_LOCK:
        JOBS[job_id] = {'status': 'pending', 'progress': 0, 'created_at': time.time(), 'url': url}

    host = (urlparse(url).hostname or '').removeprefix('www.')
    label = {'auto': 'best', 'audio': 'mp3', 'file': 'file'}.get(mode, format_id or '')[:40]
    registry.start(job_id, owner, 'video', title or url, src=host, dst=label)

    app = current_app._get_current_object()
    threading.Thread(
        target=_background_download,
        args=(job_id, app, owner, url, mode, format_id, request_cookie_file(data)),
        daemon=True,
        name=f'sharepoint-{job_id[:8]}',
    ).start()
    return jsonify({'success': True, 'job_id': job_id})


@sharepoint_bp.route('/api/sharepoint/status/<job_id>')
def status(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)
        job = dict(job) if job else None
    if not job:
        return jsonify({'error': 'Job not found'}), 404

    response = {key: job.get(key) for key in ('status', 'progress', 'speed', 'eta', 'downloaded', 'total', 'status_text')
                if job.get(key) is not None}
    if job.get('status') == 'completed':
        response['filename'] = job.get('filename')
    elif job.get('status') == 'error':
        response['error'] = job.get('error') or 'Unknown error'
        response['category'] = job.get('category') or 'unknown'
        response['retry_possible'] = job.get('retry_possible', True)
    return jsonify(response)


@sharepoint_bp.route('/api/sharepoint/cancel/<job_id>', methods=['POST'])
def cancel(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)
        if job:
            job['cancel_requested'] = True
    if not job:
        return jsonify({'success': False, 'error': 'Job not found'}), 404
    return jsonify({'success': True, 'status': job['status']})


@sharepoint_bp.route('/api/sharepoint/download-file/<job_id>')
def download_file(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)
        job = dict(job) if job else None
    if not job or job.get('status') != 'completed':
        return jsonify({'error': 'File not ready'}), 404
    path = job.get('path')
    if not path or not os.path.exists(path):
        return jsonify({'error': 'File not found on disk'}), 404
    return send_file(path, as_attachment=True, download_name=job.get('filename'))
