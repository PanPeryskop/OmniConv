import json
import os
import shutil
import tempfile
import zipfile

import pymupdf

from ..image import open_picture
from .model import Document
from .store import CONTENT, PICTURES, DocumentStore

VIEW = 'view.jpg'
PLACE = 'place.json'
FACTS = 'facts.json'


def is_pdf(path):
    return path.lower().endswith('.pdf')


def pack(folder, target):
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as package:
        for root, _folders, names in os.walk(folder):
            for name in names:
                path = os.path.join(root, name)
                package.write(path, os.path.relpath(path, folder).replace(os.sep, '/'))


def save_page(store, page, frame, source):
    turned = page.to_source and (abs(page.to_source[1]) > 1e-4 or abs(page.to_source[3]) > 1e-4 or page.to_source[0] < 0)
    if not is_pdf(source) or turned:
        size, box = frame.sheet()
        with open_picture(frame.path) as picture:
            os.makedirs(store.folder, exist_ok=True)
            picture.convert('RGB').save(os.path.join(store.folder, VIEW), quality=90)
        with open(os.path.join(store.folder, PLACE), 'w', encoding='utf-8') as handle:
            json.dump({'size': size, 'box': box}, handle)
    store.save(Document([page]))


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
