import functools
import logging
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from ..utils.exceptions import ConversionError
from ..utils.processes import start_child, stop_tree
from .office_links import UnsafeDocument, check_old_sheets, clean_package, clean_slides, clean_streams
from .office_session import OfficeSession
from .open_docs import odf, rtf_tokens

logger = logging.getLogger(__name__)

WORD_FORMATS = ('docx', 'doc', 'odt', 'rtf')
SLIDE_FORMATS = ('pptx', 'ppt', 'odp')
SHEET_FORMATS = ('xlsx', 'xls', 'ods')
OFFICE_FORMATS = WORD_FORMATS + SLIDE_FORMATS + SHEET_FORMATS
OLD = {'doc': 'docx', 'ppt': 'pptx', 'xls': 'xlsx'}
OPEN = {'odt': 'docx', 'odp': 'pptx', 'ods': 'xlsx'}
MODERN = {**OLD, **OPEN, 'rtf': 'docx'}
SAVE_CODES = {'docx': 16, 'pptx': 24, 'xlsx': 51, ('word', 'pdf'): 17, ('powerpoint', 'pdf'): 32, ('excel', 'pdf'): 0}
PROGRAM_IDS = {'word': 'Word.Application', 'powerpoint': 'PowerPoint.Application', 'excel': 'Excel.Application'}
OLE_HEADER = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
RTF_HEADER = b'{\\rt'
MAX_UNPACKED = 2 * 1024 ** 3
MAX_TEXT_PART = 100 * 1024 ** 2
MAX_TEXT = 300 * 1024 ** 2
TEXT_PARTS = ('.xml', '.rels', '.html', '.xhtml', '.htm', '.opf', '.ncx', '.svg', '.css')
TIMEOUT = 300
IDLE_SECONDS = 6
SESSION_FILES = 25
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LIBREOFFICE_SETTINGS = '''<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
'''


class OfficeError(ConversionError):
    code = 'err_office_failed'


def extension(path):
    return Path(path).suffix.lower().lstrip('.')


def app_for(ext):
    return 'word' if ext in WORD_FORMATS else 'excel' if ext in SHEET_FORMATS else 'powerpoint'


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
    if ext in OLD:
        if head != OLE_HEADER:
            raise OfficeError('The file is damaged', code='err_office_damaged')
        return
    if ext == 'rtf':
        if not head.lstrip().startswith(RTF_HEADER):
            raise OfficeError('The file is damaged', code='err_office_damaged')
        return
    if head == OLE_HEADER:
        raise OfficeError('The file is password protected', code='err_office_password')
    check_size_of(path)


def check_size_of(path):
    try:
        with zipfile.ZipFile(path) as package:
            check_size(package)
    except zipfile.BadZipFile as error:
        raise OfficeError('The file is damaged', code='err_office_damaged') from error


def offline_copy(path, folder):
    copy = os.path.join(folder, f'source.{extension(path)}')
    try:
        if extension(path) == 'rtf':
            Path(copy).write_bytes(rtf_tokens.cleaned(Path(path).read_bytes()))
        elif extension(path) in OPEN:
            odf.clean_open(path, copy)
        elif extension(path) in OLD:
            shutil.copyfile(path, copy)
            {'doc': clean_streams, 'ppt': clean_slides, 'xls': check_old_sheets}[extension(path)](copy)
        else:
            clean_package(path, copy)
    except PermissionError as error:
        raise OfficeError('The file is password protected', code='err_office_password') from error
    except UnsafeDocument as error:
        raise OfficeError(str(error), code='err_office_unsafe') from error
    except (OSError, IndexError, struct.error, zipfile.BadZipFile) as error:
        raise OfficeError('The file is damaged', code='err_office_damaged') from error
    return copy


class OfficeRunner:
    def __init__(self):
        self.lock = threading.Lock()
        self.session = None
        self.timer = None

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
                    finished = self.run_office(engine, source, draft, SAVE_CODES[wanted] if wanted in SAVE_CODES else SAVE_CODES[engine, wanted], stopped)
            finally:
                self.lock.release()
                if self.session:
                    self.end_when_idle()
            if not finished:
                return None
            if not os.path.isfile(draft) or not os.path.getsize(draft):
                raise OfficeError('The program saved no file')
            shutil.copyfile(draft, target)
        return target

    def run_office(self, app, source, draft, code, stopped):
        if self.session and (self.session.app != app or not self.session.alive or self.session.used >= SESSION_FILES):
            self.end_session()
        for attempt in range(2):
            reused = self.session is not None
            session = self.session = self.session or OfficeSession(app)
            session.send(source, draft, code)
            answer = session.answer(TIMEOUT, stopped)
            if answer == 'DONE':
                return True
            self.end_session(force=not answer)
            if answer is None:
                return False
            if not answer:
                raise OfficeError('The program did not answer in time', code='err_office_timeout')
            if not reused:
                break
        logger.warning('%s could not convert a file: %s', app, answer[6:])
        raise OfficeError(answer[6:])

    def end_session(self, force=False):
        session, self.session = self.session, None
        if session:
            session.close(force)

    def end_when_idle(self):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(IDLE_SECONDS, self.close_idle)
        self.timer.daemon = True
        self.timer.start()

    def close_idle(self):
        if self.lock.acquire(blocking=False):
            try:
                self.end_session()
            finally:
                self.lock.release()

    def run_libreoffice(self, source, draft, wanted, folder, stopped):
        profile = Path(folder, 'profile')
        (profile / 'user').mkdir(parents=True)
        (profile / 'user' / 'registrymodifications.xcu').write_text(LIBREOFFICE_SETTINGS, 'utf-8')
        finished, output = self.watch([
            libreoffice_path(), '--headless', '--norestore', f'-env:UserInstallation={profile.as_uri()}',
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
            process = start_child(command, stdout=output, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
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
                stop_tree(process)
        return finished, Path(log).read_text('utf-8', 'replace')


OFFICE = OfficeRunner()


def to_pdf(path, target, stopped=None):
    return OFFICE.convert(path, target, stopped)


def modern_copy(path, folder, stopped=None):
    ext = extension(path)
    if ext not in MODERN:
        check_package(path)
        return path
    return OFFICE.convert(path, os.path.join(folder, f'{Path(path).stem}.{MODERN[ext]}'), stopped)
