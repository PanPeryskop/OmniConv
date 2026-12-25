import json
import logging
import os
import time

from flask import Blueprint, Response, current_app, request, send_file

from .api_anki import failure
from .api_common import IDLE_STATUSES, api_response, conversion_jobs, output_name, register_upload
from ..services.anki_decks import decks
from ..services.database import database
from ..services.library import library
from ..services.finder import finder
from ..services.forms.profile import profiles
from ..services.invoices.accounts import accounts
from ..services.live_lecture import live_lectures
from ..services.recipes import recipes
from ..services.reviews import reviews
from ..services.saved_files import keep_copy
from ..services.scheduler import drop_old_indexes
from ..services import steps as engine
from ..services.step_jobs import step_jobs
from ..services.translation.memory import glossaries, translation_memory
from ..services.formats import open_targets
from ..services.job_registry import registry
from ..utils.client import client_id
from ..utils.cookies import delete_cookies
from ..utils.doc_cache import previews
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id, get_file_extension
from ..utils.local import is_local_request
from ..utils.zip_stream import zip_stream

logger = logging.getLogger(__name__)

jobs_bp = Blueprint('jobs', __name__)

MAX_ZIP_JOBS = 200


def not_found():
    return api_response(error={'type': 'NotFoundError', 'code': 'err_job_gone', 'message': 'Job not found'}, success=False), 404


def reopen_files(job_id):
    job = conversion_jobs.owned(job_id)
    ids = (job or {}).get('source_file_ids') or []
    sources = [conversion_jobs.owned(file_id) for file_id in ids]
    return ids if ids and all(source and os.path.isfile(source.get('input_path', '')) for source in sources) else []


def describe_job(job, deck_ids, stopped, listed):
    extras = {'open_in': open_targets(job['output_name']) if job['file_available'] else []}
    if job['kind'] == 'anki':
        extras['deck_id'] = job['src'] if job['src'] in deck_ids else None
    if job['kind'] == 'pdf' and job['status'] != 'running':
        extras['source_files'] = reopen_files(job['id'])
    if job['kind'] == 'steps' and job['status'] == 'running':
        active = conversion_jobs.get(job['id']) or {}
        extras.update(phase=active.get('phase'), starts_at=active.get('starts_at'))
    if job['status'] == 'completed' and job['id'] in listed:
        extras['reviews'] = listed[job['id']]
    if job['status'] == 'interrupted' and job['id'] in stopped:
        extras['kept'] = {key: stopped[job['id']][key] for key in ('done', 'total', 'size')}
    return {**job, **extras}


@jobs_bp.route('/jobs', methods=['GET'])
def list_jobs():
    owner = client_id()
    deck_ids = {deck['id'] for deck in decks.list(owner)}
    stopped, listed = step_jobs.stopped(owner), reviews.by_job(owner)
    return api_response(data={
        'jobs': [describe_job(job, deck_ids, stopped, listed) for job in registry.list(owner)],
        'retention_hours': registry.retention_seconds / 3600,
        'server_time': time.time(),
    })


def download_name(job, path):
    return output_name(job.get('output_name') or path, job['kind'], job['title'])


def cancel_download(job_id):
    from .sharepoint import JOBS as sharepoint_jobs
    from .youtube import JOBS as video_jobs
    for store in (video_jobs, sharepoint_jobs):
        job = store.get(job_id)
        if job is not None:
            job['cancel_requested'] = True
            return True
    return False


@jobs_bp.route('/jobs/zip', methods=['GET'])
def download_jobs_zip():
    owner = client_id()
    files = []
    for job_id in dict.fromkeys(request.args.get('ids', '').split(',')[:MAX_ZIP_JOBS]):
        job = registry.get(job_id, owner)
        path = job and job.get('output_path')
        if job and job['status'] == 'completed' and path and os.path.isfile(path):
            files.append((path, download_name(job, path)))
    if not files:
        return not_found()
    response = Response(zip_stream(files), mimetype='application/zip')
    response.headers.set('Content-Disposition', 'attachment', filename='OmniConv.zip')
    return response


