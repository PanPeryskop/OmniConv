import contextlib
import logging
import os
import shutil
import time
import threading

from ..utils.doc_cache import previews
from .job_registry import registry

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ('pending', 'downloading', 'converting', 'compressing', 'processing')


def cleanup_job_store(store, upload_hours, result_hours):
    now = time.time()
    for job_id, job in list(store.items()):
        created_at = job.get('created_at')
        if created_at is None:
            job['created_at'] = now
            continue
        if job.get('status') in ACTIVE_STATUSES:
            continue
        hours = upload_hours(job.get('input_path') or '') if job.get('status') == 'uploaded' else result_hours
        if now - created_at > hours * 3600:
            store.pop(job_id, None)


def active_input_paths():
    from ..routes.api_common import conversion_jobs, IDLE_STATUSES
    return {
        os.path.normcase(os.path.abspath(job['input_path']))
        for job in list(conversion_jobs.values())
        if job.get('status') not in IDLE_STATUSES and job.get('input_path')
    }


def keep_sources_of_running_jobs():
    from ..routes.api_common import conversion_jobs, IDLE_STATUSES, touch_file
    for job in list(conversion_jobs.values()):
        if job.get('status') not in IDLE_STATUSES:
            for file_id in job.get('source_file_ids') or ():
                touch_file(file_id)


def fail_orphaned_jobs():
    from ..routes.api_common import conversion_jobs
    from ..routes.sharepoint import JOBS as sharepoint_jobs
    from ..routes.youtube import JOBS as video_jobs
    running = registry.running_ids()
    active = set(conversion_jobs) | set(video_jobs) | set(sharepoint_jobs)
    registry.fail_orphans(running - active)


def remove(path):
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    except OSError as e:
        logger.debug('Could not remove %s: %s', path, e)


def sweep_uploads(folder, hours, protected=frozenset()):
    if not folder or not os.path.exists(folder):
        return
    now = time.time()
    for path in (os.path.join(folder, name) for name in os.listdir(folder)):
        if os.path.normcase(os.path.abspath(path)) in protected:
            continue
        with contextlib.suppress(OSError):
            if now - os.path.getmtime(path) > hours(path) * 3600:
                remove(path)


def drop_unfinished_downloads(folder):
    from .video_downloader import WORK_PREFIX, active_folders
    if not folder or not os.path.exists(folder):
        return
    active = {os.path.normcase(os.path.abspath(path)) for path in active_folders()}
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name.startswith(WORK_PREFIX) and os.path.isdir(path) and os.path.normcase(os.path.abspath(path)) not in active:
            remove(path)


def run_cleanup(app):
    from ..routes.api_common import lifetime_hours
    from .reviews import reviews
    from .step_jobs import step_jobs
    previews.release()
    registry.cleanup_expired()
    step_jobs.clean()
    reviews.clean()
    with app.app_context():
        sweep_uploads(app.config.get('UPLOAD_FOLDER'), lifetime_hours, active_input_paths())
    drop_unfinished_downloads(app.config.get('OUTPUT_FOLDER'))


def drop_old_indexes():
    from ..routes.api_common import conversion_jobs
    from .anki_decks import decks
    from .doc_index import document_index
    from .finder import finder
    from .gathering.drafts import drafts
    from .library import library
    from .library_search import library_search
    document_index.forget_missing(set(conversion_jobs) | decks.saved_ids() | library.saved_ids())
    finder.clean()
    library_search.clean()
    drafts.clean()


def scheduled_cleanup(app):
    from ..routes.api_common import conversion_jobs, lifetime_hours
    from ..routes.sharepoint import JOBS as sharepoint_jobs, expire_cookies
    from ..routes.youtube import JOBS as video_jobs
    from .database import database
    from .ocr import OCRService
    from .search_models import search_models
    result_hours = max(app.config['UPLOAD_HOURS'], app.config['RESULT_RETENTION_HOURS'])
    steps = [lambda store=store: cleanup_job_store(store, lifetime_hours, result_hours)
             for store in (conversion_jobs, video_jobs, sharepoint_jobs)]
    for step in (keep_sources_of_running_jobs, *steps, fail_orphaned_jobs, OCRService.release_idle_rapid, search_models.release_idle, database.keep_copy, drop_old_indexes, lambda: expire_cookies(app), lambda: run_cleanup(app)):
        try:
            step()
        except Exception:
            logger.exception('Cleanup step failed')


def start_cleanup_scheduler(app):
    def cleanup_task():
        with app.app_context():
            while True:
                time.sleep(600)
                scheduled_cleanup(app)

    threading.Thread(target=cleanup_task, daemon=True, name='cleanup').start()
