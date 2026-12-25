from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import contextlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile

import yt_dlp

from . import captions, ffmpeg
from ..utils.guarded_proxy import guarded_proxy
from ..utils.processes import start_child, stop_tree
from ..utils.remote import RemoteAddressError, check_free_space, check_remote_url

logger = logging.getLogger(__name__)

FREE_SPACE_INTERVAL = 5
MAX_CAPTION_BYTES = 20 * 1024 * 1024
WORK_PREFIX = '.work_'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
PARTIAL_SUFFIXES = ('.part', '.ytdl', '.temp')
ERROR_RULES = [
    ('invalid_url', False, 'This address cannot be downloaded from.',
     r'address cannot be downloaded from|only http and https links'),
    ('disk_full', True, 'There is not enough free disk space.',
     r'no space left|not enough free disk space'),
    ('age_restricted', False, 'This content is age-restricted. Try configuring browser cookies.',
     r'\bage[- _]?(?:restrict|limit|verif|gate)|confirm your age|inappropriate for some users'),
    ('private', False, 'This content is private and cannot be downloaded.',
     r'\bprivate\b|\bnot public\b'),
    ('geo_blocked', False, 'This content is not available in your region.',
     r'\bgeo(?:[- _]?(?:restrict|block)\w*)?\b|(?:not|n.t) (?:made this \w+ )?available (?:in|from) your (?:country|region|location)|blocked (?:it )?in your country'),
    ('rate_limited', True, 'Too many requests. Please wait a minute and try again.',
     r'\b429\b|rate[- ]limit|too many requests|throttl'),
    ('auth', False, 'This content requires login. Try configuring browser cookies or use a cookies.txt file.',
     r'\blog ?in\b|\bsign in\b|\bauthenticat|\bcookies?\b|\bsession\b|\b401\b|\b403\b'),
    ('network', True, 'Network error. Check your internet connection and try again.',
     r'\btime(?:d )?out\b|\bconnection\b|\bnetwork\b|\bsocket\b|\burlopen\b|\beof\b|reset by peer|getaddrinfo|failed to resolve|name resolution|\bhttp error 5\d\d\b|service unavailable'),
    ('not_found', False, 'Content not found. It may have been removed or the URL is incorrect.',
     r'\b404\b|\b410\b|not found|\bremoved\b|\bdeleted\b|does not exist|\bunavailable\b'),
    ('format_error', True, 'The requested format is not available. Try a different quality.',
     r'requested format|no video formats'),
    ('unsupported', False, 'This URL is not supported or does not contain downloadable media.',
     r'unsupported url|no video|unable to extract|not a valid url'),
]
URL_IN_ERROR = re.compile(r'https?://\S+', re.IGNORECASE)
SOURCE_IN_ERROR = re.compile(r'^\s*(?:ERROR:\s*)?\[[^\]]+\]\s+\S+:\s')
PLATFORMS = {
    'youtube': ('youtube.com', 'youtu.be', 'youtube-nocookie.com'),
    'instagram': ('instagram.com', 'instagr.am'),
    'tiktok': ('tiktok.com',),
    'twitter': ('twitter.com', 'x.com', 't.co'),
    'facebook': ('facebook.com', 'fb.watch', 'fb.com'),
    'reddit': ('reddit.com', 'redd.it'),
    'vimeo': ('vimeo.com',),
    'twitch': ('twitch.tv',),
    'dailymotion': ('dailymotion.com', 'dai.ly'),
    'threads': ('threads.net', 'threads.com'),
    'pinterest': ('pinterest.com', 'pin.it'),
    'snapchat': ('snapchat.com',),
    'bilibili': ('bilibili.com', 'b23.tv'),
    'soundcloud': ('soundcloud.com',),
    'spotify': ('spotify.com',),
}

_active_folders = set()
_files_lock = threading.Lock()


def active_folders() -> set:
    with _files_lock:
        return set(_active_folders)


class DownloadError(Exception):
    def __init__(self, message: str, category: str = 'unknown', retry_possible: bool = False):
        super().__init__(message)
        self.category = category
        self.retry_possible = retry_possible


class DownloadCancelledError(DownloadError):
    def __init__(self):
        super().__init__('Cancelled', category='cancelled')


