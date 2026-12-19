import logging
import os
import shutil
import time
import threading

from ..utils.doc_cache import previews
from .job_registry import registry

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ('pending', 'downloading', 'converting', 'compressing', 'processing')


def cleanup_job_store(store, idle_hours, result_hours):
    now = time.time()
    for job_id, job in list(store.items()):
        created_at = job.get('created_at')
        if created_at is None:
            job['created_at'] = now
            continue
        if job.get('status') in ACTIVE_STATUSES:
            continue
        hours = idle_hours if job.get('status') == 'uploaded' else result_hours
        if now - created_at > hours * 3600:
            store.pop(job_id, None)


def active_input_paths():
    from ..routes.api_common import conversion_jobs, IDLE_STATUSES
    return {
        os.path.normcase(os.path.abspath(job['input_path']))
        for job in list(conversion_jobs.values())
        if job.get('status') not in IDLE_STATUSES and job.get('input_path')
    }


def fail_orphaned_jobs():
    from ..routes.api_common import conversion_jobs
    from ..routes.sharepoint import JOBS as sharepoint_jobs
    from ..routes.youtube import JOBS as video_jobs
    running = registry.running_ids()
    active = set(conversion_jobs) | set(video_jobs) | set(sharepoint_jobs)
    registry.fail_orphans(running - active)


def sweep_folder(folder, max_age_seconds, protected=frozenset()):
    if not folder or not os.path.exists(folder):
        return
    now = time.time()
    for filename in os.listdir(folder):
        path = os.path.join(folder, filename)
        if os.path.normcase(os.path.abspath(path)) in protected:
            continue
        try:
            if now - os.path.getmtime(path) <= max_age_seconds:
                continue
            if os.path.isfile(path):
                os.remove(path)
            elif os.path.isdir(path):
                shutil.rmtree(path)
        except OSError as e:
            logger.debug('Could not remove %s: %s', path, e)


def run_cleanup(app):
    max_age = app.config.get('CLEANUP_AFTER_HOURS', 1) * 3600
    previews.release()
    registry.cleanup_expired()
    sweep_folder(app.config.get('UPLOAD_FOLDER'), max_age, active_input_paths())
    from .video_downloader import active_folders
    protected = registry.protected_paths() | {os.path.normcase(os.path.abspath(path)) for path in active_folders()}
    sweep_folder(app.config.get('OUTPUT_FOLDER'), max_age, protected)


def drop_old_indexes():
    from ..routes.api_common import conversion_jobs
    from .anki_decks import decks
    from .doc_index import document_index
    from .library import library
    document_index.forget_missing(set(conversion_jobs) | decks.saved_ids() | library.saved_ids())


def scheduled_cleanup(app):
    from ..routes.api_common import conversion_jobs
    from ..routes.sharepoint import JOBS as sharepoint_jobs, expire_cookies
    from ..routes.youtube import JOBS as video_jobs
    from .ocr import OCRService
    from .search_models import search_models
    hours = app.config.get('CLEANUP_AFTER_HOURS', 1)
    result_hours = max(hours, app.config.get('RESULT_RETENTION_HOURS', hours))
    steps = [lambda store=store: cleanup_job_store(store, hours, result_hours)
             for store in (conversion_jobs, video_jobs, sharepoint_jobs)]
    for step in (*steps, fail_orphaned_jobs, OCRService.release_idle_rapid, search_models.release_idle, drop_old_indexes, lambda: expire_cookies(app), lambda: run_cleanup(app)):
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
