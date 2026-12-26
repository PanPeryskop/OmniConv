import logging
import os

try:
    import msvcrt
except ImportError:
    msvcrt = None
    import fcntl

logger = logging.getLogger(__name__)

NAME = 'omniconv.lock'


class DataLock:
    def __init__(self):
        self.handle = None

    def take(self, folder):
        if self.handle:
            return True
        try:
            os.makedirs(folder, exist_ok=True)
            handle = open(os.path.join(folder, NAME), 'a+b')
        except OSError:
            logger.warning('The data folder cannot be reserved, so a second program would not be noticed', exc_info=True)
            return True
        try:
            if msvcrt:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            handle.close()
            return False
        except OSError:
            logger.warning('This disk does not support locks, so a second program would not be noticed', exc_info=True)
        self.handle = handle
        return True

    def release(self):
        if self.handle:
            self.handle.close()
            self.handle = None


data_lock = DataLock()