class DownloadProgress:
    SHARE = 95

    def __init__(self):
        self.finished = 0
        self.percent = 0.0

    def update(self, data: dict) -> float:
        info = data.get('info_dict') or {}
        videos = max(info.get('n_entries') or info.get('playlist_count') or 1, 1)
        files = max(videos * max(len(info.get('requested_formats') or ()), 1), self.finished + 1)
        total = data.get('total_bytes') or data.get('total_bytes_estimate')
        part = min((data.get('downloaded_bytes') or 0) / total, 1) if total else 0
        if data.get('status') == 'finished':
            self.finished += 1
            part = 0
        self.percent = max(self.percent, min((self.finished + part) / files, 1) * self.SHARE)
        return self.percent


class GuardedYoutubeDL(yt_dlp.YoutubeDL):
    def __init__(self, params, check_cancelled):
        self._check_cancelled = check_cancelled
        self._entry = None
        self.entries_done = 0
        self.missing = []
        super().__init__(params)

    def process_ie_result(self, ie_result, download=True, extra_info=None):
        extra = extra_info or {}
        entry = (extra.get('playlist_id'), extra.get('playlist_index'))
        if not download or not entry[1] or entry == self._entry:
            return super().process_ie_result(ie_result, download, extra_info)
        outer, self._entry, result = self._entry, entry, None
        try:
            result = super().process_ie_result(ie_result, download, extra_info)
            return result
        finally:
            self._entry = outer
            self._count_entry(entry[1], ie_result, result or {})

    def _count_entry(self, number, listed, result):
        if result.get('_type') in ('playlist', 'multi_video'):
            return
        if any(os.path.isfile(found.get('filepath') or '') for found in result.get('requested_downloads') or ()):
            self.entries_done += 1
        else:
            title = result.get('title') or listed.get('title') or listed.get('url') or ''
            self.missing.append({'number': number, 'title': str(title)[:200]})

    def urlopen(self, req):
        self._check_cancelled()
        self._check_url(req if isinstance(req, str) else getattr(req, 'url', None) or req.get_full_url())
        response = super().urlopen(req)
        try:
            self._check_url(response.url)
        except RemoteAddressError:
            response.close()
            raise
        return response

    @staticmethod
    def _check_url(url):
        if not url.startswith('data:'):
            check_remote_url(url, require_dns=False)


