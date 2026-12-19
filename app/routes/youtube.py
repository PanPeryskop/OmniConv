from flask import Blueprint, render_template, request, jsonify, current_app, send_file
from ..services.video_downloader import DownloadCancelledError, DownloadError, VideoDownloaderService
from ..utils.slots import wait_for_slot
from ..services.captions import as_markdown
from ..services.job_registry import registry
from ..utils.client import client_id
from ..utils.cookies import remove_quietly, request_cookie_file
from ..utils.exceptions import public_message
from ..utils.remote import RemoteAddressError, check_remote_url
from .api_anki import keep_text
from .api_common import JobStore, json_body, text_field
from urllib.parse import urlparse
import os
import threading
import uuid
import time
import re
import logging

logger = logging.getLogger(__name__)

youtube_bp = Blueprint('youtube', __name__)

JOBS = JobStore()
JOBS_LOCK = threading.Lock()

MAX_CONCURRENT_DOWNLOADS = 3
download_semaphore = threading.Semaphore(MAX_CONCURRENT_DOWNLOADS)

ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


def update_job(job_id, **values):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(values)


def is_cancelled(job_id):
    with JOBS_LOCK:
        return bool(JOBS.get(job_id, {}).get('cancel_requested'))


def background_download(job_id, app, url, format_id, is_playlist, cookie_file=None, use_shared_cookies=False):
    acquired = False
    try:
        update_job(job_id, status_text='queued')
        acquired = wait_for_slot(download_semaphore, lambda: is_cancelled(job_id))
        if not acquired:
            raise DownloadCancelledError()
        update_job(job_id, status='downloading', progress=0, status_text=None)
        service = VideoDownloaderService(
            app.config['OUTPUT_FOLDER'],
            cookies_file=cookie_file or (shared_cookies_file() if use_shared_cookies else None),
            is_cancelled=lambda: is_cancelled(job_id),
        )

        def progress_hook(d):
            if d['status'] == 'downloading':
                total = d.get('total_bytes') or d.get('total_bytes_estimate')
                if total:
                    percent = min((d.get('downloaded_bytes') or 0) / total * 100, 99)
                    update_job(job_id, progress=percent, speed=d.get('speed'), eta=d.get('eta'), status_text=None)
                    registry.progress(job_id, percent)
            elif d['status'] == 'finished':
                update_job(job_id, progress=95, status_text='processing', speed=None, eta=None)

        fetch = service.download_playlist if is_playlist else service.download_video
        path = fetch(url, format_id, progress_hook=progress_hook)
        if is_cancelled(job_id):
            remove_quietly(path)
            raise DownloadCancelledError()
        update_job(job_id, status='completed', progress=100, path=path, filename=os.path.basename(path), status_text=None)
        complete_registry_job(job_id, path)

    except DownloadCancelledError:
        update_job(job_id, status='cancelled', category='cancelled')
        registry.fail(job_id, error_code='err_cancelled', cancelled=True)
    except DownloadError as e:
        logger.error('Job %s failed (%s): %s', job_id, e.category, e)
        fail_job(job_id, str(e), e.category, e.retry_possible)
    except Exception as e:
        logger.exception('Job %s failed unexpectedly', job_id)
        fail_job(job_id, ANSI_ESCAPE.sub('', str(e)).replace('ERROR:', '').strip(), 'unknown', True)
    finally:
        remove_quietly(cookie_file)
        if acquired:
            download_semaphore.release()


def fail_job(job_id, message, category, retry_possible):
    message = public_message(message)[:300]
    update_job(job_id, status='error', error=message, category=category, retry_possible=retry_possible)
    registry.fail(job_id, message, category)


def shared_cookies_file():
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cookies_path = os.path.join(base_dir, 'cookies.txt')
    return cookies_path if os.path.exists(cookies_path) else None


def complete_registry_job(job_id, path):
    with JOBS_LOCK:
        title_from_url = JOBS.get(job_id, {}).get('title_from_url')
    title = os.path.splitext(os.path.basename(path))[0] if title_from_url else None
    registry.complete(job_id, path, title=title)


def format_label(format_id):
    if not format_id or format_id in ('best', 'bestvideo+bestaudio/best'):
        return 'best'
    if format_id == 'bestaudio/best':
        return 'mp3'
    match = re.search(r'height<=(\d+)', format_id)
    if match:
        return f"{match.group(1)}p"
    return format_id


def url_error(url):
    if not isinstance(url, str) or not url.startswith(('http://', 'https://')) or len(url) >= 2048:
        return 'Please enter a valid URL'
    try:
        check_remote_url(url, require_dns=False)
    except RemoteAddressError as e:
        return str(e)
    return None


def request_url(data):
    url = data.get('url')
    return url.strip() if isinstance(url, str) else ''


@youtube_bp.route('/youtube')
def index():
    return render_template('youtube.html')


@youtube_bp.route('/api/youtube/info', methods=['POST'])
def get_info():
    data = json_body()
    url = request_url(data)
    problem = url_error(url)
    if problem:
        return jsonify({'success': False, 'error': problem, 'category': 'invalid_url'}), 400

    cookie_file = request_cookie_file(data)
    try:
        service = VideoDownloaderService(
            current_app.config['OUTPUT_FOLDER'],
            cookies_file=cookie_file or (shared_cookies_file() if request.environ.get('omniconv.local') else None)
        )
        info = service.get_video_info(url)

        info['success'] = True
        return jsonify(info)

    except DownloadError as e:
        return jsonify({
            'success': False,
            'error': str(e),
            'category': e.category,
            'platform': service.detect_platform(url),
            'retry_possible': e.retry_possible
        }), 400

    except Exception as e:
        logger.error('get_info error: %s', e)
        return jsonify({
            'success': False,
            'error': f'Failed to fetch video info: {public_message(e)[:200]}'
        }), 500

    finally:
        remove_quietly(cookie_file)


