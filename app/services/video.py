from typing import Any, Dict, List, Optional

from . import ffmpeg
from .audio import CODECS as AUDIO_CODECS, AudioConverter
from .converter import BaseConverter
from .formats import INPUTS, OUTPUTS
from ..utils.exceptions import ConversionError, UnsupportedFormatError

COPY_VIDEO = {
    'mp4': {'h264', 'hevc', 'av1', 'mpeg4'},
    'mov': {'h264', 'hevc', 'mpeg4', 'prores'},
    'mkv': {'h264', 'hevc', 'av1', 'vp8', 'vp9', 'mpeg4', 'mpeg2video', 'mpeg1video'},
    'webm': {'vp8', 'vp9', 'av1'},
    'avi': {'mpeg4', 'mjpeg'},
}
COPY_AUDIO = {
    'mp4': {'aac', 'mp3', 'ac3'},
    'mov': {'aac', 'mp3', 'pcm_s16le'},
    'mkv': {'aac', 'mp3', 'ac3', 'eac3', 'dts', 'opus', 'vorbis', 'flac', 'pcm_s16le', 'mp2'},
    'webm': {'opus', 'vorbis'},
    'avi': {'mp3', 'ac3', 'pcm_s16le'},
}
MUXERS = {'mp4': 'mp4', 'mov': 'mov', 'mkv': 'matroska', 'webm': 'webm', 'avi': 'avi'}
PRESETS = ('ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow')
VP9_SPEED = {'ultrafast': 8, 'superfast': 7, 'veryfast': 6, 'faster': 5, 'fast': 5, 'medium': 3, 'slow': 2}
MAX_DIMENSION = 7680
MAX_FPS = 120
MAX_SECONDS = 360000
GIF_SECONDS = 10
GIF_MAX_SECONDS = 60
GIF_WIDTH = 480
GIF_MAX_WIDTH = 1280
GIF_FPS = 10
GIF_MAX_FPS = 30


def number(options: Dict[str, Any], key: str, low: float, high: float) -> Optional[float]:
    value = options.get(key)
    if value in (None, ''):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ConversionError(f'Invalid value for {key}')
    if not low <= value <= high:
        raise ConversionError(f'{key} must be between {low:g} and {high:g}')
    return value


