import os
import zipfile

CHUNK = 1024 * 1024
LARGE = 2 ** 31 - 1


class Outbox:
    def __init__(self):
        self.parts = []

    def write(self, data):
        self.parts.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def take(self):
        data, self.parts = b''.join(self.parts), []
        return data


def free_name(name, used):
    stem, extension = os.path.splitext(name)
    counter = 2
    while name.lower() in used:
        name = f'{stem}_{counter}{extension}'
        counter += 1
    used.add(name.lower())
    return name


def zip_stream(files):
    outbox, used = Outbox(), set()
    with zipfile.ZipFile(outbox, 'w', zipfile.ZIP_STORED) as archive:
        for path, name in files:
            if not os.path.isfile(path):
                continue
            info = zipfile.ZipInfo.from_file(path, free_name(name, used), strict_timestamps=False)
            with open(path, 'rb') as source, archive.open(info, 'w', force_zip64=info.file_size > LARGE) as target:
                while chunk := source.read(CHUNK):
                    target.write(chunk)
                    yield outbox.take()
    yield outbox.take()
