import functools
import threading

lock = threading.RLock()


def one_at_a_time(function):
    @functools.wraps(function)
    def run(*args, **kwargs):
        with lock:
            return function(*args, **kwargs)
    return run
