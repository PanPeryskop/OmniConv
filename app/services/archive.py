import bz2
import gzip
import lzma
import os
import tarfile
import uuid
import zipfile
import zlib
from pathlib import PurePosixPath
from typing import Any, Dict, List, Tuple

from ..utils.exceptions import shortage_code
from ..utils.file_handler import get_file_extension, get_file_type
from ..utils.remote import check_free_space
from .formats import TRANSLATE_ONLY

MAX_FILES = 500
ONLY_TRANSLATED = {extension for names in TRANSLATE_ONLY.values() for extension in names}
MAX_TOTAL_BYTES = 4 * 1024 ** 3
MAX_RATIO = 200
RATIO_FREE_BYTES = 64 * 1024 ** 2
CHUNK = 1024 * 1024
PACKED = ((b'\x1f\x8b', '.gz', gzip.open), (b'BZh', '.bz2', bz2.open), (b'\xfd7zXZ', '.xz', lzma.open))


class ArchiveError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _Budget:
    def __init__(self, archive_size: int):
        self.archive_size = max(1, archive_size)
        self.total = 0
        self.skipped = 0

    def add(self, count: int, skipped: bool = False):
        self.total += 0 if skipped else count
        self.skipped += count if skipped else 0
        unpacked = self.total + self.skipped
        too_dense = unpacked > RATIO_FREE_BYTES and unpacked / self.archive_size > MAX_RATIO
        if self.total > MAX_TOTAL_BYTES or too_dense:
            raise ArchiveError('err_archive_too_large', 'The archive unpacks to too much data')


def _base_name(member: str) -> str:
    return PurePosixPath(member.replace('\\', '/')).name


def _wanted(member: str) -> bool:
    parts = PurePosixPath(member.replace('\\', '/')).parts
    return bool(parts) and '__MACOSX' not in parts and not parts[-1].startswith('.')


def _copy(source, folder: str, name: str, budget: _Budget) -> Dict[str, Any]:
    file_id = str(uuid.uuid4())
    extension = get_file_extension(name)
    path = os.path.join(folder, f'{file_id}.{extension}')
    try:
        with open(path, 'wb') as out:
            while chunk := source.read(CHUNK):
                budget.add(len(chunk))
                out.write(chunk)
    except BaseException:
        if os.path.exists(path):
            os.remove(path)
        raise
    return {'file_id': file_id, 'path': path, 'name': name}


def _zip_members(path: str):
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if not info.is_dir():
                if info.flag_bits & 1:
                    raise ArchiveError('err_archive_password', 'The archive is password protected')
                yield info.filename, 0, lambda info=info: archive.open(info)


def _tar_members(path: str):
    with tarfile.open(path, 'r:*') as archive:
        for member in archive:
            if member.isreg():
                yield member.name, member.size, lambda member=member: archive.extractfile(member)


def _packed_member(path: str, original_name: str, extension: str, unpack):
    name = original_name[:-len(extension)] if original_name.lower().endswith(extension) else original_name
    yield name, 0, lambda: unpack(path, 'rb')


def _members(path: str, original_name: str):
    if zipfile.is_zipfile(path):
        return _zip_members(path)
    if tarfile.is_tarfile(path):
        return _tar_members(path)
    with open(path, 'rb') as handle:
        start = handle.read(5)
    for mark, extension, unpack in PACKED:
        if start.startswith(mark):
            return _packed_member(path, original_name, extension, unpack)
    if start[:4] == b'PK\x03\x04':
        raise ArchiveError('err_archive_damaged', 'The archive is damaged')
    raise ArchiveError('err_archive_unsupported', 'Only ZIP, TAR, GZ, BZ2 and XZ archives are supported')


def extract_archive(path: str, original_name: str, folder: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    budget = _Budget(os.path.getsize(path))
    files: List[Dict[str, Any]] = []
    skipped: List[str] = []
    try:
        check_free_space(folder)
        for member, passed_over, opener in _members(path, original_name):
            name = _base_name(member)
            if not _wanted(member) or not get_file_type(name) or get_file_extension(name) in ONLY_TRANSLATED:
                budget.add(passed_over, skipped=True)
                skipped += [name] if _wanted(member) else []
                continue
            if len(files) >= MAX_FILES:
                raise ArchiveError('err_archive_too_large', 'The archive has too many files')
            with opener() as source:
                files.append(_copy(source, folder, name, budget))
    except BaseException as error:
        for item in files:
            if os.path.exists(item['path']):
                os.remove(item['path'])
        unreadable = isinstance(error, OSError) and error.errno is None and not shortage_code(error)
        if unreadable or isinstance(error, (zipfile.BadZipFile, tarfile.TarError, zlib.error, lzma.LZMAError, EOFError, NotImplementedError)):
            raise ArchiveError('err_archive_damaged', 'The archive is damaged') from error
        raise
    return files, skipped
