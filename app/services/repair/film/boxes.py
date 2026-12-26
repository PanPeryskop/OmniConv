BOXED = ('mp4', 'mov', 'm4v', '3gp', 'm4a', 'alac')
SEARCH = 4 * 1024 * 1024


def boxes(source, limit=10_000):
    place, end = 0, len(source)
    while place + 8 <= end and limit:
        size, kind = int.from_bytes(source[place:place + 4]), bytes(source[place + 4:place + 8])
        head = 8
        if size == 1 and place + 16 <= end:
            size, head = int.from_bytes(source[place + 8:place + 16]), 16
        elif not size:
            size = end - place
        if size < head or not kind.isalnum():
            return
        yield kind.decode('latin-1'), place, head, size
        place, limit = place + size, limit - 1


def media_start(source):
    for kind, place, head, _size in boxes(source):
        if kind == 'mdat':
            return place + head
    place = source.find(b'mdat', 4, SEARCH)
    if place < 0:
        return 0
    return place + (12 if int.from_bytes(source[place - 4:place]) == 1 else 4)