@youtube_bp.route('/api/youtube/captions', methods=['POST'])
def video_captions():
    data = json_body()
    url = request_url(data)
    problem = url_error(url)
    if problem:
        return jsonify({'success': False, 'error': problem, 'category': 'invalid_url'}), 400

    cookie_file = request_cookie_file(data)
    try:
        service = VideoDownloaderService(
            current_app.config['OUTPUT_FOLDER'],
            cookies_file=cookie_file or (shared_cookies_file() if request.environ.get('omniconv.local') else None)
        )
        found = service.get_captions(url)
        title = ' '.join(found['title'].split())
        source = keep_text(title, as_markdown(title, found['cues'], found['chapters']))
        return jsonify({'success': True, 'data': {**source, 'title': title, 'cues': found['cues']}})

    except DownloadError as e:
        return jsonify({
            'success': False, 'error': public_message(e)[:300], 'category': e.category, 'retry_possible': e.retry_possible
        }), 400

    except Exception as e:
        logger.exception('Captions could not be read')
        return jsonify({'success': False, 'error': public_message(e)[:200], 'category': 'unknown'}), 500

    finally:
        remove_quietly(cookie_file)


@youtube_bp.route('/api/youtube/download', methods=['POST'])
def download():
    data = json_body()
    url = request_url(data)
    format_id = text_field(data, 'format_id', 200) or None
    is_playlist = data.get('is_playlist', data.get('playlist', False))

    problem = url_error(url)
    if problem:
        return jsonify({'success': False, 'error': problem, 'category': 'invalid_url'}), 400

    title = text_field(data, 'title', 300)
    job_id = str(uuid.uuid4())
    with JOBS_LOCK:
        JOBS[job_id] = {
            'status': 'pending',
            'progress': 0,
            'created_at': time.time(),
            'url': url,
            'title_from_url': not title,
        }
    host = (urlparse(url).hostname or '').removeprefix('www.')
    label = text_field(data, 'label', 40) or format_label(format_id)
    registry.start(job_id, client_id(), 'video', title or url, src=host, dst=('playlist:' if is_playlist else '') + label)

    app = current_app._get_current_object()

    thread = threading.Thread(
        target=background_download,
        args=(job_id, app, url, format_id, is_playlist, request_cookie_file(data), bool(request.environ.get('omniconv.local'))),
        daemon=True,
        name=f"download-{job_id[:8]}"
    )
    thread.start()

    return jsonify({'success': True, 'job_id': job_id})


@youtube_bp.route('/api/youtube/status/<job_id>')
def job_status(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)

    if not job:
        return jsonify({'error': 'Job not found'}), 404

    response = {
        'status': job.get('status'),
        'progress': job.get('progress', 0),
    }

    if job.get('status') == 'completed':
        response['filename'] = job.get('filename')

    if job.get('status') == 'error':
        response['error'] = job.get('error', 'Unknown error')
        response['category'] = job.get('category', 'unknown')
        response['retry_possible'] = job.get('retry_possible', True)

    if job.get('speed'):
        response['speed'] = job['speed']
    if job.get('eta'):
        response['eta'] = job['eta']
    if job.get('status_text'):
        response['status_text'] = job['status_text']

    return jsonify(response)


@youtube_bp.route('/api/youtube/cancel/<job_id>', methods=['POST'])
def cancel(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)
        if job:
            job['cancel_requested'] = True
    if not job:
        return jsonify({'success': False, 'error': 'Job not found'}), 404
    return jsonify({'success': True, 'status': job['status']})


@youtube_bp.route('/api/youtube/download-file/<job_id>')
@youtube_bp.route('/api/youtube/download_file/<job_id>')
def download_file(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)

    if not job or job.get('status') != 'completed':
        return jsonify({'error': 'File not ready'}), 404

    file_path = job.get('path')
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'File not found on disk'}), 404

    return send_file(file_path, as_attachment=True, download_name=job.get('filename'))

@youtube_bp.route('/api/youtube/smart-rename/<job_id>', methods=['POST'])
def smart_rename_youtube(job_id):
    with JOBS_LOCK:
        job = JOBS.owned(job_id)

    if not job or job.get('status') != 'completed':
        return jsonify({'error': 'File not ready'}), 404

    file_path = job.get('path')
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'File not found on disk'}), 404

    try:
        from ..services.llm import LLMService
        service = LLMService()
        filename = job.get('filename')
        clean_name = service.clean_name(filename)
        
        ext = os.path.splitext(filename)[1]
        if not clean_name.endswith(ext):
            clean_name += ext
            
        clean_name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", clean_name).strip(' .')[-180:]
            
        new_path = os.path.join(os.path.dirname(file_path), clean_name)
        stem, counter = os.path.splitext(new_path)[0], 2
        while os.path.exists(new_path) and not os.path.samefile(new_path, file_path):
            new_path = f'{stem} ({counter}){ext}'
            counter += 1
        os.rename(file_path, new_path)
        clean_name = os.path.basename(new_path)
        
        with JOBS_LOCK:
            job['path'] = new_path
            job['filename'] = clean_name
        registry.move_output(job_id, new_path)
            
        return jsonify({'success': True, 'new_name': clean_name})
        
    except Exception as e:
        logger.error('Rename error: %s', e)
        return jsonify({'error': f'Failed to rename: {public_message(e)}'}), 500
