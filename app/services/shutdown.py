import time

from .office import OFFICE

STOP_SECONDS = 8


def active_jobs():
    from ..routes.api_common import IDLE_STATUSES, conversion_jobs
    from ..routes.sharepoint import JOBS as sharepoint_jobs
    from ..routes.youtube import JOBS as video_jobs
    finished = IDLE_STATUSES
    return [job for store in (conversion_jobs, video_jobs, sharepoint_jobs) for job in list(store.values()) if job.get('status') not in finished]


def stop_jobs(seconds=STOP_SECONDS):
    for job in active_jobs():
        job['cancel_requested'] = True
        worker = job.get('_worker')
        if hasattr(worker, 'cancel'):
            worker.cancel()
    until = time.monotonic() + seconds
    while active_jobs() and time.monotonic() < until:
        time.sleep(0.1)
    if OFFICE.session:
        OFFICE.end_session(force=True)
