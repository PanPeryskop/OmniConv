import re
import struct
import zlib
from dataclasses import dataclass

from ...utils.exceptions import CodedError
from . import limits
from .inflate import BROKEN, CUT, DOUBTFUL, RAW, WHOLE, inflate

LOCAL, CENTRAL, ENDING, DESCRIPTOR = b'PK\x03\x04', b'PK\x01\x02', b'PK\x05\x06', b'PK\x07\x08'
SIGNATURES = (LOCAL, CENTRAL, ENDING, DESCRIPTOR, b'PK\x06\x06')
LOCAL_SIZE, CENTRAL_SIZE = 30, 46
STORED, DEFLATED = 0, 8
LOCKED, STREAMED, UTF8 = 0x1, 0x8, 0x800
UNKNOWN_SIZE = 0xFFFFFFFF
NAME_LIMIT = 1000
RANK = {WHOLE: 3, DOUBTFUL: 2, CUT: 1, BROKEN: 1}
PLAIN_VERSIONS = {*range(22), 25, 27, 45}
DRIVE = re.compile(r'^[A-Za-z]:')


@dataclass
class Part:
    name: str
    method: int
    start: int
    stop: int
    size: int
    state: str


@dataclass
class Listed:
    name: str
    method: int
    crc: int
    packed: int
    place: int
    extra: int
    name_size: int
    unpacked: int
    locked: int


def text_name(raw, flags):
    try:
        return raw.decode('utf-8' if flags & UTF8 or not raw.isascii() else 'ascii')
    except UnicodeDecodeError:
        return raw.decode('cp437')


def safe_name(name):
    pieces = [piece.strip() for piece in DRIVE.sub('', name.replace('\\', '/').replace('\0', '')).split('/')]
    return '/'.join(re.sub(r'[<>:"|?*\x00-\x1f]', '_', piece) for piece in pieces if piece not in ('', '.', '..'))


