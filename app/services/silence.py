import functools
import os
import re
from fractions import Fraction

import numpy

from . import ffmpeg
from .worker import WorkerFailed

SOUND_RATE = 48000
VOICE_RATE = 16000
PAUSES = {'short': 0.3, 'normal': 0.6, 'long': 1.2}
FADE_SECONDS = 0.008
MAX_FPS = 60
KEPT_SOUND = {'mp3': ['-c:a', 'libmp3lame', '-b:a', '128k'], 'm4a': ['-c:a', 'aac', '-b:a', '128k'], 'wav': ['-c:a', 'pcm_s16le'], 'flac': ['-c:a', 'flac'], 'ogg': ['-c:a', 'libvorbis', '-q:a', '5']}
COPY_BLOCK = SOUND_RATE * 60


@functools.lru_cache(maxsize=1)
def filter_file_option():
    found = re.search(r'ffmpeg version n?(\d+)\.', ffmpeg._capture([ffmpeg.ffmpeg_path(), '-version']).stdout)
    return '-filter_script:v' if found and int(found[1]) < 7 else '-/filter:v'


def video_encoder():
    if ffmpeg.has_graphics_encoder():
        return ['-c:v', 'h264_nvenc', '-preset', 'p5', '-rc', 'vbr', '-cq', '21', '-b:v', '0', '-pix_fmt', 'yuv420p']
    return ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p']


def voice_track(path, target, duration, on_share, stopped):
    return ffmpeg.run(['-i', path, '-vn', '-ac', '1', '-ar', str(VOICE_RATE), '-f', 's16le', target], duration, on_share, stopped)


def kept_parts(spoken, total, pause):
    edge = pause / 2
    parts = []
    for start, end in spoken:
        start, end = max(0.0, start - edge), min(total, end + edge)
        if parts and start <= parts[-1][1]:
            parts[-1][1] = max(parts[-1][1], end)
        else:
            parts.append([start, end])
    return parts


def in_frames(parts, fps, total):
    frames, last = [], int(total * fps)
    for start, end in parts:
        first, after = int(start * fps), min(last, int(end * fps) + 1)
        if frames and first <= frames[-1][1]:
            frames[-1][1] = max(frames[-1][1], after)
        elif after > first:
            frames.append([first, after])
    return frames


def frame_rule(frames):
    if len(frames) == 1:
        first, after = frames[0]
        return f'between(n\\,{first}\\,{after - 1})'
    middle = len(frames) // 2
    return f'if(lt(n\\,{frames[middle][0]})\\,{frame_rule(frames[:middle])}\\,{frame_rule(frames[middle:])})'


def cut_sound(source, target, frames, fps, channels):
    sound = numpy.memmap(source, dtype=numpy.int16, mode='r')
    count = len(sound) // channels
    fade = int(FADE_SECONDS * SOUND_RATE)
    with open(target, 'wb') as output:
        for first, after in frames:
            start, end = (min(count, int(Fraction(edge) * SOUND_RATE / fps)) for edge in (first, after))
            missing = int(Fraction(after - first) * SOUND_RATE / fps) - (end - start)
            for at in range(start, end, COPY_BLOCK):
                block = numpy.array(sound[at * channels:min(end, at + COPY_BLOCK) * channels]).reshape(-1, channels)
                ramp = numpy.linspace(0, 1, fade)[:, None]
                if at == start and len(block) > fade:
                    block[:fade] = (block[:fade] * ramp).astype(numpy.int16)
                if at + COPY_BLOCK >= end and len(block) > fade:
                    block[-fade:] = (block[-fade:] * ramp[::-1]).astype(numpy.int16)
                output.write(block.tobytes())
            if missing > 0:
                output.write(b'\0' * (missing * channels * 2))
    del sound


def output_extension(item):
    if item.extension in KEPT_SOUND:
        return item.extension
    return None


def cut_silence(item, options, context, script):
    info = ffmpeg.probe(item.path)
    if not info['audio']:
        raise WorkerFailed('This file has no sound', code='err_speech_no_audio')
    video, pause = info['video'], PAUSES[options['pause']]
    folder = os.path.dirname(context.target('sound.raw'))
    voice, full, cut = (os.path.join(folder, name) for name in ('voice.raw', 'full.raw', 'cut.raw'))
    with context.part(0, 0.15) as part:
        if not voice_track(item.path, voice, info['duration'], part.report, context.stopped):
            context.check()
    total = max(info['duration'], os.path.getsize(voice) / 2 / VOICE_RATE)
    found = context.worker(script, {'task': 'speech_parts', 'audio': voice, 'pause_ms': int(pause * 1000), 'pad_ms': 30})
    os.remove(voice)
    if not found['parts']:
        raise WorkerFailed('No speech was found', code='err_speech_none')
    fps = Fraction(min(MAX_FPS, video['fps'])).limit_denominator(1001) if video else Fraction(100)
    frames = in_frames(kept_parts(found['parts'], total, pause), fps, total)
    channels = 2
    with context.part(0.2, 0.2) as part:
        if not ffmpeg.run(
            ['-i', item.path, '-map', '0:a:0', '-vn', '-ac', str(channels), '-ar', str(SOUND_RATE), '-af', 'aresample=async=1:first_pts=0', '-f', 's16le', full],
            total, part.report, context.stopped,
        ):
            context.check()
    cut_sound(full, cut, frames, fps, channels)
    os.remove(full)
    kept = float(sum(after - first for first, after in frames) / fps)
    made = context.product(item, 'mp4' if video else output_extension(item) or 'mp3', 'silence')
    sound = ['-f', 's16le', '-ar', str(SOUND_RATE), '-ac', str(channels), '-i', cut]
    if video:
        rule = os.path.join(folder, 'filter.txt')
        with open(rule, 'w', encoding='ascii') as handle:
            handle.write(f"fps=fps={fps.numerator}/{fps.denominator}:start_time=0,select='{frame_rule(frames)}',setpts=N/({fps.numerator}/{fps.denominator})/TB")
        arguments = ['-i', item.path, *sound, filter_file_option(), rule, '-map', '0:v:0', '-map', '1:a:0', '-fps_mode', 'passthrough', *video_encoder(), '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', '-shortest', made.path]
    else:
        arguments = [*sound, *KEPT_SOUND.get(made.extension, KEPT_SOUND['mp3']), made.path]
    with context.part(0.4, 0.6) as part:
        if not ffmpeg.run(arguments, kept, part.report, context.stopped):
            context.check()
    os.remove(cut)
    context.note('note_silence_cut', max(1, round((total - kept) / 60)) if total - kept >= 30 else 0)
    return made
