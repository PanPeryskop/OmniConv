import zlib
from dataclasses import dataclass

CHUNK = 64 * 1024
WHOLE, CUT, BROKEN, DOUBTFUL = 'whole', 'cut', 'broken', 'doubtful'
RAW, WRAPPED = -zlib.MAX_WBITS, zlib.MAX_WBITS


@dataclass
class Unpacked:
    data: bytes
    state: str
    stop: int
    size: int
    crc: int


def pieces(reader, block, spend):
    while block:
        piece = reader.decompress(block, CHUNK * 4)
        spend(len(piece))
        yield piece
        if reader.eof or not piece and block == reader.unconsumed_tail:
            return
        block = reader.unconsumed_tail


def last_good(reader, block):
    found = bytearray()
    for index in range(len(block)):
        try:
            found += reader.decompress(block[index:index + 1])
        except zlib.error:
            break
    return bytes(found)


def inflate(source, start, stop, bits, budget, most=None, keep=True, trim=False):
    reader, kept, size, crc, position, state = zlib.decompressobj(bits), [], 0, 0, start, CUT

    def add(piece):
        nonlocal size, crc
        size += len(piece)
        crc = zlib.crc32(piece, crc)
        if most is not None and size > most and not trim:
            budget.spend(budget.left + 1)
        if keep:
            kept.append(piece)

    while position < stop and not reader.eof and not (trim and size >= most):
        block = source[position:min(stop, position + CHUNK)]
        before, made = reader.copy(), 0
        try:
            for piece in pieces(reader, block, budget.spend):
                add(piece)
                made += len(piece)
        except zlib.error:
            add(last_good(before, block)[made:])
            state = BROKEN
            break
        position += len(block) - len(reader.unused_data)
    return Unpacked(b''.join(kept), WHOLE if reader.eof else state, position, size, crc)
