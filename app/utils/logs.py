import contextlib
import os
import re
import threading

MAX_LOG_BYTES = 5 * 1024 * 1024
ANSI_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
ADDRESS_RE = re.compile(r'\b((?:https?|wss?|ftp)://)(?:[^\s/@"\'<>]*@)?([^\s/?#"\'<>()]+)[/?#][^\s"\'<>]*', re.I)
QUERY_RE = re.compile(r'("(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) [^\s?"]*)\?[^\s"]*')


def private_text(text):
    return QUERY_RE.sub(r'\1?…', ADDRESS_RE.sub(r'\1\2/…', ANSI_RE.sub('', text)))


class LogFile:
    def __init__(self, path, limit=MAX_LOG_BYTES):
        self.path = path
        self.limit = limit
        self._lock = threading.RLock()
        self._open()

    def _open(self):
        self._file = open(self.path, 'a', encoding='utf-8', buffering=1)
        self._size = os.path.getsize(self.path)

    def _rotate(self):
        self._file.close()
        try:
            os.replace(self.path, self.path + '.old')
        except OSError:
            self.limit *= 2
        self._open()

    def write(self, data):
        text = private_text(data)
        with self._lock:
            try:
                if self._size > self.limit:
                    self._rotate()
                self._file.write(text)
                self._size += len(text)
            except OSError:
                return len(data)
        return len(data)

    def flush(self):
        with self._lock, contextlib.suppress(OSError):
            self._file.flush()

    def fileno(self):
        return self._file.fileno()
