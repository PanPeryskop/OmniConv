import logging
import sqlite3
import time

from .editor_tasks import TASKS
from .live_lecture import live_lectures
from .office import OFFICE

logger = logging.getLogger(__name__)

STOP_SECONDS = 8
LONGEST_WORK = 24 * 3600


def active_jobs():
    from ..routes.api_common import IDLE_STATUSES, conversion_jobs
    from ..routes.sharepoint import JOBS as sharepoint_jobs
    from ..routes.youtube import JOBS as video_jobs
    finished = IDLE_STATUSES
    return [job for store in (conversion_jobs, video_jobs, sharepoint_jobs) for job in list(store.values()) if job.get('status') not in finished and job.get('night') != 'waiting']


def unfinished_work():
    from ..routes.api_common import conversion_jobs
    running = active_jobs()
    started = sum(job.get('night') == 'started' for job in running)
    waiting = sum(job.get('night') == 'waiting' and job.get('status') == 'processing' for job in list(conversion_jobs.values()))
    return {'stopped': len(running) - started + len(TASKS.active()), 'live': live_lectures.being_recorded(), 'night_started': started, 'night_waiting': waiting}


def needs_computer():
    now = time.time()
    return bool(TASKS.active() or live_lectures.being_recorded() or any(now - job.get('created_at', now) < LONGEST_WORK or job.get('night') for job in active_jobs()))


def stop_jobs(seconds=STOP_SECONDS):
    from .job_registry import registry
    from .step_jobs import step_jobs
    step_jobs.keep_night_jobs()
    for job in active_jobs():
        job['cancel_requested'] = True
        worker = job.get('_worker')
        if hasattr(worker, 'cancel'):
            worker.cancel()
    for task in TASKS.active():
        TASKS.cancel(task.owner, task.id)
    live_lectures.stop_listening()
    until = time.monotonic() + seconds
    while active_jobs() and time.monotonic() < until:
        time.sleep(0.1)
    try:
        for job_id in registry.running_ids():
            registry.fail(job_id, error_code='err_cancelled', cancelled=True)
    except sqlite3.Error:
        logger.warning('The list of jobs could not be updated before closing', exc_info=True)
    if OFFICE.session:
        OFFICE.end_session(force=True)
