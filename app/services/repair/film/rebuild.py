import os
from fractions import Fraction

import av
import numpy as np

from ....utils.exceptions import CodedError
from .boxes import media_start
from .pattern import begins_picture, is_key, is_slice, signature
from .voice import Voice

STEP = 256 * 1024
CLOCK = 90_000
SMOOTH = 3
STEADY = 0.15
NEAR = 0.1
LEAST_POINTS = 4
GOOD_SOUND = 192_000
LEAST_PICTURES = 3
MOST_SILENCE = 20


class Walk:
    def __init__(self, source, pattern):
        self.source, self.end = source, len(source)
        self.picture, self.sound = pattern.picture, pattern.sound
        self.most = self.picture.longest * 4 + 65536 if self.picture else 0

    def unit(self, place):
        prefix = self.picture.prefix
        if place + prefix + 3 > self.end:
            return 0
        size = int.from_bytes(self.source[place:place + prefix])
        if not 3 <= size <= self.most or place + prefix + size > self.end:
            return 0
        return prefix + size if signature(self.picture.codec, self.source, place + prefix) in self.picture.starts else 0

    def certain(self, place):
        size = self.unit(place)
        if not size:
            return False
        after = place + size
        if after >= self.end - self.picture.prefix - 3 or self.unit(after):
            return True
        return bool(self.sound) and self.source[after] in self.sound.starts

    def next_picture(self, place):
        prefix = self.picture.prefix
        firsts = np.array(sorted({start[0] for start in self.picture.starts}), np.uint8)
        while place < self.end:
            data = np.frombuffer(self.source[place:place + STEP + prefix + 1], np.uint8)
            usable = len(data) - prefix
            if usable <= 0:
                break
            found = np.isin(data[prefix:prefix + usable], firsts)
            if prefix == 4:
                found &= data[:usable] <= self.most >> 24
            for offset in np.flatnonzero(found):
                if self.certain(place + int(offset)):
                    return place + int(offset)
            place += STEP
        return self.end

    def pictures(self, place):
        prefix, codec, begin, has_slice, key = self.picture.prefix, self.picture.codec, place, False, False
        while size := self.unit(place):
            first = self.source[place + prefix]
            starts = begins_picture(codec, self.source, place + prefix)
            if has_slice and (starts or not is_slice(codec, first)):
                yield begin, place - begin, key
                begin, has_slice, key = place, False, False
            has_slice |= is_slice(codec, first)
            key |= is_key(codec, first)
            place += size
        if has_slice:
            yield begin, place - begin, key

    def parts(self, place):
        while place < self.end:
            if self.picture and self.unit(place):
                last = place
                for picture in self.pictures(place):
                    yield 'picture', *picture
                    last = picture[0] + picture[1]
                if last > place:
                    place = last
                    continue
            after = self.next_picture(place + 1) if self.picture else self.end
            yield 'other', place, after - place, False
            place = after


class SoundFile:
    def __init__(self, path, sound):
        self.file = av.open(path, 'w', format='mp4')
        self.stream = self.file.add_stream('aac', rate=sound.rate, layout=sound.layout)
        self.stream.bit_rate = max(GOOD_SOUND, sound.bit_rate)
        self.samples = 0

    def add(self, frame):
        frame.pts, frame.time_base = self.samples, Fraction(1, self.stream.rate)
        self.samples += frame.samples
        self.file.mux(self.stream.encode(frame))

    def close(self):
        if self.samples:
            self.file.mux(self.stream.encode(None))
        self.file.close()


