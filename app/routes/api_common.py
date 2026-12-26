import logging
import os
import threading
import time
from flask import jsonify, current_app, has_request_context, request

from ..services.formats import describe_file
from ..services.job_registry import registry
from ..services.pdf_guard import pdf_guard
from ..utils.client import client_id
from ..utils.exceptions import public_message

logger = logging.getLogger(__name__)

IDLE_STATUSES = ('uploaded', 'completed', 'failed', 'cancelled', 'error')


class JobStore(dict):
    def __setitem__(self, key, value):
        if isinstance(value, dict):
            value.setdefault('created_at', time.time())
            if 'owner' not in value and has_request_context():
                value['owner'] = client_id()
        super().__setitem__(key, value)

    def owned(self, key):
        job = self.get(key) if isinstance(key, str) else None
        if job is None:
            return None
        owner = job.get('owner')
        return job if owner is None or owner == client_id() else None


conversion_jobs = JobStore()

def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def text_field(data, key, limit):
    value = data.get(key)
    return value.strip()[:limit].strip() if isinstance(value, str) else ''


def known(value, options):
    return isinstance(value, str) and value in options


ERROR_CODES = {
    'NotFoundError': 'err_file_missing',
    'FileNotFoundError': 'err_file_missing',
    'NoFileError': 'err_no_file',
    'UnsupportedFormatError': 'unsupported_format',
    'UnsupportedError': 'unsupported_format',
    'FileTooLargeError': 'err_too_large',
    'UploadError': 'err_upload_failed',
    'DownloadError': 'err_url_failed',
    'ArchiveError': 'err_archive_failed',
    'OCRError': 'err_ocr_failed',
}


def api_response(data=None, error=None, success=True):
    if error and 'type' in error:
        code = error.get('code') or ERROR_CODES.get(error['type'], 'err_generic')
        error = {**error, 'code': code, 'message': public_message(error.get('message') or '')}
    return jsonify({'success': success, 'data': data, 'error': error})

def output_name(path, kind, title=None):
    name = os.path.basename(path or '')
    if kind != 'convert' or not title:
        return name
    return os.path.splitext(title)[0] + os.path.splitext(name)[1]

def lifetime_hours(name):
    from ..utils.file_handler import get_file_type
    media = get_file_type(name) in ('audio', 'video')
    return current_app.config['MEDIA_UPLOAD_HOURS' if media else 'UPLOAD_HOURS']

def touch_file(file_id):
    job = conversion_jobs.get(file_id)
    if not job:
        return
    job['created_at'] = time.time()
    path = job.get('input_path')
    if path and os.path.exists(path):
        try:
            pdf_guard.refresh(path)
        except OSError:
            pass

def file_expiry(file_id):
    job = conversion_jobs.get(file_id) or {}
    path = job.get('input_path')
    hours = lifetime_hours(path or '')
    mtime = os.path.getmtime(path) if path and os.path.exists(path) else time.time()
    expires_at = mtime + hours * 3600
    return {'file_id': file_id, 'expires_at': int(expires_at * 1000), 'ttl_seconds': max(0, int(expires_at - time.time()))}

def register_upload(file_id, path, filename, owner=None):
    from ..utils.file_handler import get_file_type
    details = describe_file(filename)
    job = {
        'status': 'uploaded',
        'input_path': path,
        'original_filename': filename,
        'file_type': get_file_type(filename),
        'output_formats': details['output_formats'],
        'progress': 0,
    }
    if owner:
        job['owner'] = owner
    conversion_jobs[file_id] = job
    return uploaded_file(file_id, job)

def uploaded_file(file_id, job):
    return {
        'file_id': file_id,
        'filename': job['original_filename'],
        'file_type': job['file_type'],
        'size': os.path.getsize(job['input_path']),
        **describe_file(job['original_filename']),
    }

def register_result_file(path, filename=None, owner=None):
    from ..utils.file_handler import generate_file_id
    file_id = generate_file_id()
    register_upload(file_id, path, filename or os.path.basename(path), owner)
    return file_id

def finish_cancelled(job):
    from .websocket import emit_error
    job['status'] = 'cancelled'
    job['error_code'] = 'err_cancelled'
    registry.fail(job['job_id'], error_code='err_cancelled', cancelled=True)
    emit_error(job['job_id'], 'Cancelled')

def discard_partial(job):
    path = job.get('output_path')
    if path and job['status'] != 'completed' and os.path.isfile(path):
        try:
            os.remove(path)
        except OSError as error:
            logger.warning('Unfinished result could not be removed: %s', error)

def start_job(job, slots, work, *args):
    if job.get('output_path'):
        registry.expect(job['job_id'], job['output_path'])

    def run():
        if not slots.enter(lambda: bool(job.get('cancel_requested')), lambda position: job.update(waiting=position)):
            finish_cancelled(job)
            return
        job.pop('waiting', None)
        try:
            work(job, *args)
        finally:
            slots.leave()
            discard_partial(job)
    threading.Thread(target=run, daemon=True).start()

RESERVED_SECONDS = 24 * 3600
_reserved_outputs = {}
_reserved_lock = threading.Lock()

def unique_output_base(folder, base_name, suffix, extensions=('.pdf', '.zip', '.png', '.jpg')):
    now = time.time()
    with _reserved_lock:
        for key in [key for key, reserved_at in _reserved_outputs.items() if now - reserved_at > RESERVED_SECONDS]:
            del _reserved_outputs[key]
        first = '_'.join(filter(None, (base_name, suffix)))
        candidate, counter = first, 2
        while True:
            path = os.path.join(folder, candidate)
            key = os.path.normcase(path)
            if key not in _reserved_outputs and not any(os.path.exists(path + ext) for ext in extensions):
                _reserved_outputs[key] = now
                return path
            candidate = f'{first}_{counter}'
            counter += 1
