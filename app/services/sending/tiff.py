import struct

SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
EXIF, GPS, INTEROP = 0x8769, 0x8825, 0xA005
THUMB_START, THUMB_SIZE = 0x0201, 0x0202
MAX_FOLDERS = 5000
MAX_TAGS = 4096


class Tag:
    def __init__(self, folder, number, kind, count, place, size):
        self.folder, self.number, self.kind, self.count, self.place, self.size = folder, number, kind, count, place, size


class Folder:
    def __init__(self, name, place, tags, following):
        self.name, self.place, self.tags, self.following = name, place, tags, following


class Tiff:
    def __init__(self, data, start=0, photo=True):
        self.data, self.start = data, start
        mark = bytes(data[start:start + 4])
        self.order = {b'II*\0': '<', b'MM\0*': '>'}.get(mark)
        self.folders = []
        if self.order:
            self.walk(photo)

    def number(self, form, place):
        try:
            return struct.unpack_from(self.order + form, self.data, self.start + place)[0]
        except struct.error:
            return None

    def walk(self, photo):
        waiting, seen = [('main', self.number('I', 4))], set()
        while waiting and len(self.folders) < MAX_FOLDERS:
            name, place = waiting.pop(0)
            if not place or place in seen:
                continue
            seen.add(place)
            folder = self.read(name, place)
            if not folder:
                continue
            self.folders.append(folder)
            waiting += [({EXIF: 'exif', GPS: 'gps', INTEROP: 'interop'}[tag.number], self.whole(tag)) for tag in folder.tags if tag.number in (EXIF, GPS, INTEROP)]
            if name in ('main', 'page') and folder.following:
                waiting.append(('thumbnail' if photo else 'page', folder.following))

    def read(self, name, place):
        count = self.number('H', place)
        if not count or count > MAX_TAGS or self.start + place + 2 + count * 12 > len(self.data):
            return None
        tags = []
        for index in range(count):
            at = place + 2 + index * 12
            number, kind, amount = self.number('H', at), self.number('H', at + 2), self.number('I', at + 4)
            size = SIZES.get(kind, 1) * amount
            where = at + 8 if size <= 4 else self.number('I', at + 8)
            if self.start + where + size <= len(self.data):
                tags.append(Tag(name, number, kind, amount, where, size))
        return Folder(name, place, tags, self.number('I', place + 2 + count * 12) or 0)

    def raw(self, tag):
        return bytes(self.data[self.start + tag.place:self.start + tag.place + tag.size])

    def whole(self, tag):
        return self.number('H' if tag.kind == 3 else 'I', tag.place)

    def text(self, tag):
        data = self.raw(tag)
        if tag.kind == 1:
            return data.decode('utf-16-le', 'replace').strip('\0 ')
        if data[:8] in (b'ASCII\0\0\0', b'UNICODE\0', b'JIS\0\0\0\0\0', bytes(8)) and tag.number == 0x9286:
            wide = data[:8] == b'UNICODE\0'
            data = data[8:].decode('utf-16-le' if self.order == '<' else 'utf-16-be', 'replace').encode() if wide else data[8:]
        return data.split(b'\0')[0].decode('utf-8', 'replace').strip() if tag.kind != 7 else data.replace(b'\0', b'').decode('utf-8', 'replace').strip()

    def ratios(self, tag):
        values = [(self.number('I', tag.place + index * 8), self.number('I', tag.place + index * 8 + 4)) for index in range(tag.count)]
        return [top / bottom if bottom else 0.0 for top, bottom in values]

    def folder(self, name):
        return next((folder for folder in self.folders if folder.name == name), None)

    def find(self, name, number):
        return next((tag for folder in self.folders if folder.name == name for tag in folder.tags if tag.number == number), None)

    def thumbnail(self):
        start, size = self.find('thumbnail', THUMB_START), self.find('thumbnail', THUMB_SIZE)
        if not start or not size:
            return None
        place, length = self.whole(start), self.whole(size)
        return (place, length) if length and self.start + place + length <= len(self.data) else None

    def blank(self, place, size):
        self.data[self.start + place:self.start + place + size] = bytes(size)

    def drop(self, unwanted):
        gone = {folder.name: [tag for tag in folder.tags if unwanted(folder.name, tag.number)] for folder in self.folders}
        thumbnail = self.thumbnail() if gone.get('thumbnail') else None
        if thumbnail:
            self.blank(*thumbnail)
        for folder in self.folders:
            tags = [tag for tag in folder.tags if unwanted(folder.name, tag.number)]
            if tags:
                self.rewrite(folder, tags)
        if thumbnail:
            main = self.folder('main')
            count = self.number('H', main.place)
            self.blank(main.place + 2 + count * 12, 4)

    def rewrite(self, folder, tags):
        gone = {tag.number for tag in tags}
        count = self.number('H', folder.place)
        entries = [bytes(self.data[self.start + folder.place + 2 + index * 12:self.start + folder.place + 14 + index * 12]) for index in range(count)]
        kept = [entry for entry in entries if struct.unpack_from(f'{self.order}H', entry)[0] not in gone]
        for tag in tags:
            if tag.size > 4:
                self.blank(tag.place, tag.size)
        body = struct.pack(f'{self.order}H', len(kept)) + b''.join(kept) + struct.pack(f'{self.order}I', folder.following)
        length = 2 + count * 12 + 4
        self.data[self.start + folder.place:self.start + folder.place + length] = body.ljust(length, b'\0')


def only_orientation(value):
    return b'II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0' + struct.pack('<H', value) + bytes(6)