class ZipParts:
    def __init__(self, source, budget):
        self.source, self.budget, self.size = source, budget, len(source)
        self.listed = {}
        self.parts = {}
        self.unreadable = set()
        self.tried = self.copies = 0
        self.damaged = self.source[:4] != LOCAL
        self.read_list()
        self.places = {item.place: item.name for item in self.listed.values()}
        self.read_parts()
        self.read_listed_places()
        self.missing = [name for name in self.listed if name not in self.parts and not name.endswith('/')]

    def read_list(self):
        ending = self.source.rfind(ENDING)
        if ending < 0 or ending + 22 > self.size:
            self.damaged = True
            return
        count, length = struct.unpack('<HI', self.source[ending + 10:ending + 16])
        comment = struct.unpack('<H', self.source[ending + 20:ending + 22])[0]
        place = ending - length if length != UNKNOWN_SIZE and self.source[max(0, ending - length):ending - length + 4] == CENTRAL else self.source.find(CENTRAL)
        while 0 <= place and self.source[place:place + 4] == CENTRAL and place + CENTRAL_SIZE <= self.size:
            place = self.read_listed(place)
        if count != 0xFFFF and count != len(self.listed) or ending + 22 + comment != self.size:
            self.damaged = True

    def read_listed(self, place):
        head = struct.unpack('<HHHHHIIIHHHHHII', self.source[place + 6:place + CENTRAL_SIZE])
        version, flags, method, _time, _date, crc, packed, unpacked, name_size, extra, comment, _disk, _inner, _outer, offset = head
        name = text_name(self.source[place + CENTRAL_SIZE:place + CENTRAL_SIZE + name_size], flags)
        self.check_version(version, method)
        self.listed[name] = Listed(name, method, crc, packed, offset, extra, name_size, unpacked, flags & LOCKED)
        self.count()
        return place + CENTRAL_SIZE + name_size + extra + comment

    def check_version(self, version, method):
        if version & 0xFF not in PLAIN_VERSIONS and method in (STORED, DEFLATED):
            self.damaged = True

    def count(self):
        self.tried += 1
        if self.tried > limits.MAX_PARTS * 2:
            raise CodedError('err_repair_too_large', 'The file has too many parts')

    def read_parts(self):
        place = self.source.find(LOCAL)
        while place >= 0:
            self.count()
            place = self.source.find(LOCAL, max(place + 4, self.read_part(place)))

    def read_part(self, place):
        if place + LOCAL_SIZE > self.size:
            return self.size
        version, flags, method, _time, _date, crc, packed, unpacked, name_size, extra = struct.unpack('<HHHHHIIIHH', self.source[place + 4:place + LOCAL_SIZE])
        if not 0 < name_size <= NAME_LIMIT or method > 99:
            return place + 4
        start = place + LOCAL_SIZE + name_size + extra
        name = text_name(self.source[place + LOCAL_SIZE:place + LOCAL_SIZE + name_size], flags)
        if name not in self.listed and place in self.places:
            name = self.places[place]
            self.damaged = True
        if start > self.size and place + LOCAL_SIZE + name_size > self.size:
            return self.size
        known = self.listed.get(name)
        self.check_version(version, method)
        if flags & LOCKED and (known is None or known.locked):
            raise CodedError('err_archive_password', 'The archive is password protected')
        if name.endswith('/'):
            return start
        if known and not flags & STREAMED and UNKNOWN_SIZE not in (packed, unpacked, known.packed, known.unpacked) and (method, crc, packed, unpacked) != (known.method, known.crc, known.packed, known.unpacked) or known and known.locked != flags & LOCKED:
            self.damaged = True
        if flags & STREAMED and not packed or packed == UNKNOWN_SIZE:
            packed, crc = (known.packed, known.crc) if known and known.packed != UNKNOWN_SIZE else (None, None)
        return self.take(name, method, start, packed, crc, known)

    def read_listed_places(self):
        for item in self.listed.values():
            if item.name in self.parts and self.parts[item.name].state == WHOLE or item.name.endswith('/'):
                continue
            for extra in dict.fromkeys((item.extra, 0)):
                start = item.place + LOCAL_SIZE + item.name_size + extra
                if start < self.size and self.source[item.place:item.place + 4] != LOCAL:
                    self.take(item.name, item.method, start, item.packed, item.crc, item, certain=True)

    def follows(self, stop):
        return stop == self.size or self.source[stop:stop + 4] in SIGNATURES

    def take(self, name, method, start, packed, crc, known, certain=False):
        size_known = packed is not None and start + packed <= self.size and self.follows(start + packed)
        if method == DEFLATED:
            found = inflate(self.source, start, start + packed if size_known else self.size, RAW, self.budget, keep=False)
            stop, size, state, sums = found.stop, found.size, found.state, found.crc
            if state == WHOLE and crc is None:
                crc = self.described(stop)
        elif method == STORED:
            stop = start + packed if size_known else self.next_mark(start)
            size, sums = stop - start, self.sum_of(start, stop)
            state = WHOLE if size_known or crc is not None and sums == crc else CUT
        else:
            self.unreadable.add(name)
            return start + packed if size_known else start
        if state == WHOLE and crc is not None and sums != crc and (known is None or sums != known.crc):
            state = DOUBTFUL
        after = start + packed if size_known else stop if state == WHOLE or method == STORED else start
        if state == WHOLE and packed is not None and stop - start != packed:
            self.damaged = True
        if state != WHOLE and method == DEFLATED and not size_known:
            mark = self.source.find(LOCAL, start, stop)
            if mark >= 0:
                found = inflate(self.source, start, mark, RAW, self.budget, keep=False)
                stop, size, state = mark, found.size, found.state if found.state != WHOLE else DOUBTFUL
        if certain and state != WHOLE:
            return after
        self.remember(Part(name, method, start, stop, size, state))
        return after

    def next_mark(self, start):
        places = [place for place in (self.source.find(mark, start) for mark in SIGNATURES) if place >= 0]
        return min(places, default=self.size)

    def described(self, stop):
        place = stop + 4 if self.source[stop:stop + 4] == DESCRIPTOR else stop
        if self.follows(place + 12) and place + 12 < self.size or self.source[stop:stop + 4] == DESCRIPTOR and place + 4 <= self.size:
            return struct.unpack('<I', self.source[place:place + 4])[0]
        return None

    def sum_of(self, start, stop):
        crc = 0
        for place in range(start, stop, 1 << 20):
            block = self.source[place:min(stop, place + (1 << 20))]
            self.budget.spend(len(block))
            crc = zlib.crc32(block, crc)
        return crc

    def remember(self, part):
        known = self.listed.get(part.name)
        if known and known.unpacked not in (UNKNOWN_SIZE, part.size):
            self.damaged = True
        before = self.parts.get(part.name)
        self.copies += before is not None
        if before is None or (RANK[part.state], part.size) >= (RANK[before.state], before.size) or part.state == WHOLE:
            self.parts[part.name] = part

    def read(self, name, most=None):
        part = self.parts[name]
        most = limits.MAX_PART if most is None else most
        if part.size > most:
            raise CodedError('err_repair_too_large', 'The file unpacks to too much data')
        if part.method == STORED:
            return self.source[part.start:part.stop]
        return inflate(self.source, part.start, self.size if part.state == BROKEN else part.stop, RAW, self.budget, most).data

    def whole(self):
        states = {part.state for part in self.parts.values()}
        return bool(self.parts) and states == {WHOLE} and not (self.missing or self.damaged or self.unreadable or self.copies)
