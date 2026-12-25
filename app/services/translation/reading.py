import json
import os
import re
import shutil
import tempfile
import zipfile
from contextlib import contextmanager
from statistics import median

import pymupdf

from ...utils.exceptions import CodedError, PasswordRequiredError
from ..image import ImageConverter, open_picture
from ..ocr import OCRService
from ..ocr.build import TEXT_SIZE, UNREAD
from ..ocr.models import page_models
from ..pages import EDGE_KINDS, Document, DocumentStore
from ..pages.store import CONTENT, PICTURES
from .paragraphs import LINES
from .text_pages import FACTS, read_text_page

VERSION = 1
VIEW = 'view.jpg'
PLACE = 'place.json'
SURE, SURE_DIGITS = 0.9, 0.95
SAME_SIZE = 1.1
FULL_PAGE = 0.8
RISE = 0.22
FAR = 1.5
OTHER_SIZE = 1.3
CLOSED = re.compile(r'[.!?:;…]["”»)\]]*$')
HYPHENATED = re.compile(r'\w{2}[-‐\u00ad]$')


def body(page):
    return [block for block in page.blocks if block.kind not in EDGE_KINDS]


def fullness(page):
    blocks = [block.box[3] for block in body(page) if block.box]
    return max(blocks, default=0) / page.height


def flowing(document):
    return {after.number for before, after in zip(document.pages, document.pages[1:]) if fullness(before) >= FULL_PAGE and not starts_part(after)}


def starts_part(page):
    first = next(iter(body(page)), None)
    return first is None or first.kind == 'title' or first.kind == 'heading' and first.level == 1


@contextmanager
def readable(path):
    with tempfile.TemporaryDirectory(prefix='translate_', ignore_cleanup_errors=True) as folder:
        if not path.lower().endswith('.pdf'):
            with open_picture(path) as picture:
                frames = getattr(picture, 'n_frames', 1)
            if frames > 1 and path.lower().endswith(('.tif', '.tiff')):
                yield ImageConverter().convert(path, os.path.join(folder, 'frames.pdf'), 'pdf')
                return
        with OCRService()._readable_input(path) as ready:
            yield ready


def is_pdf(path):
    return path.lower().endswith('.pdf')


def opened(path):
    document = pymupdf.open(path)
    if document.needs_pass:
        document.close()
        raise PasswordRequiredError()
    return document


def page_count(path):
    if not is_pdf(path):
        return 1
    with opened(path) as document:
        return document.page_count


def without_text(path):
    if not is_pdf(path):
        return {0}
    with opened(path) as document:
        return {page.number for page in document if not page.get_text().strip() and (page.get_images() or page.get_cdrawings())}


def covers(inner, outer):
    across, down = min(inner[2], outer[2]) - max(inner[0], outer[0]), min(inner[3], outer[3]) - max(inner[1], outer[1])
    return max(0, across) * max(0, down) >= max(1, (inner[2] - inner[0]) * (inner[3] - inner[1])) * 0.5


def without_drawn_text(page):
    pictures = [block for block in page.blocks if block.picture]
    page.blocks = [
        block for block in page.blocks if block.picture or not block.box or not any(
            covers(block.box, picture.box) and (picture.kind == 'stamp' or min((span.score or 0 for span in block.spans), default=1) < SURE) for picture in pictures)
    ]


def reasons_of(block):
    found = []
    for span in block.spans:
        if UNREAD in span.text:
            found.append('unreadable')
        elif block.origin == 'ocr' and span.score is not None:
            if any(letter.isdigit() for letter in span.text) and span.score < SURE_DIGITS:
                found.append('digits')
            elif span.score < SURE:
                found.append('low_score')
    return list(dict.fromkeys(found))


def pack(folder, target):
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as package:
        for root, _folders, names in os.walk(folder):
            for name in names:
                path = os.path.join(root, name)
                package.write(path, os.path.relpath(path, folder).replace(os.sep, '/'))


def scanned_page(service, source, index, folder, language):
    with tempfile.TemporaryDirectory(prefix='translate_page_', ignore_cleanup_errors=True) as temporary:
        store = DocumentStore(folder)
        found = service.read_page(source, index, temporary, store, language)
        if found is None:
            raise CodedError('err_cancelled', 'Cancelled')
        page, frame = found
        without_drawn_text(page)
        turned = page.to_source and (abs(page.to_source[1]) > 1e-4 or abs(page.to_source[3]) > 1e-4 or page.to_source[0] < 0)
        if not is_pdf(source) or turned:
            size, box = frame.sheet()
            with open_picture(frame.path) as picture:
                picture.convert('RGB').save(os.path.join(folder, VIEW), quality=90)
            with open(os.path.join(folder, PLACE), 'w', encoding='utf-8') as handle:
                json.dump({'size': size, 'box': box}, handle)
        store.save(Document([page]))


def read_pages(source, numbers, context, language=''):
    service, made = context.hold(OCRService()), []
    before, context.scope = context.scope, f'{context.scope}/pages'
    try:
        for done, (index, scanned) in enumerate(numbers, 1):
            def work(target, index=index, scanned=scanned):
                with tempfile.TemporaryDirectory(prefix='translate_read_', ignore_cleanup_errors=True) as folder:
                    if scanned:
                        scanned_page(service, source, index, folder, language)
                    else:
                        read_text_page(source, index, folder)
                    pack(folder, target)
            made.append((index, context.unit(['page', VERSION, index, scanned, page_models.ready(), language], work, of=len(numbers), file='page.zip')))
            context.report(done / len(numbers))
    except CodedError as error:
        if error.code == 'err_cancelled':
            context.check()
        raise
    finally:
        context.scope = before
        page_models.release()
    return made


