import functools
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from ..utils.exceptions import ConversionError

logger = logging.getLogger(__name__)

WORD_FORMATS = ('docx', 'doc')
SLIDE_FORMATS = ('pptx', 'ppt')
OFFICE_FORMATS = WORD_FORMATS + SLIDE_FORMATS
MODERN = {'doc': 'docx', 'ppt': 'pptx'}
SAVE_CODES = {'docx': 16, 'pptx': 24, ('word', 'pdf'): 17, ('powerpoint', 'pdf'): 32}
PROGRAM_IDS = {'word': 'Word.Application', 'powerpoint': 'PowerPoint.Application'}
SCRIPT = Path(__file__).with_name('office_export.ps1')
OLE_HEADER = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
MAX_UNPACKED = 2 * 1024 ** 3
MAX_TEXT_PART = 100 * 1024 ** 2
MAX_TEXT = 300 * 1024 ** 2
TEXT_PARTS = ('.xml', '.rels', '.html', '.xhtml', '.htm', '.opf', '.ncx', '.svg', '.css')
TIMEOUT = 300
CLOSE_SECONDS = 8
PROCESSES = ('WINWORD.EXE', 'POWERPNT.EXE')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LINK_RE = re.compile(rb'<Relationship\b[^>]*?TargetMode\s*=\s*["\']External["\'][^>]*?>', re.S)
TARGET_RE = re.compile(rb'(\bTarget\s*=\s*)(["\']).*?\2', re.S)
NOWHERE = rb'\1"http://127.0.0.1:9/"'


class OfficeError(ConversionError):
    code = 'err_office_failed'


def extension(path):
    return Path(path).suffix.lower().lstrip('.')


def app_for(ext):
    return 'word' if ext in WORD_FORMATS else 'powerpoint'


def has_program(name):
    if sys.platform != 'win32':
        return False
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf'{PROGRAM_IDS[name]}\CLSID'))
        return True
    except OSError:
        return False


@functools.lru_cache(maxsize=1)
def libreoffice_path():
    folders = [os.environ.get(name) for name in ('PROGRAMFILES', 'PROGRAMFILES(X86)')]
    places = [Path(folder, 'LibreOffice', 'program', 'soffice.exe') for folder in folders if folder]
    return shutil.which('soffice') or next((str(path) for path in places if path.is_file()), None)


def engine_for(ext):
    if ext not in OFFICE_FORMATS:
        return None
    return app_for(ext) if has_program(app_for(ext)) else 'libreoffice' if libreoffice_path() else None


def check_size(package, part=MAX_TEXT_PART, total=MAX_TEXT):
    items = package.infolist()
    texts = [item.file_size for item in items if item.filename.lower().endswith(TEXT_PARTS)]
    if sum(item.file_size for item in items) > MAX_UNPACKED or sum(texts) > total or max(texts, default=0) > part:
        raise OfficeError('The file unpacks to too much data', code='err_document_too_large')


def check_package(path):
    ext = extension(path)
    with open(path, 'rb') as handle:
        head = handle.read(8)
    if ext in MODERN:
        if head != OLE_HEADER:
            raise OfficeError('The file is damaged', code='err_office_damaged')
        return
    if head == OLE_HEADER:
        raise OfficeError('The file is password protected', code='err_office_password')
    try:
        with zipfile.ZipFile(path) as package:
            check_size(package)
    except zipfile.BadZipFile as error:
        raise OfficeError('The file is damaged', code='err_office_damaged') from error


def without_remote_parts(rels):
    def clean(match):
        link = match[0]
        return link if re.search(rb'/hyperlink["\']', link) else TARGET_RE.sub(NOWHERE, link, count=1)

    return LINK_RE.sub(clean, rels)


