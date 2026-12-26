import html
import os
import re
from dataclasses import dataclass, field

import pymupdf

from ...utils.exceptions import CodedError
from ..formats import INPUTS
from ..translation import word_changes
from ..translation.package import Package
from ..translation.word_parts import q

TEXTS, SITES = ('txt',), ('html', 'htm')
COMPARABLE = tuple(name for group in ('pdf', 'word', 'text', 'markdown', 'page', 'image', 'slides', 'ebook', 'sheet', 'open', 'notebook', 'drawing') for name in INPUTS[group] if name != 'ico')
WORD_TEXTS = ('document.main+xml', 'document.macroEnabled.main+xml', 'template.main+xml', '.header+xml', '.footer+xml', '.footnotes+xml', '.endnotes+xml')
COMMENTS = ('commentRangeStart', 'commentRangeEnd', 'commentReference')
VERSION = 1
PICTURE = 0.1
DRAWN = 50


@dataclass
class Side:
    view: str
    read: dict = field(default_factory=dict)
    changes: int = 0
    empty: int = 0


def settled_copy(path, target):
    count = 0
    with Package(path) as package:
        for name in package.parts(*WORD_TEXTS):
            root = package.root(name)
            changes, notes = word_changes.settle(root), [node for tag in COMMENTS for node in root.iter(q(tag))]
            for node in notes:
                node.getparent().remove(node)
            if changes or notes:
                package.change(name, root)
            count += changes
        package.drop_signature()
        package.write(target)
    return count


def tracked(path):
    with Package(path) as package:
        return sum(1 for name in package.parts(*WORD_TEXTS) for _node in package.root(name).iter(*(q(mark) for mark in word_changes.MARKS)))


def decoded(path):
    from ..repair.text_encoding import decode
    with open(path, 'rb') as handle:
        return decode(handle.read())[0]


def text_body(text):
    return ''.join(f'<p>{html.escape(line)}</p>' for line in re.split(r'\r\n|\r|\n|\f', text) if line.strip()) or '<p></p>'


def site_body(text):
    from bs4 import BeautifulSoup

    from ..markdown_doc import render
    from ..office_text import as_markdown
    page = BeautifulSoup(text, 'html.parser')
    for node in page(['script', 'style', 'head', 'template', 'noscript']):
        node.decompose()
    return render(as_markdown(str(page)))


def as_pdf(item, target, context):
    from ..steps.documents import convert_with, finished
    from ..story_pdf import write_pdf
    if item.extension in (*TEXTS, *SITES):
        body = (text_body if item.extension in TEXTS else site_body)(decoded(item.path))
        finished(write_pdf(body, target, context.stopped))
        return
    from ..steps.core import Item
    same_name = Item(item.path, f'table.{item.extension}') if item.extension in INPUTS['sheet'] else item
    os.replace(convert_with(same_name, 'pdf', {}, context)[0].path, target)


def word_as_pdf(path, item, target, context):
    from ..steps.core import Item
    clean = context.target('settled.docx')
    settled_copy(path, clean)
    as_pdf(Item(clean, f'{item.stem}.docx'), target, context)


def modern(item, target, context):
    from ..office import modern_copy
    from ..steps.documents import finished
    os.replace(finished(modern_copy(item.path, os.path.dirname(target), context.stopped)), target)


def unread_pages(path):
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise CodedError('err_pdf_password', 'The PDF is protected with a password')
        return [page.number for page in document if not page.get_text().strip() and drawn(page)]


def drawn(page):
    area = abs(page.rect.width * page.rect.height) or 1
    pictures = sum(abs(pymupdf.Rect(info['bbox']).get_area()) for info in page.get_image_info())
    return pictures / area > PICTURE or len(page.get_cdrawings()) > DRAWN


def prepare(item, side, context):
    before, context.scope = context.scope, f'{context.scope}/{side}'
    try:
        return prepared(item, context)
    finally:
        context.scope = before


def prepared(item, context):
    from ..ocr import OCRService
    from ..ocr.run import read_pages
    from ..pages.scans import gather
    made, extension = Side(item.path), item.extension
    picture = extension in INPUTS['image']
    with context.part(0, 0.3):
        if extension in INPUTS['word']:
            path = item.path if extension == 'docx' else context.unit(['modern', VERSION], lambda target: modern(item, target, context), file='modern.docx')
            made.changes = tracked(path)
            made.view = context.unit(['view', VERSION], lambda target: word_as_pdf(path, item, target, context), file='view.pdf')
        elif not picture and extension != 'pdf':
            made.view = context.unit(['view', VERSION], lambda target: as_pdf(item, target, context), file='view.pdf')
    numbers = None if picture else unread_pages(made.view)
    if numbers != []:
        service = context.hold(OCRService())
        with context.part(0.3, 0.7), service._readable_input(made.view) as source:
            found, _store, made.view, _turned = gather(source, read_pages(source, context, service, numbers), os.path.dirname(context.target('read')))
        made.read = {page.number - 1: page for page in found.pages}
        made.empty = sum(not any(block.text.strip() for block in page.blocks) for page in found.pages)
    context.report(1)
    return made
