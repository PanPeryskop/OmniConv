import mimetypes
import os
import re
import urllib.request
import uuid
import unicodedata
from urllib.parse import unquote, urlparse
from pathlib import Path
from typing import Tuple, Optional

from .remote import check_free_space, check_remote_url, url_opener


RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL', *(f'{kind}{n}' for kind in ('COM', 'LPT') for n in range(1, 10))}

FILE_TYPE_MAP = {
    'mp3': 'audio', 'wav': 'audio', 'ogg': 'audio', 'flac': 'audio',
    'm4a': 'audio', 'aac': 'audio', 'ac3': 'audio', 'alac': 'audio',
    'dts': 'audio', 'eac3': 'audio', 'tta': 'audio', 'wv': 'audio',
    'aiff': 'audio', 'ape': 'audio', 'wma': 'audio', 'opus': 'audio',
    'mp4': 'video', 'avi': 'video', 'mkv': 'video', 'mov': 'video',
    'wmv': 'video', 'flv': 'video', 'webm': 'video', '3gp': 'video',
    'mpeg': 'video', 'mpg': 'video', 'm4v': 'video', 'ts': 'video',
    'mts': 'video', 'vob': 'video',
    'jpg': 'image', 'jpeg': 'image', 'png': 'image', 'gif': 'image',
    'bmp': 'image', 'tiff': 'image', 'tif': 'image', 'webp': 'image',
    'ico': 'image', 'heic': 'image', 'heif': 'image',
    'pdf': 'document', 'md': 'document', 'markdown': 'document',
    'docx': 'document', 'doc': 'document', 'pptx': 'document', 'ppt': 'document', 'epub': 'document'
}


UNSAFE_CHARS = re.compile(r"[^\w\-. ()\[\]&,+]+")


def clean_filename(filename: str, fallback: str = 'file') -> str:
    name = unicodedata.normalize('NFC', (filename or '').replace('\\', '/').rsplit('/', 1)[-1])
    stem, dot, extension = UNSAFE_CHARS.sub('_', name).strip(' .').rpartition('.')
    if not dot:
        stem, extension = extension, ''
    stem = stem.strip(' .')[:150] or fallback
    if stem.split('.')[0].upper() in RESERVED_NAMES:
        stem = f'_{stem}'
    return f'{stem}.{extension[:20]}' if extension else stem


def generate_file_id() -> str:
    return str(uuid.uuid4())


def get_file_extension(filename: str) -> str:
    if '.' not in filename:
        return ''
    return filename.rsplit('.', 1)[1].lower()


def get_file_type(filename: str) -> Optional[str]:
    ext = get_file_extension(filename)
    return FILE_TYPE_MAP.get(ext)


def validate_file(filename: str, allowed_extensions: set) -> bool:
    ext = get_file_extension(filename)
    return ext in allowed_extensions


def save_uploaded_file(file, upload_folder: Path) -> Tuple[str, str, str]:
    file_id = generate_file_id()
    original_filename = clean_filename(file.filename)
    ext = get_file_extension(original_filename)

    saved_filename = f"{file_id}.{ext}" if ext else file_id
    saved_path = upload_folder / saved_filename

    file.save(str(saved_path))

    return file_id, str(saved_path), original_filename


def get_output_path(output_folder: Path, original_filename: str, output_format: str) -> str:
    base_name = original_filename.rsplit('.', 1)[0] if '.' in original_filename else original_filename
    base_name = re.sub(r'(_[0-9a-f]{8})+$', '', clean_filename(f'{base_name}.x')[:-2]) or 'file'

    if output_format == 'pdf_ocr':
        output_format = 'pdf'

    job_id = generate_file_id()[:8]
    output_filename = f"{base_name}_{job_id}.{output_format}"
    output_path = output_folder / output_filename

    return str(output_path)


def get_file_size_mb(file_path: str) -> float:
    return os.path.getsize(file_path) / (1024 * 1024)


class DownloadStopped(Exception):
    pass


def download_file_from_url(url: str, upload_folder: Path, max_bytes: Optional[int] = None, is_cancelled=lambda: False) -> Tuple[str, str, str]:
    url = (url or '').strip()
    check_remote_url(url)
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 OmniConv'})
    file_id = generate_file_id()
    saved_path = None
    try:
        with url_opener().open(request, timeout=30) as response:
            original_filename = clean_filename(
                response.headers.get_filename() or unquote(os.path.basename(urlparse(response.geturl()).path)),
                'downloaded_file',
            )
            if not get_file_extension(original_filename):
                guessed = mimetypes.guess_extension((response.headers.get_content_type() or '').lower())
                if guessed:
                    original_filename += guessed
            ext = get_file_extension(original_filename)
            saved_path = upload_folder / (f"{file_id}.{ext}" if ext else file_id)
            declared = int(response.headers.get('Content-Length') or 0)
            if max_bytes and declared > max_bytes:
                raise ValueError('The file is too large')
            check_free_space(upload_folder, declared)
            written = 0
            with open(saved_path, 'wb') as out:
                while chunk := response.read1(1024 * 1024):
                    if is_cancelled():
                        raise DownloadStopped()
                    written += len(chunk)
                    if max_bytes and written > max_bytes:
                        raise ValueError('The file is too large')
                    if written % (64 * 1024 * 1024) < len(chunk):
                        check_free_space(upload_folder)
                    out.write(chunk)
    except Exception as e:
        if saved_path and os.path.exists(saved_path):
            os.remove(saved_path)
        if isinstance(e, (ValueError, DownloadStopped)):
            raise
        if isinstance(getattr(e, 'reason', None), ValueError):
            raise e.reason
        raise Exception(f"Failed to download file: {str(e)}")

    return file_id, str(saved_path), original_filename
