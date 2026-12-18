import json
import os
import re
import shutil
import subprocess
import sys
import time
import logging
from http.cookiejar import MozillaCookieJar, LoadError
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlunparse

import requests

from ..utils.remote import RemoteAddressError, guard_session
from .video_downloader import DownloadCancelledError, DownloadError, VideoDownloaderService

logger = logging.getLogger(__name__)

MAX_COOKIE_FILE_BYTES = 2 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
AUTO_FORMAT = (
    'bv*[format_id^=dash]+ba[format_id^=dash]'
    '/b[format_id^=dash]'
    '/bv*[format_id!=source]+ba[format_id!=source]'
    '/b[format_id!=source]'
    '/bv*+ba/b'
)
AUDIO_FORMAT = 'ba[format_id^=dash]/ba[format_id!=source]/ba/b'


def parse_cookie_file(path: str) -> Dict[str, Any]:
    if os.path.getsize(path) > MAX_COOKIE_FILE_BYTES:
        raise ValueError('too_large')
    try:
        with open(path, encoding='utf-8') as fh:
            lines = [line for line in fh if line.strip() and (not line.startswith('#') or line.startswith('#HttpOnly_'))]
    except (UnicodeDecodeError, OSError) as e:
        raise ValueError('invalid') from e
    if not lines:
        raise ValueError('empty')
    if any(len(line.rstrip('\r\n').split('\t')) < 7 for line in lines):
        raise ValueError('invalid')
    jar = MozillaCookieJar(path)
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (LoadError, UnicodeDecodeError, OSError) as e:
        raise ValueError('invalid') from e
    cookies = list(jar)
    if not cookies:
        raise ValueError('empty')
    domains = sorted({c.domain.lstrip('.') for c in cookies})
    now = time.time()
    expired = sum(1 for c in cookies if c.expires and c.expires < now)
    return {'count': len(cookies), 'domains': domains, 'expired': expired}


def _filename_from_disposition(header: str) -> Optional[str]:
    if not header:
        return None
    match = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", header)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', header)
    if match:
        return match.group(1).strip()
    return None


def _safe_filename(name: str, fallback: str = 'download') -> str:
    name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '', name or '').strip(' .')
    return name[:200] or fallback


def _is_sharepoint(url: str) -> bool:
    host = (urlparse(url).hostname or '').lower()
    return host.endswith('.sharepoint.com') or host.endswith('.sharepoint.de') or host.endswith('.svc.ms')


def _with_download_flag(url: str) -> str:
    parts = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() != 'download']
    query.append(('download', '1'))
    return urlunparse(parts._replace(query=urlencode(query)))