class VideoDownloaderService:
    MAX_RETRIES = 3
    NO_PREMIUM = '[format_note!*=?Premium]'
    INVISIBLE_CHARS = re.compile(r'[\s​-‏‪-‮⁠﻿]+')
    RETRY_DELAY = 2
    SOCKET_TIMEOUT = 30

    SINGLE_FORMAT_PLATFORMS = {
        'instagram', 'tiktok', 'twitter', 'reddit', 'facebook',
        'threads', 'snapchat', 'pinterest',
    }

    def __init__(self, download_path: str, cookies_file: Optional[str] = None,
                 is_cancelled: Optional[Callable[[], bool]] = None):
        self.download_path = str(download_path)
        self.cookies_file = cookies_file
        self.is_cancelled = is_cancelled or (lambda: False)
        self._space_checked = 0.0
        self.playlist_size = 0
        self.missing: List[Dict[str, Any]] = []
        os.makedirs(self.download_path, exist_ok=True)

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise yt_dlp.utils.DownloadCancelled('Cancelled')

    def _check_space(self) -> None:
        now = time.time()
        if now - self._space_checked > FREE_SPACE_INTERVAL:
            self._space_checked = now
            check_free_space(self.download_path)

    def _hook(self, progress_hook=None):
        def hook(data):
            self.check_cancelled()
            self._check_space()
            if progress_hook:
                progress_hook(data)
        return hook

    @contextlib.contextmanager
    def _work_folder(self):
        folder = os.path.join(self.download_path, f'{WORK_PREFIX}{uuid.uuid4().hex[:12]}')
        os.makedirs(folder)
        with _files_lock:
            _active_folders.add(folder)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            with _files_lock:
                _active_folders.discard(folder)

    def _store(self, path: str, name: Optional[str] = None) -> str:
        stem, ext = os.path.splitext(name or os.path.basename(path))
        counter = 2
        with _files_lock:
            target = os.path.join(self.download_path, stem + ext)
            while os.path.exists(target):
                target = os.path.join(self.download_path, f'{stem} ({counter}){ext}')
                counter += 1
            os.replace(path, target)
        os.utime(target, None)
        return target

    @staticmethod
    def _finished_files(folder: str) -> List[str]:
        paths = (os.path.join(folder, name) for name in sorted(os.listdir(folder)) if not name.endswith(PARTIAL_SUFFIXES))
        return [path for path in paths if os.path.isfile(path) and os.path.getsize(path) > 0]

    def _get_base_opts(self, use_cookies: bool = True) -> dict:
        opts = {
            'quiet': True,
            'no_warnings': True,
            'force_ipv4': True,
            'geo_bypass': True,
            'socket_timeout': self.SOCKET_TIMEOUT,
            'retries': 5,
            'fragment_retries': 5,
            'file_access_retries': 3,
            'extractor_retries': 3,
            'overwrites': True,
            'restrictfilenames': False,
            'windowsfilenames': True,
            'merge_output_format': 'mp4',
            'proxy': guarded_proxy.address(),
            'js_runtimes': {'deno': {}, 'node': {}},
        }

        if use_cookies and self.cookies_file and os.path.exists(self.cookies_file):
            opts['cookiefile'] = self.cookies_file

        with contextlib.suppress(ffmpeg.FFmpegError):
            opts['ffmpeg_location'] = ffmpeg.ffmpeg_path()

        return opts

    @staticmethod
    def _classify_error(error: Exception) -> Tuple[str, str, bool]:
        text = str(error)
        reason = SOURCE_IN_ERROR.sub('', URL_IN_ERROR.sub('', text))
        for category, retry_possible, message, pattern in ERROR_RULES:
            if re.search(pattern, reason, re.IGNORECASE):
                return category, message, retry_possible
        return 'unknown', f'Download error: {text[:200]}', True

    def detect_platform(self, url: str) -> Optional[str]:
        host = (urlparse(url).hostname or '').lower().rstrip('.')
        for platform, domains in PLATFORMS.items():
            if any(host == domain or host.endswith(f'.{domain}') for domain in domains):
                return platform
        return None

    def _execute_with_retry(self, operation, url: str, ydl_opts: dict, max_retries: int = None):
        retries = max_retries or self.MAX_RETRIES
        last_error = None

        for attempt in range(retries + 1):
            try:
                with GuardedYoutubeDL(ydl_opts, self.check_cancelled) as ydl:
                    return operation(ydl, url)
            except Exception as e:
                if self.is_cancelled():
                    raise DownloadCancelledError() from e
                if isinstance(e, DownloadError):
                    raise
                last_error = e
                category, user_msg, retry_possible = self._classify_error(e)

                if not retry_possible or attempt >= retries:
                    logger.error(f"Download failed (attempt {attempt + 1}/{retries + 1}): {category} - {e}")
                    raise DownloadError(user_msg, category=category, retry_possible=retry_possible)

                wait_time = self.RETRY_DELAY * (2 ** attempt)
                logger.warning(f"Attempt {attempt + 1} failed ({category}), retrying in {wait_time}s: {e}")
                self._pause(wait_time)

        raise DownloadError(str(last_error), category='unknown', retry_possible=False)

    def _pause(self, seconds: float) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.is_cancelled():
                raise DownloadCancelledError()
            time.sleep(0.25)

    def get_video_info(self, url: str) -> Dict[str, Any]:
        platform = self.detect_platform(url)

        ydl_opts = self._get_base_opts()
        ydl_opts['extract_flat'] = 'in_playlist'

        if platform == 'spotify':
            is_playlist = 'playlist' in url or 'album' in url
            return {
                'title': 'Spotify Media',
                'uploader': 'Spotify',
                'thumbnail': '',
                'duration': None,
                'is_playlist': is_playlist,
                'platform': 'spotify',
                'entries': [],
                'playlist_count': 0,
                'formats': [{
                    'format_id': 'bestaudio/best',
                    'ext': 'mp3',
                    'resolution': 'MP3 128 kbps',
                    'filesize': None,
                    'note': 'Spotify MP3 128 kbps',
                }]
            }

        def _extract(ydl, url):
            return ydl.extract_info(url, download=False)

        info = self._execute_with_retry(_extract, url, ydl_opts)

        is_playlist = 'entries' in info and info.get('_type') == 'playlist'

        result = {
            'title': info.get('title') or info.get('fulltitle') or 'Unknown',
            'uploader': info.get('uploader') or info.get('channel') or info.get('uploader_id') or '',
            'thumbnail': info.get('thumbnail'),
            'duration': info.get('duration'),
            'is_playlist': is_playlist,
            'platform': platform or 'other',
            'entries': [],
            'playlist_count': 0,
        }

        if is_playlist:
            entries_data = list(info.get('entries', []))
            result['playlist_count'] = len(entries_data)
            for entry in entries_data:
                if entry:
                    result['entries'].append({
                        'id': entry.get('id'),
                        'title': entry.get('title'),
                        'duration': entry.get('duration'),
                    })
        else:
            if platform in self.SINGLE_FORMAT_PLATFORMS:
                result['formats'] = [{
                    'format_id': 'best',
                    'ext': 'mp4',
                    'resolution': 'Best Available',
                    'filesize': None,
                    'note': 'best quality',
                }]
            else:
                result['formats'] = self._get_formats(info)

        return result

    def get_captions(self, url: str) -> Dict[str, Any]:
        options = {**self._get_base_opts(), 'noplaylist': True, 'ignore_no_formats_error': True, 'extract_flat': 'in_playlist'}

        def fetch(ydl, address):
            info = ydl.extract_info(address, download=False)
            track = captions.pick_track(info)
            if not track:
                raise DownloadError('This video has no captions.', category='no_captions')
            with ydl.urlopen(track['url']) as response:
                text = response.read(MAX_CAPTION_BYTES).decode('utf-8', 'replace')
            cues = captions.read_cues(text, track['ext'])
            if not cues:
                raise DownloadError('This video has no captions.', category='no_captions')
            return {'title': info.get('title') or 'Video', 'cues': cues, 'chapters': info.get('chapters') or []}

        return self._execute_with_retry(fetch, url, options)

    def _get_formats(self, info: Dict[str, Any]) -> List[Dict[str, Any]]:
        best: Dict[str, Dict[str, Any]] = {}

        def quality(f):
            return f.get('height') or 0, f.get('fps') or 0, f.get('tbr') or f.get('vbr') or 0

        for f in info.get('formats') or []:
            if f.get('vcodec') == 'none' or 'premium' in (f.get('format_note') or '').lower():
                continue
            resolution = f.get('resolution') or f.get('format_note') or (f"{f['height']}p" if f.get('height') else '')
            if resolution and (resolution not in best or quality(f) > quality(best[resolution])):
                best[resolution] = f

        formats = [{
            'format_id': f.get('format_id'),
            'ext': f.get('ext', 'mp4'),
            'resolution': resolution,
            'filesize': f.get('filesize') or f.get('filesize_approx'),
            'note': f.get('format_note') or '',
        } for resolution, f in sorted(best.items(), key=lambda item: quality(item[1]), reverse=True)]

        if formats:
            formats.insert(0, {
                'format_id': 'bestvideo+bestaudio/best',
                'ext': 'mp4',
                'resolution': 'Best Available',
                'filesize': None,
                'note': 'best quality',
            })

        formats.append({
            'format_id': 'bestaudio/best',
            'ext': 'mp3',
            'resolution': 'Audio Only',
            'filesize': None,
            'note': 'best quality',
        })

        if len(formats) == 1:
            formats.insert(0, {
                'format_id': 'bestvideo+bestaudio/best',
                'ext': 'mp4',
                'resolution': 'Best Available',
                'filesize': None,
                'note': 'best quality',
            })

        return formats

    @classmethod
    def _video_format(cls, format_id: Optional[str]) -> str:
        best = f"bestvideo{cls.NO_PREMIUM}+bestaudio/best{cls.NO_PREMIUM}/bestvideo+bestaudio/best"
        if not format_id or format_id in ('best', 'bestvideo+bestaudio/best'):
            return best
        selected = format_id
        if selected.startswith('bestvideo'):
            selected = 'bestvideo' + cls.NO_PREMIUM + selected[len('bestvideo'):]
        return f"{selected}+bestaudio/{selected}/{best}"

    @classmethod
    def _ensure_named(cls, path: str, info: Dict[str, Any]) -> str:
        if not path or not os.path.exists(path):
            return path
        stem, ext = os.path.splitext(os.path.basename(path))
        if cls.INVISIBLE_CHARS.sub('', stem):
            return path
        new_path = os.path.join(os.path.dirname(path), f"{info.get('id') or 'video'}{ext}")
        os.replace(path, new_path)
        return new_path

    def _download_opts(self, folder: str, template: str, format_id: Optional[str], progress_hook) -> dict:
        opts = self._get_base_opts()
        opts['outtmpl'] = os.path.join(folder, template)
        opts['progress_hooks'] = [self._hook(progress_hook)]
        opts['postprocessor_hooks'] = [lambda data: self.check_cancelled()]
        if format_id == 'bestaudio/best':
            opts['format'] = 'bestaudio/best'
            opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }]
        else:
            opts['format'] = self._video_format(format_id)
        return opts

    def download_video(self, url: str, format_id: str = None, progress_hook=None) -> str:
        with self._work_folder() as folder:
            if self.detect_platform(url) == 'spotify':
                return self._store(self._download_spotify(url, folder)[0])

            opts = self._download_opts(folder, '%(title).180B.%(ext)s', format_id, progress_hook)
            opts['noplaylist'] = True
            info = self._execute_with_retry(lambda ydl, u: ydl.extract_info(u, download=True), url, opts) or {}
            downloads = info.get('requested_downloads') or []
            path = downloads[0].get('filepath') if downloads else None
            if not path or not os.path.isfile(path):
                path = max(self._finished_files(folder), key=os.path.getsize, default=None)
            if not path or os.path.getsize(path) == 0:
                raise DownloadError('The source sent no file. It may be unavailable.', category='not_found')
            return self._store(self._ensure_named(path, info))

    def download_playlist(self, url: str, format_id: str = None, progress_hook=None) -> str:
        with self._work_folder() as folder:
            title = None
            if self.detect_platform(url) == 'spotify':
                files = self._download_spotify(url, folder)
            else:
                opts = self._download_opts(folder, '%(playlist_index)03d - %(title).150B.%(ext)s', format_id, progress_hook)
                opts['yes_playlist'] = True
                opts['ignoreerrors'] = True
                info = self._execute_with_retry(self._fetch_playlist, url, opts) or {}
                title = info.get('title')
                files = self._finished_files(folder)
            if not files:
                raise DownloadError(
                    'No files were downloaded from the playlist. Some videos may be unavailable.', category='not_found')
            check_free_space(self.download_path, sum(os.path.getsize(path) for path in files))
            archive_path = os.path.join(folder, 'playlist.zip')
            with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_STORED) as archive:
                for path in files:
                    if self.is_cancelled():
                        raise DownloadCancelledError()
                    archive.write(path, os.path.basename(path))
            name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '', title or '').strip(' .')[:150] or 'playlist'
            return self._store(archive_path, f'{name}.zip')

    def _fetch_playlist(self, ydl, url: str):
        info = ydl.extract_info(url, download=True)
        self.playlist_size, self.missing = ydl.entries_done + len(ydl.missing), ydl.missing
        return info

    def _download_spotify(self, url: str, folder: str) -> List[str]:
        command = [sys.executable, '-m', 'spotdl', url, '--output', '{title} - {artist}.{ext}', '--format', 'mp3']
        if proxy := guarded_proxy.address():
            command += ['--proxy', proxy]
        with contextlib.suppress(ffmpeg.FFmpegError):
            command += ['--ffmpeg', ffmpeg.ffmpeg_path()]
        with tempfile.TemporaryFile() as errors:
            process = start_child(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=errors, creationflags=NO_WINDOW)
            try:
                while process.poll() is None:
                    if self.is_cancelled():
                        raise DownloadCancelledError()
                    self._check_space()
                    time.sleep(0.5)
            finally:
                stop_tree(process)
            if process.returncode != 0:
                errors.seek(0)
                logger.error('SpotDL failed: %s', errors.read().decode('utf-8', 'replace')[-2000:])
                raise DownloadError('Spotify download failed. Check that the link is correct.', category='unknown')
        files = [path for path in self._finished_files(folder) if path.endswith('.mp3')]
        if not files:
            raise DownloadError('No files downloaded from Spotify.', category='not_found')
        return files
