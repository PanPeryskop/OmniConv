import io
import posixpath
import tarfile
import zipfile

from ...utils.exceptions import CodedError
from . import limits
from .inflate import WHOLE, inflate
from .zip_parts import safe_name

UNSURE_FOLDER = '_incomplete'
NAMED = 8
BLOCK = 512
GZIP = 31


class Collected:
    def __init__(self, target):
        self.archive, self.names, self.damaged, self.lost = zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED), set(), [], []

    def add(self, name, data, whole):
        name = safe_name(name) or 'file'
        name = name if whole else f'{UNSURE_FOLDER}/{name}'
        stem, extension = posixpath.splitext(name)
        number = 2
        while name.lower() in self.names:
            name, number = f'{stem}_{number}{extension}', number + 1
        self.names.add(name.lower())
        self.archive.writestr(name, data)
        if not whole:
            self.damaged.append(name.removeprefix(f'{UNSURE_FOLDER}/'))

    def close(self, notes, unknown):
        self.archive.close()
        if not self.names:
            raise CodedError('err_repair_nothing', 'Nothing could be recovered')
        notes.add('note_repair_files', len(self.names) - len(self.damaged))
        notes.add('note_repair_files_cut', len(self.damaged), names=listed(self.damaged), folder=UNSURE_FOLDER)
        notes.add('note_repair_files_lost', len(self.lost), names=listed(self.lost))
        if unknown:
            notes.add('note_repair_files_unknown')


def listed(names):
    return ', '.join(posixpath.basename(name) for name in names[:NAMED]) + (', …' if len(names) > NAMED else '')


def repair_archive(parts, target, notes):
    made = Collected(target)
    for name, part in parts.parts.items():
        data = parts.read(name, limits.MAX_UNPACKED)
        if data or part.state == WHOLE:
            made.add(name, data, part.state == WHOLE)
        else:
            made.lost.append(name)
    made.lost += [name for name in (*parts.missing, *parts.unreadable) if name not in parts.parts and name not in made.lost]
    made.close(notes, not parts.listed)


def octal(field):
    try:
        return int(field.strip(b' \0') or b'0', 8)
    except ValueError:
        return -1


def tar_head(block):
    if len(block) < BLOCK or not block.strip(b'\0'):
        return None
    if octal(block[148:156]) != sum(block[:148]) + 8 * 32 + sum(block[156:]):
        return None
    prefix = block[345:500].split(b'\0')[0] if block[257:262] == b'ustar' else b''
    name = b'/'.join(item for item in (prefix, block[:100].split(b'\0')[0]) if item)
    return name.decode('utf-8', 'replace'), octal(block[124:136]), block[156:157]


def tar_files(data, budget):
    place, long_name = 0, None
    while place + BLOCK <= len(data):
        budget.check_time()
        head = tar_head(data[place:place + BLOCK])
        if head is None or head[1] < 0:
            place += BLOCK
            continue
        name, size, kind = head
        body = data[place + BLOCK:place + BLOCK + size]
        place += BLOCK + (size + BLOCK - 1) // BLOCK * BLOCK
        if kind == b'L':
            long_name = body.rstrip(b'\0').decode('utf-8', 'replace')
        elif kind == b'x':
            continue
        else:
            if kind in b'0\0':
                yield long_name or name, body, len(body) == size
            long_name = None


def sound_tar(data):
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            return all(item.offset_data + item.size <= len(data) for item in archive.getmembers()) and not data[-BLOCK:].strip(b'\0')
    except tarfile.TarError:
        return False


def repair_stream(source, kind, stem, target, notes, budget):
    data, state = source[:], WHOLE
    if kind == 'gz':
        found = inflate(source, 0, len(source), GZIP, budget, limits.MAX_UNPACKED)
        data, state = found.data, found.state
    if len(data) > limits.MAX_UNPACKED:
        raise CodedError('err_repair_too_large', 'The file unpacks to too much data')
    is_tar = tar_head(data[:BLOCK]) is not None
    if state == WHOLE and (not is_tar or sound_tar(data)):
        return False
    made = Collected(target)
    if is_tar:
        for name, body, whole in tar_files(data, budget):
            if len(made.names) >= limits.MAX_PARTS:
                raise CodedError('err_repair_too_large', 'The file has too many parts')
            made.add(name, body, whole)
    elif data:
        made.add(stem, data, state == WHOLE)
    made.close(notes, is_tar and (state != WHOLE or data[-BLOCK:].strip(b'\0') != b''))
    return True


