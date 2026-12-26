import logging
import os
import threading
import uuid
from urllib.parse import urlparse

from flask import jsonify, send_file

from ..services.job_registry import registry
from ..services.video_downloader import DownloadCancelledError, DownloadError, DownloadProgress
from ..utils.client import client_id
from ..utils.cookies import remove_quietly
from ..utils.exceptions import public_message
from ..utils.logs import ANSI_RE
from ..utils.remote import RemoteAddressError, check_remote_url
from ..utils.slots import JobSlots
from .api_common import JobStore

logger = logging.getLogger(__name__)

STATUS_FIELDS = ('status', 'progress', 'speed', 'eta', 'downloaded', 'total', 'status_text', 'queue_position')
MAX_URL = 2048


def url_error(url):
    if not isinstance(url, str) or not url.startswith(('http://', 'https://')) or len(url) >= MAX_URL:
        return 'Please enter a valid URL'
    try:
        check_remote_url(url, require_dns=False)
    except RemoteAddressError as error:
        return str(error)
    return None


def request_url(data):
    url = data.get('url')
    return url.strip() if isinstance(url, str) else ''


def answered(**fields):
    return jsonify({'success': True, 'data': fields, 'error': None, **fields})


def failure(message, status, category=None, retry_possible=False, code=None, **extra):
    error = {'type': 'MediaError', 'message': public_message(message)[:300], 'category': category, 'retry_possible': retry_possible, 'code': code}
    found = {key: value for key, value in error.items() if value is not None}
    kept = {key: found[key] for key in ('category', 'retry_possible', 'code') if key in found}
    return jsonify({'success': False, 'data': None, 'error': found, **kept, **extra}), status


def invalid_url(problem):
    return failure(problem, 400, 'invalid_url')


def download_failure(error, **extra):
    return failure(error, 400, error.category, error.retry_possible, **extra)


def crash(error, **extra):
    return failure(error, 500, 'unknown', True, **extra)


class MediaJobs:
    def __init__(self, name, parallel):
        self.name = name
        self.jobs = JobStore()
        self.lock = threading.Lock()
        self.slots = JobSlots(parallel)

    def update(self, job_id, **values):
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(values)

    def is_cancelled(self, job_id):
        with self.lock:
            return bool(self.jobs.get(job_id, {}).get('cancel_requested'))

    def owned(self, job_id):
        with self.lock:
            job = self.jobs.owned(job_id)
            return dict(job) if job else None

    def add_routes(self, blueprint):
        for action, view, method in (('status', self.status, 'GET'), ('cancel', self.cancel, 'POST'), ('download-file', self.send, 'GET')):
            blueprint.add_url_rule(f'/api/{self.name}/{action}/<job_id>', action.replace('-', '_'), view, methods=[method])

    def start(self, url, title, label, fetch, cookie_file=None):
        job_id = str(uuid.uuid4())
        with self.lock:
            self.jobs[job_id] = {'status': 'pending', 'progress': 0, 'url': url, 'title_from_url': not title}
        host = (urlparse(url).hostname or '').removeprefix('www.')
        registry.start(job_id, client_id(), 'video', title or url, src=host, dst=label, url=url if self.name == 'youtube' else None)
        threading.Thread(target=self.run, args=(job_id, fetch, cookie_file), daemon=True, name=f'{self.name}-{job_id[:8]}').start()
        return answered(job_id=job_id)

    def progress_hook(self, job_id):
        meter = DownloadProgress()

        def hook(data):
            status = data.get('status')
            if status not in ('downloading', 'finished'):
                return
            percent, busy = meter.update(data), status == 'downloading'
            self.update(
                job_id, progress=percent, status_text=None if busy else 'processing',
                speed=data.get('speed') if busy else None, eta=data.get('eta') if busy else None,
                downloaded=data.get('downloaded_bytes'), total=data.get('total_bytes') or data.get('total_bytes_estimate'),
            )
            registry.progress(job_id, percent)
        return hook

    def run(self, job_id, fetch, cookie_file=None):
        acquired = False
        try:
            self.update(job_id, status_text='queued')
            acquired = self.slots.enter(
                lambda: self.is_cancelled(job_id), lambda position: self.update(job_id, queue_position=position))
            if not acquired:
                raise DownloadCancelledError()
            self.update(job_id, status='downloading', progress=0, status_text=None)
            path, about = fetch(lambda: self.is_cancelled(job_id), self.progress_hook(job_id))
            if self.is_cancelled(job_id):
                remove_quietly(path)
                raise DownloadCancelledError()
            name = os.path.basename(path)
            with self.lock:
                named = not self.jobs.get(job_id, {}).get('title_from_url')
            registry.complete(job_id, path, title=None if named else os.path.splitext(name)[0])
            self.update(job_id, status='completed', progress=100, path=path, filename=name, status_text=None, about=about)
        except DownloadCancelledError:
            self.update(job_id, status='cancelled', category='cancelled')
            registry.fail(job_id, error_code='err_cancelled', cancelled=True)
        except DownloadError as error:
            logger.error('%s job %s failed (%s): %s', self.name, job_id, error.category, error)
            self.fail(job_id, error, error.category, error.retry_possible)
        except Exception as error:
            logger.exception('%s job %s failed unexpectedly', self.name, job_id)
            self.fail(job_id, error, 'unknown', True)
        finally:
            remove_quietly(cookie_file)
            if acquired:
                self.slots.leave()

    def fail(self, job_id, error, category, retry_possible):
        message = public_message(ANSI_RE.sub('', str(error)).replace('ERROR:', '').strip())[:300]
        self.update(job_id, status='error', error=message, category=category, retry_possible=retry_possible)
        registry.fail(job_id, message, category)

    def status(self, job_id):
        job = self.owned(job_id)
        if not job:
            return failure('Job not found', 404)
        answer = {key: job[key] for key in STATUS_FIELDS if job.get(key) is not None}
        if job['status'] == 'completed':
            answer.update(job.get('about') or {}, filename=job.get('filename'))
        elif job['status'] == 'error':
            answer.update({key: job.get(key) for key in ('error', 'category', 'retry_possible')})
        return answered(**answer)

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.owned(job_id)
            if job:
                job['cancel_requested'] = True
        if not job:
            return failure('Job not found', 404)
        return answered(status=job['status'])

    def finished(self, job_id):
        job = self.owned(job_id)
        path = job and job['status'] == 'completed' and job.get('path')
        return job if path and os.path.isfile(path) else None

    def send(self, job_id):
        job = self.finished(job_id)
        if not job:
            return failure('File not ready', 404)
        return send_file(job['path'], as_attachment=True, download_name=job['filename'])
