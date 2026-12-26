import mmap
import os

import av

from ....utils.exceptions import CodedError
from ... import ffmpeg
from ..notes import Notes
from . import whole
from .boxes import BOXED, media_start
from .pattern import learn
from .rebuild import rebuild

LEAST_SECONDS = 0.5
SMALL_LOSS = 1.5
FULL = 0.999
MOST_SPOTS = 10


def clock(seconds):
    minutes, second = divmod(int(seconds), 60)
    hours, minute = divmod(minutes, 60)
    return f'{hours}:{minute:02}:{second:02}' if hours else f'{minute}:{second:02}'


def patterns(samples):
    for sample in samples:
        try:
            found = whole.has_index(sample) and learn(sample)
        except (av.FFmpegError, ffmpeg.FFmpegError, ValueError, IndexError):
            continue
        if found:
            yield found


def without_index(path, source, claimed, target, notes, samples, report):
    if claimed not in BOXED or not media_start(source):
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    if not samples:
        raise CodedError('err_film_needs_sample', 'The recording was not finished, so another one from the same device is needed')
    problem = CodedError('err_film_other_sample', 'The other film was recorded in another way')
    for pattern in patterns(samples):
        found = Notes()
        try:
            seconds = rebuild(source, target, pattern, found, report)
        except CodedError as error:
            problem = error
            continue
        if seconds is None:
            raise CodedError('err_repair_slow', 'The repair took too long')
        if not whole.fits(target):
            continue
        notes += found
        notes.add('note_film_built', time=clock(seconds))
        if pattern.picture and not pattern.sound and ffmpeg.probe(pattern.path)['audio']:
            notes.add('note_film_no_sound')
        return True
    raise problem


def repair_film(path, claimed, target, notes, samples=(), report=lambda _share: False):
    size = os.path.getsize(path)
    with open(path, 'rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as source:
        if not whole.has_index(path):
            made = without_index(path, source, claimed, target, notes, samples, report)
            return claimed, made
        cut = whole.is_cut(source, claimed)
    kind = whole.real_kind(path, claimed)

    def stopped():
        return report(0.3)

    promised = ffmpeg.probe(path)['duration']
    complaints = whole.complaints_of(path, stopped)
    real = whole.seconds_of(path)
    if not cut and not complaints and promised and promised - real < SMALL_LOSS:
        spots = whole.bad_pictures(path, stopped)
        if spots:
            notes.add('note_film_spots', len(spots), times=', '.join(clock(spot) for spot in spots[:MOST_SPOTS]) + (' …' if len(spots) > MOST_SPOTS else ''))
        return kind, False
    report(0.5)
    try:
        if not size or not whole.remux(path, target, kind, stopped):
            raise CodedError('err_repair_slow', 'The repair took too long')
        saved = whole.seconds_of(target)
    except (ffmpeg.FFmpegError, av.FFmpegError) as error:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered') from error
    if saved < LEAST_SECONDS:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    if promised and saved < promised * FULL and promised - saved > SMALL_LOSS:
        notes.add('note_film_part', time=clock(saved), whole=clock(promised))
    else:
        notes.add('note_film_order', time=clock(saved))
    return kind, True
