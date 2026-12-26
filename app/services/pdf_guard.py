import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from pathlib import Path

from ..utils.exceptions import CodedError
from ..utils.processes import NO_WINDOW, limit_memory, start_child, stop_tree
from .worker import close_pipes, read_lines

logger = logging.getLogger(__name__)

WORKER = Path(__file__).parents[1] / 'workers' / 'pdf_look.py'
LOOK_SECONDS = 8
ENOUGH_SECONDS = 1.5
MOVING_SECONDS = 1
STUCK_SECONDS = 45
START_SECONDS = 60
IDLE_SECONDS = 120
MOST_MEMORY = 1536 * 1024 ** 2
MOST_KEPT = 500
TRIES = 2


class LookFailed(Exception):
    pass


@dataclass(eq=False)
class Look:
    path: str
    done: threading.Event = field(default_factory=threading.Event)
    begun: float = 0.0
    moved: float = 0.0
    bad: str = ''

    def goes_well(self, now):
        return bool(self.moved) and now - self.begun > ENOUGH_SECONDS and now - self.moved < MOVING_SECONDS


def identity(path):
    stat = os.stat(path)
    return os.path.normcase(os.path.abspath(path)), stat.st_size, stat.st_mtime_ns


class PdfGuard:
    def __init__(self):
        self.folder = None
        self.changed = threading.Condition()
        self.looks, self.waiting = OrderedDict(), deque()
        self.thread = self.process = self.lines = None

    def init_app(self, app):
        self.folder = os.path.normcase(os.path.abspath(app.config['UPLOAD_FOLDER'])) + os.sep

    def is_foreign(self, path):
        return self.folder is not None and os.path.normcase(os.path.abspath(path)).startswith(self.folder) and os.path.isfile(path)

    def expect(self, path, first=False):
        if not self.is_foreign(path):
            return None
        key = identity(path)
        with self.changed:
            look = self.looks.get(key)
            if look is None:
                look = self.looks[key] = Look(key[0])
                self.waiting.append(look)
                while len(self.looks) > MOST_KEPT:
                    self.looks.popitem(last=False)
            if first and look in self.waiting and self.waiting[0] is not look:
                self.waiting.remove(look)
                self.waiting.appendleft(look)
            if self.waiting and (self.thread is None or not self.thread.is_alive()):
                self.thread = threading.Thread(target=self.work, daemon=True, name='pdf-guard')
                self.thread.start()
            self.changed.notify_all()
        return look

    def ensure(self, path):
        try:
            look = self.expect(path, first=True)
        except OSError:
            return
        while look and not look.done.wait(0.05):
            if look.goes_well(time.monotonic()):
                break
        if look and look.bad:
            raise CodedError('err_pdf_damaged' if look.path.endswith('.pdf') else 'err_office_damaged', f'Reading this file stops the reader ({look.bad})')

    def refresh(self, path):
        with self.changed:
            look = self.looks.pop(identity(path), None)
            os.utime(path, None)
            if look:
                self.looks[identity(path)] = look

    def next_look(self):
        with self.changed:
            if not self.waiting:
                self.changed.wait(IDLE_SECONDS)
            if self.waiting:
                return self.waiting.popleft()
            self.stop()
            self.thread = None
            return None

    def work(self):
        while look := self.next_look():
            try:
                self.examine(look)
            except Exception as error:
                logger.warning('A file could not be looked at first: %s', error)
                self.stop()
            finally:
                look.done.set()

    def examine(self, look):
        for left in reversed(range(TRIES)):
            self.start()
            look.begun, look.moved = time.monotonic(), 0.0
            self.process.stdin.write(json.dumps({'path': look.path, 'seconds': LOOK_SECONDS}) + '\n')
            self.process.stdin.flush()
            try:
                while self.answer(STUCK_SECONDS) != 'done':
                    look.moved = time.monotonic()
                return
            except LookFailed as problem:
                self.stop()
                if not os.path.isfile(look.path):
                    return
                if str(problem) == 'stuck' or not left:
                    look.bad = str(problem)
                    logger.warning('A damaged file was stopped before it could close the program (%s)', problem)
                    return

    def answer(self, seconds):
        try:
            line = self.lines.get(timeout=seconds)
        except queue.Empty:
            raise LookFailed('stuck') from None
        if line is None:
            raise LookFailed('crash')
        return json.loads(line)['event']

    def start(self):
        if self.process and self.process.poll() is None:
            return
        self.stop()
        self.process = start_child(
            [sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', creationflags=NO_WINDOW, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        limit_memory(self.process, MOST_MEMORY)
        self.lines = queue.Queue()
        threading.Thread(target=read_lines, args=(self.process, self.lines), daemon=True).start()
        try:
            self.answer(START_SECONDS)
        except LookFailed as error:
            self.stop()
            raise OSError('The reader did not start') from error

    def stop(self):
        process, self.process = self.process, None
        if process:
            stop_tree(process)
            close_pipes(process)


pdf_guard = PdfGuard()
