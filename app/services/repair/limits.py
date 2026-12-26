import time

from ...utils.exceptions import CodedError

MAX_FILE = 1024 ** 3
MAX_UNPACKED = 2 * 1024 ** 3
MAX_PART = 100 * 1024 ** 2
MAX_PARTS = 10_000
MAX_DEPTH = 200
MAX_OBJECTS = 500_000
MAX_SECONDS = 300
MAX_FILM_SECONDS = 4 * 3600


class Budget:
    def __init__(self, unpacked=None, seconds=None):
        self.left = MAX_UNPACKED if unpacked is None else unpacked
        self.until = time.monotonic() + (MAX_SECONDS if seconds is None else seconds)

    def spend(self, count):
        self.left -= count
        if self.left < 0:
            raise CodedError('err_repair_too_large', 'The file unpacks to too much data')
        self.check_time()

    def check_time(self):
        if time.monotonic() > self.until:
            raise CodedError('err_repair_slow', 'The repair took too long')
