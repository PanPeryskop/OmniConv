import mmap
import os
import re
import shutil

from ...utils.exceptions import CodedError
from . import limits, sniff
from .notes import Notes

OFFICE_FOLDERS = {'docx': 'word/', 'xlsx': 'xl/', 'pptx': 'ppt/'}
ARCHIVES = ('zip', 'tar', 'tgz', 'gz')
REPAIRABLE = ('pdf', 'docx', 'xlsx', 'pptx', 'epub', 'jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'tiff', 'tif', *sniff.TEXTS, *ARCHIVES, 'doc', 'ppt', *sniff.MEDIA)
PICTURES = re.compile(r'(?:word|xl|ppt)/media/[^/]+')


def copy(path, target):
    shutil.copyfile(path, target)


def zip_kind(parts, claimed):
    names = {*parts.parts, *parts.listed}
    counts = {kind: sum(name.lstrip('/').startswith(folder) for name in names) for kind, folder in OFFICE_FOLDERS.items()}
    kind = max(counts, key=counts.get)
    main = {'docx': 'word/document', 'xlsx': 'xl/', 'pptx': 'ppt/'}[kind]
    if counts[kind] and (claimed == kind or '[Content_Types].xml' in names or any(name.startswith(main) for name in names)):
        return kind
    if 'mimetype' in names and 'mimetype' in parts.parts and parts.read('mimetype').strip() == b'application/epub+zip' or 'META-INF/container.xml' in names or claimed == 'epub':
        return 'epub'
    return 'zip'


def opens(kind, path):
    try:
        if kind == 'docx':
            from docx import Document
            Document(path)
        elif kind == 'xlsx':
            from openpyxl import load_workbook
            with open(path, 'rb') as handle:
                load_workbook(handle).close()
        elif kind == 'pptx':
            from pptx import Presentation
            Presentation(path)
        elif kind == 'epub':
            from ..office_text import book_html
            book_html(path, images=False)
        return True
    except Exception:
        return False


def repair_zip(path, source, claimed, stem, target, notes, budget):
    from .archive_file import repair_archive
    from .package import sound
    from .zip_parts import ZipParts
    parts = ZipParts(source, budget)
    if not parts.parts:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    kind = zip_kind(parts, claimed)
    if kind == 'epub':
        from .book_file import LOCKS, repair_book
        if any(name in parts.parts or name in parts.listed for name in LOCKS):
            raise CodedError('err_book_locked', 'The book is locked by its publisher')
    if parts.whole() and (kind == 'zip' or (kind == 'epub' or sound(parts)) and opens(kind, path)):
        return kind, False
    if kind == 'docx':
        from .word_file import repair_word as work
    elif kind == 'xlsx':
        from .sheet_file import repair_sheets as work
    elif kind == 'pptx':
        from .slide_file import repair_slides as work
    if kind == 'epub' and repair_book(parts, target, stem, notes):
        return kind, True
    if kind in OFFICE_FOLDERS:
        for more in ({}, {'bare': True}) if kind == 'xlsx' else ({},):
            found = Notes()
            if work(parts, target, found, **more) and opens(kind, target):
                notes += found
                return kind, True
        pictures = [name for name in parts.parts if PICTURES.fullmatch(name)]
        if not pictures:
            raise CodedError('err_repair_nothing', 'Nothing could be recovered')
        parts.parts = {name: parts.parts[name] for name in pictures}
        parts.missing = []
        notes.add('note_repair_only_pictures')
    repair_archive(parts, target, notes)
    return 'zip', True


def repair_text(source, claimed, target, notes):
    from .text_encoding import decode, unmixed_lines
    if len(source) > limits.MAX_PART:
        raise CodedError('err_repair_too_large', 'The file is too large')
    data = source[:]
    wide = data[:2] in (b'\xff\xfe', b'\xfe\xff')
    guessed = None
    if not wide and b'\0' in data:
        from .text_encoding import looks_wide
        guessed = looks_wide(data)
    holes = 0
    if guessed:
        text, encoding, sure = data.decode(guessed, 'replace'), guessed, True
    else:
        if not wide:
            holes = len(re.findall(rb'\0+', data))
            data = re.sub(rb'\0+', b'', data)
        text, encoding, sure = decode(data)
    text, fixed = unmixed_lines(text)
    if encoding == 'utf-8' and not fixed and not holes:
        return False
    if not sure and not fixed and not holes:
        notes.add('note_repair_letters_unsure')
        return False
    with open(target, 'w', encoding='utf-8', newline='') as handle:
        handle.write(text)
    if encoding != 'utf-8' or fixed:
        notes.add('note_repair_letters')
    if not sure:
        notes.add('note_repair_letters_unsure')
    notes.add('note_repair_holes', holes)
    return True


def repair(path, target, claimed, stem='file', budget=None, samples=(), report=lambda _share: False):
    size = os.path.getsize(path)
    if not size:
        raise CodedError('err_file_empty', 'The file is empty')
    if size > limits.MAX_FILE and claimed not in sniff.MEDIA:
        raise CodedError('err_repair_too_large', 'The file is too large')
    budget, notes = budget or limits.Budget(), Notes()
    with open(path, 'rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as source:
        kind, place = sniff.kind_of(path, source, claimed)
        if kind == 'media':
            from .film import repair_film
            made, changed = repair_film(path, claimed, target, notes, samples, report)
        else:
            made, changed = work_on(path, source, kind, place, claimed, stem, target, notes, budget)
    if not changed:
        copy(path, target)
        if not notes:
            notes.add('note_repair_healthy')
    if not sniff.same_kind(made, claimed):
        notes.insert(0, {'code': 'note_repair_type', 'count': 1, 'format': made.upper()})
    else:
        made = claimed
    return made, notes, changed


def work_on(path, source, kind, place, claimed, stem, target, notes, budget):
    if kind == 'zeros':
        raise CodedError('err_repair_zeros', 'The file has only zeros')
    if kind == 'locked':
        raise CodedError('err_office_password', 'The file is password protected')
    if kind == 'web':
        raise CodedError('err_repair_web', 'The file is a web page')
    if kind == 'pdf':
        from .pdf_file import repair_pdf
        return 'pdf', repair_pdf(path, source, target, notes, budget)
    if kind == 'zip':
        return repair_zip(path, source, claimed, stem, target, notes, budget)
    if kind in ('gz', 'tar'):
        from .archive_file import repair_stream
        changed = repair_stream(source, kind, stem, target, notes, budget)
        return 'zip' if changed else claimed, changed
    if kind in sniff.IMAGES:
        from .picture_file import repair_picture
        made = repair_picture(path, source, kind, place, target, notes, budget)
        return made or kind, made is not None
    if kind == 'text':
        return claimed, repair_text(source, claimed, target, notes)
    if kind in ('doc', 'ppt', 'xls', 'rtf') and not sniff.same_kind(kind, claimed):
        return kind, False
    if kind in ('doc', 'ppt', 'xls', 'ole'):
        raise CodedError('err_repair_old_office', 'Old Office files cannot be repaired')
    raise CodedError('err_repair_nothing', 'Nothing could be recovered')
