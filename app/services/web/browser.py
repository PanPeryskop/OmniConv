import functools
import logging
import os
import secrets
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
FORMULAS = Path(__file__).parents[2] / 'static' / 'vendor' / 'mathjax' / 'tex-svg.js'
FORMULA_SETTINGS = "MathJax = { tex: { inlineMath: [['\\\\(', '\\\\)']] }, svg: { fontCache: 'local' }, options: { ignoreHtmlClass: 'formulas-off', enableMenu: false, enableAssistiveMml: false, enableSpeech: false, enableBraille: false, enableExplorer: false } };"
FIT_TABLES = "addEventListener('load', () => document.querySelectorAll('.output table').forEach(table => { if (table.scrollWidth > 670) table.style.setProperty('--fit', Math.max(0.3, 670 / table.scrollWidth).toFixed(3)); }));"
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


def with_browser(page, arguments, result, stopped):
    program = browser_path()
    if not program:
        return False
    while not LOCK.acquire(timeout=0.3):
        if stopped():
            return None
    try:
        with tempfile.TemporaryDirectory(prefix='omniconv_page_', ignore_cleanup_errors=True) as folder:
            source, draft = Path(folder, 'page.html'), Path(folder, 'result')
            source.write_text(page, 'utf-8')
            command = [program, *SETTINGS, f'--user-data-dir={Path(folder, "profile")}', *arguments(draft), source.as_uri()]
            finished = run(command, draft, stopped)
            if finished is None:
                return None
            if not finished:
                raise ConversionError('The browser did not answer in time', code='err_page_timeout')
            return result(draft)
    finally:
        LOCK.release()


def print_page(page, target, stopped=lambda: False):
    def keep(draft):
        made = draft.with_suffix('.pdf')
        if not made.is_file() or not made.read_bytes().startswith(b'%PDF-'):
            logger.warning('The browser printed no page')
            return False
        shutil.copyfile(made, target)
        return True

    return with_browser(page, lambda draft: [f'--print-to-pdf={draft.with_suffix(".pdf")}'], keep, stopped)


def prepared(page, formulas, stopped=lambda: False):
    from .page_copy import POLICY
    mark = secrets.token_hex(16)
    drawing = f'<script nonce="{mark}">{FORMULA_SETTINGS}</script><script nonce="{mark}" src="{FORMULAS.as_uri()}"></script>' if formulas else ''
    scripts = f'{drawing}<script nonce="{mark}">{FIT_TABLES}</script></head>'
    page = page.replace(POLICY, f"{POLICY}; script-src 'nonce-{mark}'", 1).replace('</head>', scripts, 1)

    def keep(draft):
        made = draft.read_text('utf-8', 'replace')
        return made if ('<mjx-container' in made or not formulas) and '</html>' in made else ''

    return with_browser(page, lambda draft: ['--virtual-time-budget=20000', '--window-size=720,1000', '--dump-dom'], keep, stopped)


def run(command, output, stopped):
    with open(output, 'wb') as handle:
        process = start_child(command, stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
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
