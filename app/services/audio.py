import re
from typing import Any, Dict, List, Optional

from . import ffmpeg
from .converter import BaseConverter
from .formats import INPUTS, OUTPUTS
from ..utils.exceptions import ConversionError, UnsupportedFormatError

CODECS = {
    'mp3': ('mp3', 'libmp3lame'),
    'm4a': ('ipod', 'aac'),
    'aac': ('adts', 'aac'),
    'ogg': ('ogg', 'libvorbis'),
    'opus': ('opus', 'libopus'),
    'flac': ('flac', 'flac'),
    'wav': ('wav', 'pcm_s16le'),
    'aiff': ('aiff', 'pcm_s16be'),
}
COPY_CODECS = {'mp3': {'mp3'}, 'm4a': {'aac', 'alac'}, 'aac': {'aac'}, 'ogg': {'vorbis'}, 'opus': {'opus'}, 'flac': {'flac'}}
HIGH_RES = {'wav': 'pcm_s24le', 'aiff': 'pcm_s24be'}
COVER_CONTAINERS = {'mp3', 'ipod', 'flac'}
LOSSY = {'mp3', 'm4a', 'aac', 'ogg', 'opus'}
DEFAULT_BITRATE = '192k'
OPUS_BITRATE = '128k'
OPUS_RATES = (8000, 12000, 16000, 24000, 48000)
OPUS_LAYOUTS = 'aformat=channel_layouts=7.1|5.1|stereo|mono'
OGG_QUALITY = '6'
OGG_MAX_QUALITY = '10'


def cover_args(container: str, info: Dict[str, Any]) -> List[str]:
    if info.get('cover') is None or container not in COVER_CONTAINERS:
        return ['-vn']
    return ['-map', f"0:{info['cover']}", '-c:v', 'copy', '-disposition:v', 'attached_pic']


def encode_args(output_format: str, info: Dict[str, Any], options: Dict[str, Any], best_quality: bool = False) -> List[str]:
    container, codec = CODECS[output_format]
    bitrate = options.get('bitrate')
    sample_rate = options.get('sample_rate')
    if bitrate is not None and not re.fullmatch(r'\d{2,3}k', str(bitrate)):
        raise ConversionError('Invalid bitrate')
    if sample_rate is not None:
        if not str(sample_rate).isdigit() or not 8000 <= int(sample_rate) <= 192000:
            raise ConversionError('Invalid sample rate')
    args = ['-map', '0:a:0', *cover_args(container, info), '-map_metadata', '0']
    if bitrate is None and sample_rate is None and info['audio']['codec'] in COPY_CODECS.get(output_format, ()):
        return [*args, '-c:a', 'copy', '-f', container]
    if info['audio']['bits'] > 16:
        codec = HIGH_RES.get(output_format, codec)
    args += ['-c:a', codec]
    if output_format == 'ogg' and (bitrate is None or best_quality):
        args += ['-q:a', OGG_MAX_QUALITY if best_quality else OGG_QUALITY]
    elif output_format in LOSSY:
        args += ['-b:a', str(bitrate or (OPUS_BITRATE if output_format == 'opus' else DEFAULT_BITRATE))]
    if output_format == 'opus':
        args += ['-af', OPUS_LAYOUTS]
        sample_rate = next((rate for rate in OPUS_RATES if rate >= int(sample_rate)), OPUS_RATES[-1]) if sample_rate else None
    if sample_rate:
        args += ['-ar', str(sample_rate)]
    return [*args, '-f', container]


class AudioConverter(BaseConverter):
    def convert(self, input_path: str, output_path: str, output_format: str,
                options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        output_format = output_format.lower()
        if output_format not in CODECS:
            raise UnsupportedFormatError(output_format, sorted(CODECS))
        try:
            self.report_progress(3)
            info = ffmpeg.probe(input_path)
            if not info['audio']:
                raise ConversionError('This file has no audio track', code='err_no_audio')
            self.note('note_audio_tracks', len(info['audios']) - 1)

            def encode(best_quality=False):
                return ffmpeg.run(
                    ['-i', input_path, *encode_args(output_format, info, options or {}, best_quality), output_path],
                    info['duration'], lambda share: self.report_progress(5 + int(share * 93)), lambda: self.is_cancelled,
                )
            try:
                done = encode()
            except ffmpeg.FFmpegError:
                if output_format != 'ogg' or not (options or {}).get('bitrate'):
                    raise
                done = encode(best_quality=True)
        except ffmpeg.FFmpegError as e:
            ffmpeg.remove_partial(output_path)
            raise ConversionError(f'Audio conversion failed: {e}')
        if not done:
            ffmpeg.remove_partial(output_path)
            return None
        self.report_progress(100)
        return output_path

    @staticmethod
    def get_supported_input_formats() -> set:
        return set(INPUTS['audio'])

    @staticmethod
    def get_supported_output_formats() -> set:
        return set(OUTPUTS['audio'])