def offline_copy(path, folder):
    copy = os.path.join(folder, f'source.{extension(path)}')
    if extension(path) in MODERN:
        shutil.copyfile(path, copy)
        return copy
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(copy, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as target:
        for item in source.infolist():
            data = source.read(item)
            target.writestr(item.filename, without_remote_parts(data) if item.filename.endswith('.rels') else data)
    return copy


class OfficeRunner:
    def __init__(self):
        self.lock = threading.Lock()

    def convert(self, path, target, stopped=None):
        ext, wanted = extension(path), extension(target)
        engine = engine_for(ext)
        if not engine:
            raise OfficeError('Microsoft Office or LibreOffice is needed', code='err_office_missing')
        check_package(path)
        with tempfile.TemporaryDirectory(prefix='omniconv_office_', ignore_cleanup_errors=True) as folder:
            source, draft = offline_copy(path, folder), os.path.join(folder, f'result.{wanted}')
            while not self.lock.acquire(timeout=0.3):
                if stopped and stopped():
                    return None
            try:
                if engine == 'libreoffice':
                    finished = self.run_libreoffice(source, draft, wanted, folder, stopped)
                else:
                    finished = self.run_office(engine, source, draft, SAVE_CODES.get(wanted) or SAVE_CODES[engine, wanted], folder, stopped)
            finally:
                self.lock.release()
            if not finished:
                return None
            if not os.path.isfile(draft) or not os.path.getsize(draft):
                raise OfficeError('The program saved no file')
            shutil.copyfile(draft, target)
        return target

    def run_office(self, app, source, draft, code, folder, stopped):
        command = [
            'powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(SCRIPT),
            '-App', app, '-Source', source, '-Target', draft, '-Format', str(code),
        ]
        finished, output = self.watch(command, folder, stopped)
        lines = output.splitlines()
        self.close([int(line[4:]) for line in lines if line.startswith('PID ') and line[4:].isdigit()], CLOSE_SECONDS if finished else 0)
        if finished is None:
            return False
        if not finished:
            raise OfficeError('The program did not answer in time', code='err_office_timeout')
        error = next((line[6:] for line in lines if line.startswith('ERROR ')), None)
        if error or 'DONE' not in lines:
            logger.warning('%s could not convert a file: %s', app, error)
            raise OfficeError(error or 'The program reported an error')
        return True

    def run_libreoffice(self, source, draft, wanted, folder, stopped):
        profile = Path(folder, 'profile').as_uri()
        finished, output = self.watch([
            libreoffice_path(), '--headless', '--norestore', f'-env:UserInstallation={profile}',
            '--convert-to', wanted, '--outdir', folder, source,
        ], folder, stopped)
        if finished is None:
            return False
        if not finished:
            raise OfficeError('The program did not answer in time', code='err_office_timeout')
        made = os.path.join(folder, f'source.{wanted}')
        if not os.path.isfile(made):
            raise OfficeError(output.strip()[-200:] or 'LibreOffice saved no file')
        os.replace(made, draft)
        return True

    @staticmethod
    def watch(command, folder, stopped):
        log = os.path.join(folder, 'log.txt')
        with open(log, 'wb') as output:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            finished, until = True, time.monotonic() + TIMEOUT
            try:
                while process.poll() is None:
                    if stopped and stopped():
                        finished = None
                        break
                    if time.monotonic() > until:
                        finished = False
                        break
                    time.sleep(0.15)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        return finished, Path(log).read_text('utf-8', 'replace')

    @staticmethod
    def still_open(number):
        listed = subprocess.run(['tasklist', '/FI', f'PID eq {number}', '/NH'], capture_output=True, text=True, errors='replace', creationflags=NO_WINDOW).stdout
        return any(name in listed.upper() for name in PROCESSES)

    def close(self, numbers, patience):
        until = time.monotonic() + patience
        for number in numbers:
            while self.still_open(number):
                if time.monotonic() >= until:
                    logger.warning('Closing an Office process that did not end: %s', number)
                    subprocess.run(['taskkill', '/PID', str(number), '/F'], capture_output=True, creationflags=NO_WINDOW)
                    break
                time.sleep(0.5)


OFFICE = OfficeRunner()


def to_pdf(path, target, stopped=None):
    return OFFICE.convert(path, target, stopped)


def modern_copy(path, folder, stopped=None):
    ext = extension(path)
    if ext not in MODERN:
        check_package(path)
        return path
    return OFFICE.convert(path, os.path.join(folder, f'{Path(path).stem}.{MODERN[ext]}'), stopped)
