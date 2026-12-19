import os
import threading
import time
from flask import jsonify, current_app, has_request_context, request

from ..services.formats import describe_file
from ..services.job_registry import registry
from ..utils.client import client_id
from ..utils.exceptions import public_message
from ..utils.slots import wait_for_slot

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


def api_response(data=None, error=None, success=True):
    if error and error.get('message'):
        error = {**error, 'message': public_message(error['message'])}
    return jsonify({'success': success, 'data': data, 'error': error})

def touch_file(file_id):
    job = conversion_jobs.get(file_id)
    if not job:
        return
    job['created_at'] = time.time()
    path = job.get('input_path')
    if path and os.path.exists(path):
        try:
            os.utime(path, None)
        except OSError:
            pass

def file_expiry(file_id):
    job = conversion_jobs.get(file_id) or {}
    path = job.get('input_path')
    hours = current_app.config.get('CLEANUP_AFTER_HOURS', 1)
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
    return {
        'file_id': file_id,
        'filename': filename,
        'file_type': job['file_type'],
        'size': os.path.getsize(path),
        **details,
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

def start_job(job, slots, work, *args):
    def run():
        if not slots.acquire(blocking=False):
            job['waiting'] = True
            if not wait_for_slot(slots, lambda: bool(job.get('cancel_requested'))):
                finish_cancelled(job)
                return
            job.pop('waiting')
        try:
            work(job, *args)
        finally:
            slots.release()
    threading.Thread(target=run, daemon=True).start()

_reserved_outputs = set()
_reserved_lock = threading.Lock()

def unique_output_base(folder, base_name, suffix, extensions=('.pdf', '.zip', '.png', '.jpg')):
    with _reserved_lock:
        candidate = f"{base_name}_{suffix}"
        counter = 2
        while True:
            path = os.path.join(folder, candidate)
            key = os.path.normcase(path)
            if key not in _reserved_outputs and not any(os.path.exists(path + ext) for ext in extensions):
                _reserved_outputs.add(key)
                return path
            candidate = f"{base_name}_{suffix}_{counter}"
            counter += 1