def times_of(count, points, rate):
    points = list(dict(points).items())
    if points and points[0][0]:
        points.insert(0, (0, 0.0))
    if len(points) < LEAST_POINTS or points[-1][1] <= points[0][1]:
        return np.arange(count) / rate
    seen, heard = np.array(points).T
    heard -= heard[0]
    pace = heard[-1] / seen[-1]
    if np.abs(heard - seen * pace).max() <= STEADY:
        return np.arange(count) * (1 / rate if abs(pace - 1 / rate) * seen[-1] <= NEAR else pace)
    times = np.interp(np.arange(count), seen, heard) + np.maximum(0, np.arange(count) - seen[-1]) * pace
    reach = min(round(rate) * SMOOTH // 2, count // 4)
    padded = np.pad(times, reach, mode='reflect', reflect_type='odd')
    times = np.convolve(padded, np.ones(2 * reach + 1) / (2 * reach + 1), 'valid')
    return np.maximum.accumulate(times - times[0]) + np.arange(count) / CLOCK


def shown_order(source, pictures, template, stopped):
    decoder = av.CodecContext.create(template.codec_context.name, 'r')
    decoder.extradata = template.codec_context.extradata
    decoder.thread_type = 'AUTO'
    order, position = [], 0

    def take(packet):
        nonlocal decoder
        try:
            order.extend(frame.pts for frame in decoder.decode(packet) if frame.pts is not None)
        except av.FFmpegError:
            return

    for position, (place, size, _key) in enumerate(pictures):
        if stopped(position / len(pictures)):
            return None
        packet = av.Packet(source[place:place + size])
        packet.pts = packet.dts = position
        take(packet)
    take(None)
    return order


def shown_times(order, count):
    places = np.full(count, -1)
    known = list(dict.fromkeys(order))
    places[known] = np.arange(len(known))
    if len(known) < count:
        rank = np.interp(np.arange(count), np.sort(known), np.arange(len(known))) if known else np.arange(count)
        loose = np.where(places < 0, rank, places)
        places = np.empty(count, int)
        places[np.argsort(loose, kind='stable')] = np.arange(count)
    return places


def write(target, source, pattern, pictures, times, places, sound_path):
    with av.open(pattern.path) as sample, av.open(target, 'w', options={'movflags': 'faststart'}) as film:
        template = next((stream for stream in sample.streams.video if stream.codec_context.name in ('h264', 'hevc')), None) if pictures else None
        video = film.add_stream_from_template(template) if template else None
        sound_file = av.open(sound_path) if sound_path else None
        audio = film.add_stream_from_template(sound_file.streams.audio[0]) if sound_file else None
        packets = (packet for packet in sound_file.demux(audio=0) if packet.size) if sound_file else iter(())
        waiting = next(packets, None)
        base = Fraction(1, CLOCK)
        if video:
            video.time_base = base
        ticks = np.round(times * CLOCK).astype(np.int64)
        late = max(0, int((np.arange(len(pictures)) - places).max())) if len(pictures) else 0
        shift = int(ticks[late]) if late and late < len(ticks) else 0
        for number, (place, size, key) in enumerate(pictures):
            while waiting and waiting.dts is not None and waiting.dts * waiting.time_base <= times[number]:
                waiting.stream = audio
                film.mux(waiting)
                waiting = next(packets, None)
            packet = av.Packet(source[place:place + size])
            packet.stream, packet.time_base, packet.is_keyframe = video, base, key
            packet.dts, packet.pts = int(ticks[number]) - shift, int(ticks[places[number]])
            packet.pts = max(packet.pts, packet.dts)
            film.mux(packet)
        while waiting:
            waiting.stream = audio
            film.mux(waiting)
            waiting = next(packets, None)
        if sound_file:
            sound_file.close()


def rebuild(source, target, pattern, notes, stopped=lambda _share: False):
    walk, pictures, points, holes = Walk(source, pattern), [], [], 0
    voice = Voice(pattern.sound, bool(pattern.picture)) if pattern.sound else None
    draft = f'{target}.sound.mp4'
    sound = SoundFile(draft, pattern.sound) if voice else None
    try:
        start = media_start(source)
        for kind, place, size, key in walk.parts(start):
            if stopped((place - start) / max(1, len(source) - start) * 0.6):
                return None
            if kind == 'picture':
                pictures.append((place, size, key))
                continue
            heard = 0
            if voice and (not pattern.picture or size <= pattern.sound.run * 4 + 65536):
                for frame in voice.frames(source[place:place + size]):
                    sound.add(frame)
                    heard += 1
                    if voice.lost > MOST_SILENCE * pattern.sound.rate and voice.lost * 2 > sound.samples:
                        raise CodedError('err_film_other_sample', 'The other film was recorded in another way')
                if pictures and place + size < len(source):
                    points.append((len(pictures), sound.samples / pattern.sound.rate))
            if not heard:
                holes += size > STEP
        if sound:
            sound.close()
        seconds = sound.samples / pattern.sound.rate if sound else 0
        if pattern.picture and len(pictures) < LEAST_PICTURES or not pictures and seconds < 1:
            raise CodedError('err_film_other_sample', 'The other film was recorded in another way')
        rate = pattern.picture.rate if pattern.picture else 1
        times, places = times_of(len(pictures), points, rate), np.arange(len(pictures))
        if pattern.picture and pattern.picture.reordered:
            with av.open(pattern.path) as sample:
                order = shown_order(source, pictures, next(stream for stream in sample.streams.video if stream.codec_context.name == pattern.picture.codec), lambda share: stopped(0.6 + share * 0.3))
            if order is None:
                return None
            places = shown_times(order, len(pictures))
        write(target, source, pattern, pictures, times, places, draft if seconds else None)
    finally:
        if sound and not sound.file.input_was_opened:
            sound.file.close()
        if os.path.exists(draft):
            os.remove(draft)
    notes.add('note_film_holes', holes)
    if voice:
        notes.add('note_film_silence', round(voice.lost / pattern.sound.rate))
    return max(seconds, float(times[-1]) + 1 / rate if len(times) else 0)
