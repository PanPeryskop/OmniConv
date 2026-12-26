import functools
import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Dict, List, Optional

from ..utils.processes import NO_WINDOW, start_child, stop_tree


class FFmpegError(Exception):
    pass


class FFmpegMissing(FFmpegError):
    code = 'err_ffmpeg_missing'


class FFmpegDamaged(FFmpegError):
    code = 'err_film_damaged'


DAMAGED = re.compile(r'moov atom not found|Invalid data found when processing input|EBML header parsing failed|End of file', re.I)


def unreadable(text: str) -> FFmpegError:
    return (FFmpegDamaged if DAMAGED.search(text) else FFmpegError)(error_summary(text))


@functools.lru_cache(maxsize=1)
def ffmpeg_path() -> str:
    path = shutil.which('ffmpeg')
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise FFmpegMissing('FFmpeg is not installed')


@functools.lru_cache(maxsize=1)
def has_graphics_encoder() -> bool:
    try:
        return _capture([
            ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'color=black:s=256x256:d=0.1', '-c:v', 'h264_nvenc', '-f', 'null', '-',
        ]).returncode == 0
    except (FFmpegError, OSError, subprocess.SubprocessError):
        return False


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _rate(value) -> float:
    top, _, bottom = str(value or '').partition('/')
    return _number(top) / (_number(bottom, 1.0) or 1.0)


def _capture(command: List[str]):
    return subprocess.run(
        command, capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
    )


def _probe_with_ffprobe(path: str) -> Optional[Dict[str, Any]]:
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return None
    result = _capture([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path])
    if result.returncode != 0:
        raise unreadable(result.stderr)
    return json.loads(result.stdout or '{}')


def _probe_with_ffmpeg(path: str) -> Dict[str, Any]:
    text = _capture([ffmpeg_path(), '-hide_banner', '-i', path]).stderr
    streams = []
    for match in re.finditer(r'Stream #\d+:(\d+)\S*: (Video|Audio|Subtitle): (\w+)(.*)', text):
        stream = {'index': int(match.group(1)), 'codec_type': match.group(2).lower(), 'codec_name': match.group(3)}
        size = re.search(r'\b(\d{2,5})x(\d{2,5})\b', match.group(4))
        fps = re.search(r'([\d.]+) fps', match.group(4))
        if size:
            stream.update(width=int(size.group(1)), height=int(size.group(2)))
        rate = re.search(r'(\d+) Hz, (\w+)', match.group(4))
        if rate:
            stream.update(sample_rate=int(rate.group(1)), channels=1 if rate.group(2) == 'mono' else 2)
        if fps:
            stream['avg_frame_rate'] = fps.group(1)
        if 'attached pic' in match.group(4):
            stream['disposition'] = {'attached_pic': 1}
        streams.append(stream)
    if not streams:
        raise unreadable(text)
    duration = re.search(r'Duration: (\d+):(\d+):([\d.]+)', text)
    seconds = sum(float(value) * unit for value, unit in zip(duration.groups(), (3600, 60, 1))) if duration else 0
    return {'streams': streams, 'format': {'duration': seconds}}


def durations(path: str) -> List[float]:
    data = _probe_with_ffprobe(path) or _probe_with_ffmpeg(path)
    streams = [_number(stream.get('duration')) for stream in data.get('streams', []) if stream.get('codec_type') in ('video', 'audio')]
    return [value for value in streams if value] or [value for value in [_number(data.get('format', {}).get('duration'))] if value]


COVER_CODECS = ('mjpeg', 'png')


def probe(path: str) -> Dict[str, Any]:
    data = _probe_with_ffprobe(path) or _probe_with_ffmpeg(path)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'
                  and not (s.get('disposition') or {}).get('attached_pic')), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    cover = next((s['index'] for s in streams if s.get('codec_name') in COVER_CODECS
                  and (s.get('disposition') or {}).get('attached_pic') and isinstance(s.get('index'), int)), None)
    container = data.get('format', {})
    duration = _number(container.get('duration')) or max((_number(s.get('duration')) for s in streams), default=0.0)
    return {
        'duration': duration,
        'cover': cover,
        'bitrate': _number(container.get('bit_rate')),
        'audios': tracks(streams, 'audio'),
        'subtitles': tracks(streams, 'subtitle'),
        'video': video and {
            'codec': video.get('codec_name'),
            'width': int(video.get('width') or 0),
            'height': int(video.get('height') or 0),
            'fps': _rate(video.get('avg_frame_rate')) or 25.0,
        },
        'audio': audio and {
            'codec': audio.get('codec_name'),
            'bitrate': _number(audio.get('bit_rate')),
            'channels': int(_number(audio.get('channels'))),
            'rate': int(_number(audio.get('sample_rate'))),
            'bits': int(_number(audio.get('bits_per_raw_sample')) or _number(audio.get('bits_per_sample'))),
        },
    }


def tracks(streams: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    return [
        {'index': stream['index'], 'codec': stream['codec_name']} for stream in streams
        if stream.get('codec_type') == kind and stream.get('codec_name') and isinstance(stream.get('index'), int)
    ]


def error_summary(text: str) -> str:
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    return ' '.join(lines[-2:])[-300:] or 'FFmpeg failed'


def run(args: List[str], duration: float = 0, on_progress: Optional[Callable[[float], None]] = None,
        is_cancelled: Optional[Callable[[], bool]] = None, complaints: Optional[List[str]] = None) -> bool:
    command = [ffmpeg_path(), '-y', '-hide_banner', '-nostdin', '-loglevel', 'error',
               '-progress', 'pipe:1', '-nostats', *args]
    with tempfile.TemporaryFile() as errors:
        process = start_child(
            command, stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL,
            text=True, encoding='utf-8', errors='replace', creationflags=NO_WINDOW,
        )
        try:
            for line in process.stdout:
                if is_cancelled and is_cancelled():
                    return False
                key, _, value = line.strip().partition('=')
                if key == 'out_time_us' and on_progress and duration > 0 and value.lstrip('-').isdigit():
                    on_progress(min(1.0, max(0.0, int(value) / 1_000_000 / duration)))
            process.wait()
        finally:
            stop_tree(process)
            process.stdout.close()
        if is_cancelled and is_cancelled():
            return False
        errors.seek(0)
        said = errors.read().decode('utf-8', 'replace')
        if process.returncode != 0:
            raise FFmpegError(error_summary(said))
        if complaints is not None:
            complaints += [line for line in said.splitlines() if line.strip()]
    return True


def remove_partial(path: str) -> None:
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
