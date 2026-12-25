import functools
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ...utils.exceptions import ConversionError
from ...utils.processes import start_child, stop_tree

logger = logging.getLogger(__name__)

PROGRAMS = ('msedge.exe', 'chrome.exe')
PLACES = (('Microsoft', 'Edge', 'Application', 'msedge.exe'), ('Google', 'Chrome', 'Application', 'chrome.exe'))
COMMANDS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'microsoft-edge')
MAC_PLACES = ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TIMEOUT = 180
SETTINGS = (
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--disable-component-update', '--disable-default-apps', '--mute-audio', '--no-pdf-header-footer',
    '--host-resolver-rules=MAP * ~NOTFOUND', '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=<-loopback>',
)
LOCK = threading.Lock()


def registered():
    if sys.platform != 'win32':
        return []
    import winreg
    found = []
    for program in PROGRAMS:
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                found.append(winreg.QueryValue(root, rf'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{program}').strip('"'))
            except OSError:
                continue
    folders = [os.environ.get(name) for name in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA')]
    return found + [os.path.join(folder, *place) for place in PLACES for folder in folders if folder]


@functools.lru_cache(maxsize=1)
def browser_path():
    commands = [shutil.which(command) for command in COMMANDS] if sys.platform != 'win32' else []
    return next((path for path in (*registered(), *commands, *MAC_PLACES) if path and os.path.isfile(path)), None)


def print_page(page, target, stopped=lambda: False):
    program = browser_path()
    if not program:
        return False
    while not LOCK.acquire(timeout=0.3):
        if stopped():
            return None
    try:
        with tempfile.TemporaryDirectory(prefix='omniconv_page_', ignore_cleanup_errors=True) as folder:
            source, draft = Path(folder, 'page.html'), Path(folder, 'page.pdf')
            source.write_text(page, 'utf-8')
            finished = run([program, *SETTINGS, f'--user-data-dir={Path(folder, "profile")}', f'--print-to-pdf={draft}', source.as_uri()], stopped)
            if finished is None:
                return None
            if not finished:
                raise ConversionError('The browser did not answer in time', code='err_page_timeout')
            if not draft.is_file() or draft.read_bytes()[:5] != b'%PDF-':
                logger.warning('The browser printed no page')
                return False
            shutil.copyfile(draft, target)
            return True
    finally:
        LOCK.release()


def run(command, stopped):
    process = start_child(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    until = time.monotonic() + TIMEOUT
    try:
        while process.poll() is None:
            if stopped():
                return None
            if time.monotonic() > until:
                return False
            time.sleep(0.1)
        return True
    finally:
        stop_tree(process)
