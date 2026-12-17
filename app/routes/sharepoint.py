import json
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from urllib.parse import urlparse

from flask import Blueprint, current_app, jsonify, render_template, request, send_file

from ..services.job_registry import registry
from ..services.sharepoint_downloader import MAX_COOKIE_FILE_BYTES, SharePointDownloaderService, parse_cookie_file
from ..services.video_downloader import DownloadError
from ..utils.client import client_id
from ..utils.cookies import request_cookie_file
from .api_common import JobStore

logger = logging.getLogger(__name__)

sharepoint_bp = Blueprint('sharepoint', __name__)

JOBS = JobStore()
JOBS_LOCK = threading.Lock()
download_semaphore = threading.Semaphore(2)
JOB_TTL_SECONDS = 3600
MODES = {'auto', 'audio', 'format', 'file'}


def _cookie_dir():
    folder = os.path.join(str(current_app.config['DATA_FOLDER']), 'cookies')
    os.makedirs(folder, exist_ok=True)
    return folder


def _cookie_paths(owner=None):
    owner = owner or client_id()
    folder = _cookie_dir()
    return os.path.join(folder, f'{owner}.txt'), os.path.join(folder, f'{owner}.json')


def _cookie_status(owner=None):
    path, meta_path = _cookie_paths(owner)
    if not os.path.exists(path):
        return {'present': False}
    meta = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, encoding='utf-8') as fh:
                meta = json.load(fh)
        except (OSError, json.JSONDecodeError):
            meta = {}
    try:
        meta.update(parse_cookie_file(path))
    except ValueError:
        return {'present': False}
    meta['present'] = True
    return meta


def _snapshot_cookies(owner):
    path, _ = _cookie_paths(owner)
    if not os.path.exists(path):
        return None
    fd, copy = tempfile.mkstemp(prefix='oc_cookies_', suffix='.txt')
    os.close(fd)
    shutil.copyfile(path, copy)
    return copy


def _remove_quietly(path):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _valid_url(url):
    return isinstance(url, str) and url.startswith(('http://', 'https://')) and len(url) < 8192


def _cleanup_old_jobs():
    now = time.time()
    with JOBS_LOCK:
        stale = [jid for jid, job in JOBS.items()
                 if now - job.get('created_at', now) > JOB_TTL_SECONDS and job.get('status') in ('completed', 'error')]
        for jid in stale:
            JOBS.pop(jid, None)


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

    fd, tmp = tempfile.mkstemp(prefix='oc_cookies_upload_', suffix='.txt', dir=_cookie_dir())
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
        os.replace(tmp, path)
        tmp = None
        meta = {
            'filename': (upload.filename if upload is not None else 'pasted.txt')[:200],
            'uploaded_at': time.time(),
        }
        with open(meta_path, 'w', encoding='utf-8') as fh:
            json.dump(meta, fh)
        return jsonify({'success': True, 'present': True, **meta, **summary})
    finally:
        _remove_quietly(tmp)


@sharepoint_bp.route('/api/sharepoint/cookies', methods=['DELETE'])
def cookies_delete():
    for path in _cookie_paths():
        _remove_quietly(path)
    return jsonify({'success': True, 'present': False})

@sharepoint_bp.route('/api/sharepoint/info', methods=['POST'])
def info():
    _cleanup_old_jobs()
    payload = request.get_json(silent=True) or {}
    url = (payload.get('url') or '').strip()
    if not _valid_url(url):
        return jsonify({'success': False, 'error': 'Please enter a valid URL.', 'category': 'invalid_url'}), 400

    cookies = request_cookie_file(payload) or _snapshot_cookies(client_id())
    try:
        service = SharePointDownloaderService(current_app.config['OUTPUT_FOLDER'], cookies_file=cookies)
        data = service.get_info(url)
        return jsonify({'success': True, 'has_cookies': bool(cookies), **data})
    except DownloadError as e:
        return jsonify({**_error_payload(e), 'has_cookies': bool(cookies)}), 400
    except Exception as e:
        logger.exception('SharePoint info failed')
        return jsonify({'success': False, 'error': f'Could not read this link: {str(e)[:200]}', 'category': 'unknown'}), 500
    finally:
        _remove_quietly(cookies)

def _background_download(job_id, app, owner, url, mode, format_id, cookie_file=None):
    if not download_semaphore.acquire(timeout=120):
        message = 'Too many downloads in progress. Please wait and try again.'
        _set(job_id, status='error', error=message, category='rate_limited', retry_possible=True)
        registry.fail(job_id, message, 'rate_limited')
        _remove_quietly(cookie_file)
        return

    cookies = cookie_file
    try:
        with app.app_context():
            _set(job_id, status='downloading', progress=0)
            cookies = cookies or _snapshot_cookies(owner)
            service = SharePointDownloaderService(app.config['OUTPUT_FOLDER'], cookies_file=cookies)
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
            _set(job_id, status='completed', progress=100, path=path, filename=os.path.basename(path), status_text=None)
            registry.complete(job_id, path, title=os.path.splitext(os.path.basename(path))[0])

    except DownloadError as e:
        logger.error('SharePoint job %s failed (%s): %s', job_id, e.category, e)
        _set(job_id, status='error', error=str(e), category=e.category, retry_possible=e.retry_possible)
        registry.fail(job_id, str(e), e.category)
    except Exception as e:
        logger.exception('SharePoint job %s crashed', job_id)
        message = str(e).replace('ERROR:', '').strip()[:300]
        _set(job_id, status='error', error=message, category='unknown', retry_possible=True)
        registry.fail(job_id, message, 'unknown')
    finally:
        _remove_quietly(cookies)
        download_semaphore.release()


@sharepoint_bp.route('/api/sharepoint/download', methods=['POST'])
def download():
    data = request.get_json(silent=True) or {}
    url = (data.get('url') or '').strip()
    mode = data.get('mode') or 'auto'
    format_id = (data.get('format_id') or '').strip() or None
    if not _valid_url(url):
        return jsonify({'success': False, 'error': 'Please enter a valid URL.', 'category': 'invalid_url'}), 400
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
