import threading

HEAVY_JOBS = 2
LIGHT_JOBS = 4

heavy_slots = threading.Semaphore(HEAVY_JOBS)
light_slots = threading.Semaphore(LIGHT_JOBS)


def wait_for_slot(semaphore, is_cancelled):
    while not semaphore.acquire(timeout=1):
        if is_cancelled():
            return False
    return True
