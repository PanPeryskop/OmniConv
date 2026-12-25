import base64
import ctypes
import json
import logging
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

SCRIPT = Path(__file__).with_name('office_export.ps1')
PROCESSES = ('WINWORD.EXE', 'POWERPNT.EXE', 'EXCEL.EXE')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
CLOSE_SECONDS = 8
MAIN_WINDOWS = ('OpusApp', 'PPTFrameClass', 'XLMAIN')


def still_open(number):
    listed = subprocess.run(['tasklist', '/FI', f'PID eq {number}', '/NH'], capture_output=True, text=True, errors='replace', creationflags=NO_WINDOW).stdout
    return any(name in listed.upper() for name in PROCESSES)


def shown_programs():
    if sys.platform != 'win32':
        return set()
    from ctypes import wintypes
    user32, found = ctypes.WinDLL('user32'), set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        name, number = ctypes.create_unicode_buffer(64), wintypes.DWORD()
        if user32.IsWindowVisible(window) and user32.GetClassNameW(window, name, 64) and name.value in MAIN_WINDOWS:
            user32.GetWindowThreadProcessId(window, ctypes.byref(number))
            found.add(number.value)
        return True

    user32.EnumWindows(look, 0)
    return found


def close_programs(numbers, patience):
    until = time.monotonic() + patience
    for number in numbers:
        while still_open(number):
            if number in shown_programs():
                logger.info('An Office program was left open, because someone is using it')
                break
            if time.monotonic() >= until:
                logger.warning('Closing an Office process that did not end: %s', number)
                subprocess.run(['taskkill', '/PID', str(number), '/F'], capture_output=True, creationflags=NO_WINDOW)
                break
            time.sleep(0.5)


class OfficeSession:
    def __init__(self, app):
        self.app = app
        self.used = 0
        self.programs = []
        self.kept = False
        self.answers = queue.Queue()
        self.process = subprocess.Popen(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(SCRIPT), '-App', app],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=NO_WINDOW,
        )
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        with self.process.stdout as lines:
            for line in map(str.strip, lines):
                if line.startswith('PID ') and line[4:].isdigit():
                    self.programs.append(int(line[4:]))
                elif line == 'KEEP':
                    self.kept = True
                elif line == 'DONE' or line.startswith('ERROR '):
                    self.answers.put(line)
                elif line:
                    logger.warning('Office: %s', line)
        self.answers.put('ERROR The program closed unexpectedly')

    @property
    def alive(self):
        return self.process.poll() is None

    def send(self, source, target, code):
        self.used += 1
        task = json.dumps({'source': source, 'target': target, 'format': code})
        try:
            self.process.stdin.write(base64.b64encode(task.encode()).decode() + '\n')
            self.process.stdin.flush()
        except OSError:
            logger.warning('The Office helper is no longer running')

    def answer(self, timeout, stopped):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if stopped and stopped():
                return None
            try:
                return self.answers.get(timeout=0.15)
            except queue.Empty:
                continue
        return ''

    def close(self, force=False):
        if force:
            self.process.kill()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=CLOSE_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=2)
        if not self.kept:
            close_programs(self.programs, 0 if force else CLOSE_SECONDS)