class VideoConverter(BaseConverter):
    def convert(self, input_path: str, output_path: str, output_format: str,
                options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        options = options or {}
        output_format = output_format.lower()
        if output_format not in OUTPUTS['video']:
            raise UnsupportedFormatError(output_format, OUTPUTS['video'])
        if output_format in AUDIO_CODECS:
            extractor = AudioConverter(self._progress_callback)
            extractor.cancel_check = lambda: self.is_cancelled
            return extractor.convert(input_path, output_path, output_format, options)
        try:
            self.report_progress(3)
            info = ffmpeg.probe(input_path)
            if not info['video']:
                raise ConversionError('This file has no video track')
            if output_format == 'gif':
                done = self._create_gif(input_path, output_path, info, options)
            else:
                done = self._convert_video(input_path, output_path, output_format, info, options)
        except ffmpeg.FFmpegError as e:
            ffmpeg.remove_partial(output_path)
            raise ConversionError(f'Video conversion failed: {e}')
        if not done:
            ffmpeg.remove_partial(output_path)
            return None
        self.report_progress(100)
        return output_path

    def _run(self, args: List[str], duration: float) -> bool:
        return ffmpeg.run(args, duration, lambda share: self.report_progress(5 + int(share * 93)),
                          lambda: self.is_cancelled)

    @staticmethod
    def _trim(info, options):
        start = number(options, 'start', 0, MAX_SECONDS) or 0
        end = number(options, 'end', 0, MAX_SECONDS)
        if end is not None and end <= start:
            raise ConversionError('The end must be after the start')
        if info['duration'] and start >= info['duration']:
            raise ConversionError('The start is after the end of the video')
        length = max(0.0, info['duration'] - start) if info['duration'] else 0
        if end is not None:
            length = min(length, end - start) if length else end - start
        return ['-ss', f'{start:g}'] if start else [], ['-t', f'{length:g}'] if end is not None else [], length

    def _convert_video(self, input_path, output_path, output_format, info, options) -> bool:
        width = number(options, 'width', 16, MAX_DIMENSION)
        height = number(options, 'height', 16, MAX_DIMENSION)
        fps = number(options, 'fps', 1, MAX_FPS)
        seek, limit, length = self._trim(info, options)
        preset = options.get('preset') or 'auto'
        if preset != 'auto' and preset not in PRESETS:
            raise ConversionError('Unknown encoding speed')

        untouched = preset == 'auto' and not (width or height or fps or seek or limit)
        copy_video = untouched and info['video']['codec'] in COPY_VIDEO[output_format]
        copy_audio = untouched and bool(info['audio']) and info['audio']['codec'] in COPY_AUDIO[output_format]
        speed = 'fast' if preset == 'auto' else preset

        def build(video_copied, audio_copied):
            args = ['-fflags', '+genpts', *seek, '-i', input_path, *limit,
                    '-map', '0:V:0', '-map', '0:a:0?', '-map_metadata', '0']
            if video_copied:
                args += ['-c:v', 'copy']
                if info['video']['codec'] == 'hevc' and output_format in ('mp4', 'mov'):
                    args += ['-tag:v', 'hvc1']
            else:
                args += self._encode_video(output_format, speed, width, height, fps)
            args += ['-c:a', 'copy'] if audio_copied else self._encode_audio(output_format)
            if output_format in ('mp4', 'mov'):
                args += ['-movflags', '+faststart']
            return [*args, '-f', MUXERS[output_format], output_path]

        if copy_video or copy_audio:
            try:
                return self._run(build(copy_video, copy_audio), length)
            except ffmpeg.FFmpegError:
                ffmpeg.remove_partial(output_path)
        return self._run(build(False, False), length)

    @staticmethod
    def _encode_audio(output_format) -> List[str]:
        if output_format == 'webm':
            return ['-c:a', 'libopus', '-b:a', '160k', '-af', 'aformat=channel_layouts=7.1|5.1|stereo|mono']
        if output_format == 'avi':
            return ['-c:a', 'libmp3lame', '-b:a', '192k', '-ac', '2']
        return ['-c:a', 'aac', '-b:a', '192k']

    @staticmethod
    def _encode_video(output_format, speed, width, height, fps) -> List[str]:
        def even(value):
            return int(value) // 2 * 2
        if width and height:
            scale = f'scale={even(width)}:{even(height)}'
        elif width:
            scale = f'scale={even(width)}:-2'
        elif height:
            scale = f'scale=-2:{even(height)}'
        else:
            scale = 'scale=trunc(iw/2)*2:trunc(ih/2)*2'
        filters = [scale, *([f'fps={fps:g}'] if fps else [])]
        args = ['-vf', ','.join(filters), '-pix_fmt', 'yuv420p']
        if output_format == 'webm':
            cpu = VP9_SPEED[speed]
            return [*args, '-c:v', 'libvpx-vp9', '-crf', '32', '-b:v', '0', '-row-mt', '1',
                    '-deadline', 'good' if cpu <= 5 else 'realtime', '-cpu-used', str(cpu)]
        if output_format == 'avi':
            return [*args, '-c:v', 'mpeg4', '-q:v', '4']
        return [*args, '-c:v', 'libx264', '-preset', speed, '-crf', '22']

    def _create_gif(self, input_path, output_path, info, options) -> bool:
        seconds = number(options, 'max_duration', 0.5, GIF_MAX_SECONDS) or GIF_SECONDS
        width = int(number(options, 'width', 16, GIF_MAX_WIDTH) or GIF_WIDTH)
        fps = number(options, 'fps', 1, GIF_MAX_FPS) or GIF_FPS
        start = number(options, 'start', 0, MAX_SECONDS) or 0
        if info['duration'] and start >= info['duration']:
            raise ConversionError('The start is after the end of the video')
        length = min(seconds, info['duration'] - start) if info['duration'] else seconds
        graph = (
            f"[0:V:0]fps={fps:g},scale='min({width},iw)':-2:flags=lanczos,split[a][b];"
            '[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=3'
        )
        return self._run(
            [*(['-ss', f'{start:g}'] if start else []), '-t', f'{seconds:g}', '-i', input_path,
             '-filter_complex', graph, '-loop', '0', '-f', 'gif', output_path], length,
        )

    @staticmethod
    def get_supported_input_formats() -> set:
        return set(INPUTS['video'])

    @staticmethod
    def get_supported_output_formats() -> set:
        return set(OUTPUTS['video'])