@jobs_bp.route('/download/<job_id>', methods=['GET'])
@jobs_bp.route('/jobs/<job_id>/download', methods=['GET'])
def download_job(job_id):
    job = registry.get(job_id, client_id())
    path = job and job.get('output_path')
    if not job or job['status'] != 'completed' or not path or not os.path.isfile(path):
        return not_found()
    return send_file(path, as_attachment=True, download_name=download_name(job, path))


@jobs_bp.route('/jobs/<job_id>/open', methods=['POST'])
def open_job(job_id):
    job = registry.get(job_id, client_id())
    path = job and job.get('output_path')
    if not job or job['status'] != 'completed' or not path or not os.path.isfile(path):
        return not_found()
    file_id, name = generate_file_id(), download_name(job, path)
    target = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{file_id}.{get_file_extension(name)}')
    keep_copy(path, target)
    os.utime(target, None)
    return api_response(data=register_upload(file_id, target, name))


def cancel_job(job_id):
    active = conversion_jobs.get(job_id)
    if active is None:
        return cancel_download(job_id)
    active['cancel_requested'] = True
    worker = active.get('_worker')
    if worker is not None and hasattr(worker, 'cancel'):
        worker.cancel()
    return True


@jobs_bp.route('/jobs/<job_id>/resume', methods=['POST'])
def resume_job(job_id):
    from .api_steps import check_needs
    owner = client_id()
    kept = step_jobs.stopped(owner).get(job_id)
    if not kept:
        return not_found()
    try:
        check_needs(engine.checked_steps(json.loads(kept['steps'])))
        step_jobs.resume(job_id, owner)
    except CodedError as error:
        return failure(error)
    return api_response(data={'job_id': job_id, 'status': 'processing'})


@jobs_bp.route('/jobs/<job_id>', methods=['DELETE'])
def delete_job(job_id):
    owner = client_id()
    job = registry.get(job_id, owner)
    if not job:
        return not_found()
    if job['status'] == 'running':
        if not cancel_job(job_id):
            return api_response(error={'type': 'ConflictError', 'code': 'err_job_not_cancellable', 'message': 'This job cannot be cancelled'}, success=False), 409
        return api_response(data={'job_id': job_id, 'status': 'cancelling'})
    if job['status'] == 'interrupted':
        step_jobs.drop(job_id, owner)
    registry.delete(job_id, owner)
    reviews.clean()
    return api_response(data={'job_id': job_id, 'deleted': True})


def clear_jobs(running):
    owner = client_id()
    if running:
        for job_id in registry.running_jobs(owner):
            cancel_job(job_id)
        step_jobs.drop_all(owner)
    deleted = registry.delete_finished(owner, running)
    reviews.clean()
    return deleted


def clear_uploads():
    folder, removed = os.path.abspath(str(current_app.config['UPLOAD_FOLDER'])), 0
    for file_id, job in list(conversion_jobs.items()):
        if job.get('owner') != client_id() or job.get('status') not in IDLE_STATUSES:
            continue
        path = os.path.abspath(job.get('input_path') or '')
        conversion_jobs.pop(file_id, None)
        if os.path.dirname(path) == folder and os.path.isfile(path):
            previews.release(path)
            try:
                os.remove(path)
                removed += 1
            except OSError as error:
                logger.warning('Upload could not be removed: %s', error)
    return removed


@jobs_bp.route('/jobs', methods=['DELETE'])
def clear_job_list():
    return api_response(data={'deleted': clear_jobs(request.args.get('running') == '1')})


@jobs_bp.route('/data', methods=['DELETE'])
def clear_data():
    cleared = {'details': is_local_request() and profiles.clear(), 'accounts': is_local_request() and accounts.clear(), 'reviews': reviews.delete_all(client_id()), 'jobs': clear_jobs(True), 'decks': decks.delete_all(client_id()), 'library': library.delete_all(client_id()), 'recipes': recipes.delete_all(client_id()), 'live': live_lectures.delete_all(client_id()), 'glossaries': glossaries.delete_all(client_id()), 'translations': translation_memory.clear(client_id()), 'uploads': clear_uploads(), 'cookies': delete_cookies()}
    database.renew_copies()
    drop_old_indexes()
    finder.sync(client_id(), now=True)
    return api_response(data=cleared)
