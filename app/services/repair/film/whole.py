import os

import av

from ... import ffmpeg
from .boxes import BOXED, boxes

MUXERS = {
    'mp4': 'mp4', 'm4v': 'mp4', 'mov': 'mov', '3gp': '3gp', 'm4a': 'ipod', 'mkv': 'matroska', 'webm': 'webm', 'avi': 'avi', 'wmv': 'asf', 'wma': 'asf', 'flv': 'flv',
    'mpeg': 'mpeg', 'mpg': 'mpeg', 'vob': 'vob', 'ts': 'mpegts', 'mts': 'mpegts', 'mp3': 'mp3', 'wav': 'wav', 'ogg': 'ogg', 'opus': 'ogg', 'flac': 'flac', 'aac': 'adts', 'ac3': 'ac3',
    'eac3': 'eac3', 'dts': 'dts', 'tta': 'tta', 'wv': 'wv', 'aiff': 'aiff',
}
KINDS = {
    'matroska,webm': 'mkv', 'avi': 'avi', 'asf': 'wmv', 'flv': 'flv', 'mpeg': 'mpg', 'mpegts': 'ts', 'mp3': 'mp3', 'wav': 'wav', 'ogg': 'ogg', 'flac': 'flac', 'aac': 'aac',
}
MOST_KEYS = 4000
TRIED = 48


def has_index(path):
    try:
        ffmpeg.probe(path)
        return True
    except ffmpeg.FFmpegError:
        return False


def real_kind(path, claimed):
    with av.open(path) as film:
        name, films = film.format.name, bool([stream for stream in film.streams.video if stream.codec_context and stream.codec_context.name not in ffmpeg.COVER_CODECS])
        if name.startswith('mov,'):
            return claimed if claimed in BOXED else 'mp4' if films else 'm4a'
    if name == 'matroska,webm' and claimed == 'webm' or name in ('mpeg', 'vob') and claimed in ('mpeg', 'mpg', 'vob') or name == 'asf' and claimed == 'wma':
        return claimed
    if name == 'mpegts' and claimed == 'mts' or name == 'ogg' and claimed == 'opus':
        return claimed
    return KINDS.get(name, claimed)


def is_cut(source, claimed):
    if source[:4] == b'RIFF':
        return int.from_bytes(source[4:8], 'little') + 8 > len(source) + 1
    if claimed not in BOXED:
        return False
    end = 0
    for _kind, place, _head, size in boxes(source):
        end = place + size
    return end != len(source)


def complaints_of(path, stopped):
    found = []
    ffmpeg.run(['-i', path, '-map', '0:v?', '-map', '0:a?', '-c', 'copy', '-f', 'null', '-'], is_cancelled=stopped, complaints=found)
    return found


def seconds_of(path):
    longest = 0.0
    with av.open(path) as film:
        streams = [stream for stream in film.streams if stream.type in ('video', 'audio')]
        for packet in film.demux(streams):
            if packet.size and packet.pts is not None:
                longest = max(longest, float((packet.pts + (packet.duration or 0)) * packet.time_base))
        begin = min((float(stream.start_time * stream.time_base) for stream in streams if stream.start_time is not None), default=0.0)
    return max(0.0, longest - begin)


def bad_pictures(path, stopped):
    spots = []
    with av.open(path) as film:
        if not film.streams.video:
            return spots
        stream = film.streams.video[0]
        decoder = stream.codec_context
        decoder.thread_type = 'AUTO'
        decoder.skip_frame = 'NONKEY'
        last = None
        try:
            for number, frame in enumerate(film.decode(stream)):
                if stopped() or number > MOST_KEYS:
                    break
                if frame.is_corrupt and frame.time is not None and (last is None or frame.time - last > 5):
                    spots.append(frame.time)
                    last = frame.time
        except av.FFmpegError:
            pass
    return spots


def remux(path, target, kind, stopped):
    muxer = MUXERS.get(kind)
    if not muxer:
        raise ffmpeg.FFmpegError('This format cannot be written')
    extra = ['-movflags', '+faststart'] if kind in BOXED else []
    captions = ['-map', '0:s?', '-c:s', 'copy'] if kind in ('mkv', 'mp4', 'mov', 'm4v', 'webm') else []
    made = ffmpeg.run(['-fflags', '+genpts+discardcorrupt', '-err_detect', 'ignore_err', '-i', path, '-map', '0:v?', '-map', '0:a?', *captions, '-c', 'copy',
                       '-max_interleave_delta', '0', '-map_metadata', '0', *extra, '-f', muxer, target], is_cancelled=stopped)
    return made and os.path.getsize(target) > 0


def fits(path):
    seen = bad = 0
    with av.open(path) as film:
        if not film.streams.video:
            return True
        decoder = film.streams.video[0].codec_context
        decoder.thread_type = 'AUTO'
        for packet in film.demux(video=0):
            try:
                for frame in decoder.decode(packet):
                    seen, bad = seen + 1, bad + frame.is_corrupt
            except av.FFmpegError:
                seen, bad = seen + 1, bad + 1
            if seen >= TRIED:
                break
    return bad * 2 < seen