class SharePointDownloaderService(VideoDownloaderService):
    DIRECT_FALLBACK_CATEGORIES = {'unsupported', 'unknown', 'format_error', 'not_found'}

    def _get_base_opts(self, use_cookies: bool = True) -> dict:
        opts = super()._get_base_opts(use_cookies)
        opts['http_headers'] = {'User-Agent': opts['http_headers']['User-Agent']}
        opts['concurrent_fragment_downloads'] = 8
        opts['noprogress'] = True
        return opts

    def get_info(self, url: str) -> Dict[str, Any]:
        try:
            return self._media_info(url)
        except DownloadError as media_error:
            if media_error.category not in self.DIRECT_FALLBACK_CATEGORIES and media_error.category != 'auth':
                raise
            try:
                return self._file_info(url)
            except DownloadError as file_error:
                if file_error.category == 'auth' or media_error.category == 'auth':
                    raise DownloadError(str(file_error), category='auth') from file_error
                raise media_error from file_error

    def _media_info(self, url: str) -> Dict[str, Any]:
        opts = self._get_base_opts()
        opts['noplaylist'] = True

        info = self._execute_with_retry(lambda ydl, u: ydl.extract_info(u, download=False), url, opts, max_retries=1)
        if info.get('_type') == 'playlist':
            entries = [e for e in (info.get('entries') or []) if e]
            if not entries:
                raise DownloadError('No media found at this link.', category='unsupported')
            info = entries[0]

        raw = info.get('formats') or []
        if info.get('direct') or (not raw and (info.get('extractor_key') or '').lower() == 'generic'):
            return self._file_info(url)
        formats = []
        for f in raw:
            vcodec, acodec = f.get('vcodec'), f.get('acodec')
            if vcodec and vcodec != 'none' and acodec and acodec != 'none':
                kind = 'av'
            elif vcodec and vcodec != 'none':
                kind = 'video'
            elif acodec and acodec != 'none':
                kind = 'audio'
            else:
                kind = 'unknown'
            formats.append({
                'format_id': f.get('format_id'),
                'ext': f.get('ext'),
                'kind': kind,
                'resolution': f.get('resolution') or (f"{f['height']}p" if f.get('height') else ''),
                'filesize': f.get('filesize') or f.get('filesize_approx'),
                'protocol': f.get('protocol'),
                'note': f.get('format_note') or '',
            })

        has_audio = any(f['kind'] in ('audio', 'av') for f in formats) or not formats
        height = max((f.get('height') or 0 for f in raw), default=0)
        return {
            'kind': 'media',
            'title': info.get('title') or info.get('id') or 'video',
            'uploader': info.get('uploader') or info.get('channel') or '',
            'thumbnail': info.get('thumbnail'),
            'duration': info.get('duration'),
            'height': height or None,
            'extractor': info.get('extractor_key') or info.get('extractor') or '',
            'has_audio': has_audio,
            'formats': formats,
        }

    def _session(self) -> requests.Session:
        session = guard_session(requests.Session())
        session.headers['User-Agent'] = self._get_base_opts()['http_headers']['User-Agent']
        session.headers['Accept-Encoding'] = 'identity'
        if self.cookies_file and os.path.exists(self.cookies_file):
            jar = MozillaCookieJar(self.cookies_file)
            jar.load(ignore_discard=True, ignore_expires=True)
            for cookie in jar:
                if cookie.expires == 0:
                    cookie.expires = None
                    cookie.discard = True
            session.cookies = jar
        return session

    def _open_direct(self, url: str):
        target = _with_download_flag(url) if _is_sharepoint(url) else url
        session = self._session()
        try:
            response = session.get(target, stream=True, allow_redirects=True, timeout=self.SOCKET_TIMEOUT)
        except RemoteAddressError as e:
            raise DownloadError(str(e), category='invalid_url') from e
        except requests.RequestException as e:
            raise DownloadError('Network error. Check your internet connection and try again.', category='network', retry_possible=True) from e

        if response.status_code in (401, 403):
            response.close()
            raise DownloadError('Access denied. The cookies are missing, expired or for a different account.', category='auth')
        if response.status_code == 404:
            response.close()
            raise DownloadError('Content not found. It may have been removed or the URL is incorrect.', category='not_found')
        if response.status_code >= 400:
            response.close()
            raise DownloadError(f'The server answered HTTP {response.status_code}.', category='unknown', retry_possible=True)

        content_type = (response.headers.get('Content-Type') or '').lower()
        final_host = (urlparse(response.url).hostname or '').lower()
        if 'text/html' in content_type:
            response.close()
            if 'login.microsoftonline.com' in final_host or 'login.' in final_host:
                raise DownloadError('Redirected to the login page. Upload fresh cookies.', category='auth')
            raise DownloadError('This link opens a web page, not a downloadable file or video.', category='unsupported')

        name = _filename_from_disposition(response.headers.get('Content-Disposition', ''))
        if not name:
            name = unquote(os.path.basename(urlparse(response.url).path)) or 'download'
        size = response.headers.get('Content-Length')
        return response, _safe_filename(name), int(size) if size and size.isdigit() else None, content_type

    def _file_info(self, url: str) -> Dict[str, Any]:
        response, name, size, content_type = self._open_direct(url)
        response.close()
        return {
            'kind': 'file',
            'title': name,
            'filesize': size,
            'content_type': content_type.split(';')[0],
            'formats': [],
        }

    def download(self, url: str, mode: str = 'auto', format_id: Optional[str] = None,
                 progress_hook: Optional[Callable[[Dict[str, Any]], None]] = None) -> str:
        if mode == 'file':
            return self.download_direct(url, progress_hook)
        return self.download_media(url, mode, format_id, progress_hook)

    def download_media(self, url: str, mode: str, format_id: Optional[str], progress_hook=None) -> str:
        with self._work_folder() as folder:
            return self._store(self._fetch_media(url, folder, mode, format_id, progress_hook))

    def _fetch_media(self, url: str, folder: str, mode: str, format_id: Optional[str], progress_hook) -> str:
        opts = self._get_base_opts()
        opts['noplaylist'] = True
        opts['outtmpl'] = os.path.join(folder, '%(title).180B.%(ext)s')
        opts['progress_hooks'] = [self._hook(progress_hook)]
        opts['postprocessor_hooks'] = [lambda data: self.check_cancelled()]

        is_audio = mode == 'audio'
        if is_audio:
            opts['format'] = AUDIO_FORMAT
            opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }]
        elif mode == 'format' and format_id:
            opts['format'] = format_id
            opts['merge_output_format'] = 'mp4'
        else:
            opts['format'] = AUTO_FORMAT
            opts['merge_output_format'] = 'mp4'

        holder: Dict[str, Any] = {}

        def _download(ydl, u):
            info = ydl.extract_info(u, download=True)
            if info.get('_type') == 'playlist':
                info = next((e for e in info.get('entries') or [] if e), info)
            holder['info'] = info
            downloads = info.get('requested_downloads') or []
            if downloads and downloads[0].get('filepath'):
                return downloads[0]['filepath']
            path = ydl.prepare_filename(info)
            return os.path.splitext(path)[0] + '.mp3' if is_audio else path

        path = self._execute_with_retry(_download, url, opts, max_retries=1)
        path = self._ensure_named(path, holder.get('info') or {})
        if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
            raise DownloadError('Download finished but no file was written.', category='unknown', retry_possible=True)
        self._verify_media(path, (holder.get('info') or {}).get('duration'))
        return path

    def download_direct(self, url: str, progress_hook=None) -> str:
        response, name, size, _ = self._open_direct(url)
        with self._work_folder() as folder:
            return self._store(self._save_direct(response, os.path.join(folder, name), size, progress_hook))

    def _save_direct(self, response, path: str, size: Optional[int], progress_hook) -> str:
        done = 0
        started = time.time()
        try:
            with open(path, 'wb') as fh:
                for chunk in response.iter_content(CHUNK_SIZE):
                    if self.is_cancelled():
                        raise DownloadCancelledError()
                    if not chunk:
                        continue
                    self._check_space()
                    fh.write(chunk)
                    done += len(chunk)
                    if progress_hook:
                        elapsed = max(time.time() - started, 0.001)
                        speed = done / elapsed
                        progress_hook({
                            'status': 'downloading',
                            'filename': path,
                            'downloaded_bytes': done,
                            'total_bytes': size,
                            'speed': speed,
                            'eta': (size - done) / speed if size and speed else None,
                        })
        except requests.RequestException as e:
            raise DownloadError('The connection dropped during the download. Try again.', category='network', retry_possible=True) from e
        finally:
            response.close()
        if done == 0:
            raise DownloadError('The server sent an empty file.', category='not_found')
        if size and done < size:
            raise DownloadError('The download was cut short. Try again.', category='network', retry_possible=True)
        return path

    def _ffprobe(self) -> Optional[str]:
        location = self._get_base_opts().get('ffmpeg_location')
        if location:
            candidate = os.path.join(location, 'ffprobe.exe' if sys.platform == 'win32' else 'ffprobe')
            if os.path.exists(candidate):
                return candidate
        return shutil.which('ffprobe')

    def _verify_media(self, path: str, expected_duration: Optional[float]) -> None:
        ffprobe = self._ffprobe()
        if not ffprobe:
            return
        try:
            result = subprocess.run(
                [ffprobe, '-v', 'error', '-show_entries', 'stream=codec_type,duration:format=duration',
                 '-of', 'json', path],
                capture_output=True, text=True, timeout=60,
                creationflags=0x08000000 if sys.platform == 'win32' else 0,
            )
        except (OSError, subprocess.SubprocessError):
            logger.warning('ffprobe failed for %s', path, exc_info=True)
            return
        if result.returncode != 0:
            os.remove(path)
            raise DownloadError(
                'The server returned a broken file (downloading may be disabled for this recording).',
                category='format_error', retry_possible=False,
            )
        try:
            data = json.loads(result.stdout or '{}')
        except json.JSONDecodeError:
            return
        durations: List[float] = []
        for stream in data.get('streams', []):
            if stream.get('codec_type') in ('video', 'audio') and stream.get('duration'):
                try:
                    durations.append(float(stream['duration']))
                except ValueError:
                    pass
        reference = expected_duration or max(durations, default=0)
        if reference and reference > 30 and durations and min(durations) < reference * 0.9:
            os.remove(path)
            raise DownloadError(
                'One of the streams came back truncated. Pick a different format under "All formats".',
                category='format_error', retry_possible=False,
            )
