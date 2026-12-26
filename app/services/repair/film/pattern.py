from dataclasses import dataclass, field

import av

WATCHED = 3000
MOST_PACKETS = 200_000
NAL_CODECS = ('h264', 'hevc')
SPARE = 6


@dataclass
class Picture:
    codec: str
    prefix: int
    rate: float
    starts: set = field(default_factory=set)
    longest: int = 0
    reordered: bool = False


@dataclass
class Sound:
    rate: int
    layout: str
    extradata: bytes
    bit_rate: int
    starts: set = field(default_factory=set)
    longest: int = 0
    frame: float = 0.0
    run: int = 0


@dataclass
class Pattern:
    path: str
    picture: Picture | None
    sound: Sound | None


def signature(codec, data, place):
    if codec == 'h264':
        return data[place], data[place + 1] >> 5
    return data[place], data[place + 1], data[place + 2] >> 6


def begins_picture(codec, data, place):
    if codec == 'h264':
        return data[place] & 31 in (1, 5) and bool(data[place + 1] & 128)
    return data[place] >> 1 & 63 < 32 and bool(data[place + 2] & 128)


def is_slice(codec, first):
    return first & 31 in (1, 5) if codec == 'h264' else first >> 1 & 63 < 32


def is_key(codec, first):
    return first & 31 == 5 if codec == 'h264' else 16 <= (first >> 1 & 63) <= 21


def prefix_of(codec, extradata):
    if not extradata or extradata[0] != 1 or len(extradata) < 23:
        return (extradata[4] & 3) + 1 if codec == 'h264' and extradata and extradata[0] == 1 and len(extradata) > 6 else 0
    return (extradata[4 if codec == 'h264' else 21] & 3) + 1


def units(data, prefix):
    place = 0
    while place + prefix + 3 <= len(data):
        size = int.from_bytes(data[place:place + prefix])
        if size < 3:
            return
        yield place + prefix, size
        place += prefix + size


def opened_picture(stream):
    codec = stream.codec_context.name
    extradata = stream.codec_context.extradata
    prefix = prefix_of(codec, extradata) if codec in NAL_CODECS else 0
    if not prefix:
        return None
    return Picture(codec, prefix, float(stream.average_rate or stream.guessed_rate or 30))


def opened_sound(stream):
    context = stream.codec_context
    if context.name != 'aac' or not context.extradata:
        return None
    return Sound(context.sample_rate, context.layout.name, bytes(context.extradata), stream.bit_rate or context.bit_rate or 0)


def learn(path):
    with av.open(path) as film:
        videos = [stream for stream in film.streams.video if stream.codec_context.name in NAL_CODECS]
        picture = opened_picture(videos[0]) if videos else None
        sound = opened_sound(film.streams.audio[0]) if film.streams.audio else None
        streams = ([videos[0]] if picture else []) + ([film.streams.audio[0]] if sound else [])
        if not streams:
            return None
        heard, seen, frames, run_end, run = 0, 0, 0, None, 0
        for number, packet in enumerate(film.demux(streams)):
            if not packet.size:
                continue
            data = bytes(packet)
            if packet.stream.type == 'video':
                seen += 1
                picture.reordered |= packet.pts is not None and packet.dts is not None and packet.pts != packet.dts
                for place, size in units(data, picture.prefix):
                    picture.starts.add(signature(picture.codec, data, place))
                    picture.longest = max(picture.longest, size)
            else:
                heard, frames = heard + packet.size, frames + 1
                sound.starts.add(data[0])
                sound.longest = max(sound.longest, packet.size)
                run = run + packet.size if packet.pos == run_end else packet.size
                run_end = packet.pos + packet.size if packet.pos is not None else None
                sound.run = max(sound.run, run)
            if number > MOST_PACKETS or seen > WATCHED and (not sound or frames > WATCHED):
                break
        if sound:
            sound.frame = heard / frames if frames else 0
        if sound and not frames:
            sound = None
        if picture and not seen:
            picture = None
    return Pattern(path, picture, sound) if picture or sound else None