def replace_page(document, index, size, box, picture):
    page = document[index]
    if page.rotation:
        page.set_rotation(0)
    for name in ('CropBox', 'TrimBox', 'BleedBox', 'ArtBox', 'Annots'):
        document.xref_set_key(page.xref, name, 'null')
    page.set_mediabox(pymupdf.Rect(0, 0, *size))
    page = document.reload_page(page)
    for xref in page.get_contents():
        document.update_stream(xref, b' ')
    page = document.reload_page(page)
    page.insert_image(pymupdf.Rect(box), stream=picture)


def upright(document):
    for page in document:
        if page.rotation:
            page.remove_rotation()


def gather(source, made, folder):
    document, store, turned = Document(source_name=os.path.basename(source)), DocumentStore(folder), 0
    view = os.path.join(folder, 'view.pdf')
    os.makedirs(os.path.join(folder, PICTURES), exist_ok=True)
    with (pymupdf.open(source) if is_pdf(source) else pymupdf.open()) as pages:
        if not is_pdf(source):
            pages.new_page()
        upright(pages)
        for index, path in made:
            with zipfile.ZipFile(path) as package:
                names = package.namelist()
                for name in names:
                    if name.startswith(f'{PICTURES}/'):
                        with package.open(name) as inside, open(store.picture_path(os.path.basename(name)), 'wb') as target:
                            shutil.copyfileobj(inside, target)
                with tempfile.TemporaryDirectory(prefix='translate_one_') as spare:
                    package.extract(CONTENT, spare)
                    document.pages += DocumentStore(spare).load().pages
                if FACTS in names:
                    turned += json.loads(package.read(FACTS))['turned']
                if VIEW in names:
                    place = json.loads(package.read(PLACE))
                    replace_page(pages, index, place['size'], place['box'], package.read(VIEW))
        pages.save(view, garbage=3, deflate=True)
    return document, store, view, turned


def goes_on(block, following):
    if block.kind not in ('paragraph', 'list_item') or following.kind != 'paragraph' or following.marker or not block.spans or not following.spans:
        return False
    before, after = block.text.rstrip(), following.text.lstrip()
    if not before or not after or CLOSED.search(before) or max(block.size or 1, following.size or 1) > min(block.size or 1, following.size or 1) * SAME_SIZE:
        return False
    return after[0].islower() or before.endswith(',')


def join_pages(document):
    for page, following in zip(document.pages, document.pages[1:]):
        last, first = next(iter(reversed(body(page))), None), next(iter(body(following)), None)
        if last is None or first is None or not goes_on(last, first):
            continue
        end = last.spans[-1]
        if HYPHENATED.search(end.text.rstrip()):
            end.text = end.text.rstrip()[:-1]
        elif not end.text.endswith((' ', '\n')):
            end.text += ' '
        last.spans += first.spans
        following.blocks.remove(first)


def as_printed(block, number):
    span = block.spans[number]
    text = (span.readings[0].text if span.readings else span.text).strip()
    return f'{block.marker} {text}' if not number and block.kind == 'list_item' and block.marker else text


def parted(before, box):
    height, last = box[3] - box[1], before[3] - before[1]
    beside = min(before[3], box[3]) - max(before[1], box[1]) > min(height, last) * 0.5
    return beside and box[0] - before[2] > max(height, last) * FAR or not beside and max(height, last) > min(height, last) * OTHER_SIZE


def hidden_groups(page):
    for _page, block in Document([page]).blocks(nested=True):
        if block.cells or block.origin != 'ocr':
            continue
        groups, open_group = [], False
        for number, span in enumerate(block.spans):
            text = as_printed(block, number)
            if text and span.box and UNREAD not in text:
                if not open_group or parted(groups[-1][-1][1], span.box):
                    groups.append([])
                groups[-1].append((text, span.box, span.bold))
                open_group = True
            if span.text.endswith('\n'):
                open_group = False
        for lines in groups:
            size = block.size if len(groups) == 1 else round(median(box[3] - box[1] for _text, box, _bold in lines) * TEXT_SIZE, 1)
            yield {'size': size, 'boxes': [[round(value, 2) for value in box] for _text, box, _bold in lines], 'bold': all(bold for _text, _box, bold in lines)}, [(text, box) for text, box, _bold in lines]


def searchable(document, view, target):
    font, groups = pymupdf.Font('helv'), {}
    with pymupdf.open(view) as pages:
        for page in document.pages:
            found = list(hidden_groups(page))
            placed = [(text, pymupdf.Point(x0, y1 - (y1 - y0) * RISE), pymupdf.Point(x1, y1 - (y1 - y0) * RISE), y1 - y0) for _about, lines in found for text, (x0, y0, x1, y1) in lines]
            OCRService._place_lines(pages[page.number - 1], placed, font)
            if found:
                groups[page.number - 1] = [about for about, _lines in found]
        pages.embfile_add(LINES, json.dumps(groups).encode())
        pages.save(target, garbage=3, deflate=True)
