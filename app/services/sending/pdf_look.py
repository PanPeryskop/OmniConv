import os
import re

import pymupdf

from ...utils.exceptions import CodedError
from ..pdf_compare import share
from ..pdf_extras import embedded_files, shown_name
from ..pdf_health import lost_pages
from ..pdf_tools import PdfToolError, PdfTools
from . import pictures
from .core import Clock, Found, short
from .pdf_streams import clear_layers, off_layers
from .pdf_traces import OPENING_RE, TAG_RE, look_paths
from .pdf_words import PageSecrets

SKIPPED_ANNOTS = ('Link', 'Widget', 'Popup', 'FileAttachment', 'Watermark', 'PrinterMark', 'TrapNet')
DANGER = ('JavaScript', 'Launch', 'SubmitForm', 'ImportData', 'GoToE')
DANGER_RE = re.compile(rf'/S\s*/({"|".join(DANGER)})\b')
OUTSIDE_RE = re.compile(r'/S\s*/(?:URI|GoToR)\b')
INFO = {
    'Author': 'author', 'Title': 'title', 'Subject': 'subject', 'Keywords': 'keywords', 'Creator': 'program', 'Producer': 'program', 'CreationDate': 'created', 'ModDate': 'modified',
    'Company': 'company', 'Manager': 'manager', 'SourceModified': 'modified',
}
XMP = (('author', 'dc:creator'), ('title', 'dc:title'), ('description', 'dc:description'), ('program', 'xmp:CreatorTool'), ('program', 'pdf:Producer'), ('created', 'xmp:CreateDate'), ('modified', 'xmp:ModifyDate'))
QUIET = ('program', 'created', 'modified')
DATE_RE = re.compile(r'D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?')
MAX_VERSIONS = 5
MAX_VERSION_FILE = 60 * 1024 * 1024
MAX_VERSION_PAGES = 300
HIDDEN_WIDGET = 2 | 32
EMPTY_CHOICES = ('', 'Off', None)


def open_pdf(path, password=None):
    try:
        return PdfTools.open(path, password)
    except PdfToolError as error:
        raise CodedError(error.code, str(error)) from error


def plain_date(value):
    found = DATE_RE.match(value or '')
    if not found:
        return short(value)
    day = '-'.join(part for part in found.groups()[:3] if part)
    return f'{day} {found[4]}:{found[5]}' if found[5] else day


def info_items(doc):
    kind, value = doc.xref_get_key(-1, 'Info')
    if kind != 'xref':
        return []
    xref, found = int(value.split()[0]), []
    for key in doc.xref_get_keys(xref):
        kind, text = doc.xref_get_key(xref, key)
        if kind == 'string' and text.strip():
            label = INFO.get(key, 'other')
            found.append((label, plain_date(text) if text.startswith('D:') else text if label != 'other' else f'{key}: {text}'))
    return found


def look_metadata(doc, found):
    known = set()
    for label, text in info_items(doc):
        if (label, text) not in known:
            known.add((label, text))
            found.add('metadata', text, label=label, secret=label not in QUIET)
    xmp = doc.get_xml_metadata() or ''
    texts = {text for _label, text in known}
    for label, name in XMP:
        match = re.search(rf'<{name}[^>]*>(.*?)</{name}>', xmp, re.S) or re.search(rf'{name}\s*=\s*"([^"]+)"', xmp)
        value = ' '.join(re.sub(r'<[^>]+>', ' ', match[1]).split()) if match else ''
        if value and value not in texts and not (label in ('created', 'modified') and any(other == label for other, _text in known)):
            found.add('metadata', value, label=label, secret=label not in QUIET)
            known.add((label, value))
    if xmp.strip() and not known:
        found.add('metadata', label='xmp')


def look_objects(doc, found, clock):
    acting, private, images, tracing = [], 0, [], []
    root = doc.pdf_catalog()
    for xref in range(1, doc.xref_length()):
        if not xref % 2000:
            clock.check()
        body = doc.xref_object(xref, compressed=True)
        match = DANGER_RE.search(body)
        opened = OUTSIDE_RE.search(body) if xref == root or '/AA' in body else None
        if match and not (match[1] == 'JavaScript' and re.search(r'/JS\s*\(\s*\)', body)):
            acting.append((xref, match[1]))
        elif opened and ('/OpenAction' in body or '/AA' in body):
            acting.append((xref, 'URI'))
        private += '/PieceInfo' in body and doc.xref_get_key(xref, 'PieceInfo')[0] != 'null' or '/Thumb ' in body and '/Type/Page' in body
        if OPENING_RE.search(body) or TAG_RE.search(body):
            tracing.append((xref, body))
        if '/DCTDecode' in body and '/Image' in body:
            images.append(xref)
    for xref, name in acting:
        script = doc.xref_get_key(xref, 'JS') if name == 'JavaScript' else ('null', '')
        text = script[1] if script[0] == 'string' else (doc.xref_stream(int(script[1].split()[0])) or b'').decode('latin-1') if script[0] == 'xref' else ''
        found.add('actions', text, label=name.lower(), secret=False)
    if private:
        found.add('metadata', label='private', count=private)
    look_paths(doc, found, tracing)
    return images


def look_images(doc, found, images):
    pages, details = None, []
    for xref in images:
        data = doc.xref_stream_raw(xref) or b''
        if b'Exif' not in data[:65536] and b'GPS' not in data[:65536]:
            continue
        inner = Found()
        try:
            pictures.look(data, inner)
        except CodedError:
            continue
        details += [item['quote'] for kind in ('metadata', 'camera') for item in inner.kinds.get(kind, {'items': ()})['items'] if item['label'] in ('author', 'description', 'camera', 'serial')]
        if 'gps' not in inner.kinds:
            continue
        if pages is None:
            pages = {image[0]: number for number in reversed(range(doc.page_count)) for image in doc.get_page_images(number, full=True)}
        found.add('gps', inner.kinds['gps']['items'][0]['quote'], label='position', page=pages.get(xref), secret=False)
    if details:
        found.add('metadata', ', '.join(dict.fromkeys(details)), label='in_picture', secret=False)


def annot_text(page, annot):
    text = (annot.info.get('content') or '').strip()
    if not text and annot.type[1] in ('Highlight', 'Underline', 'StrikeOut', 'Squiggly'):
        text = page.get_textbox(annot.rect).strip()
    return text


def comments_of(page, covers):
    for annot in page.annots():
        if annot.type[1] in SKIPPED_ANNOTS:
            continue
        if any((pymupdf.Rect(box) & annot.rect).get_area() > 0.5 * pymupdf.Rect(box).get_area() for box in covers):
            continue
        yield annot


def look_page(page, found, turn, covers=()):
    secrets = PageSecrets(page)

    def place(rect):
        return {'page': page.number, 'box': turn(rect)}

    for phrase in secrets.phrases():
        found.add(phrase.kind, phrase.text, label=phrase.under and f'under_{phrase.under}', **place(phrase.rect))
    for box in secrets.boxes:
        if not any(word.kind == 'covered' and word.rect.intersects(box) for word in secrets.words):
            found.add('covered', label='under_image', **place(box))
    for annot in comments_of(page, [*secrets.covers, *covers]):
        found.add('comments', annot_text(page, annot), author=short(annot.info.get('title'), 80), secret=bool(annot.info.get('content')), **place(annot.rect))
        found.remember('comments', annot.info.get('title') or '')
    for annot in page.annots():
        if annot.type[1] == 'FileAttachment':
            found.add('attachments', annot.file_info.get('filename') or annot.file_info.get('ufilename') or '', **place(annot.rect))
    for widget in page.widgets():
        if widget.field_type in (pymupdf.PDF_WIDGET_TYPE_BUTTON, pymupdf.PDF_WIDGET_TYPE_SIGNATURE) or widget.field_value in EMPTY_CHOICES or widget.field_value is False:
            continue
        flags = page.parent.xref_get_key(widget.xref, 'F')[1]
        unseen = flags.isdigit() and int(flags) & HIDDEN_WIDGET
        value = widget.field_value if isinstance(widget.field_value, str) else ', '.join(map(str, widget.field_value)) if isinstance(widget.field_value, (list, tuple)) else ''
        found.add('fields', value, label='unseen_field' if unseen else None, name=short(widget.field_label or widget.field_name, 80), secret=False, **place(widget.rect))
    if secrets.scanned:
        found.skip('unseen_scan')
    return secrets


class Upright:
    def __init__(self, page):
        self.page, self.rotation, self.matrix, self.size = page, page.rotation, page.rotation_matrix, page.rect

    def __enter__(self):
        if self.rotation:
            self.page.set_rotation(0)
        return self

    def __exit__(self, *_):
        if self.rotation:
            self.page.set_rotation(self.rotation)

    def share(self, rect):
        shown = pymupdf.Rect(rect) * self.matrix
        shown.normalize()
        width, height = self.size.width or 1, self.size.height or 1
        return [round(value, 4) for value in (shown.x0 / width, shown.y0 / height, shown.x1 / width, shown.y1 / height)]


def look_pages(doc, found, clock, report, covers):
    for page in doc:
        clock.check()
        with Upright(page) as upright:
            look_page(page, found, upright.share, covers.get(page.number, ()))
        report((page.number + 1) / doc.page_count)


def look_layers(doc, path, password, found):
    off = off_layers(doc)
    total = clear_layers(doc, off, dry=True) if off else 0
    if not total:
        return
    with open_pdf(path, password) as other:
        properties = other.xref_get_key(other.pdf_catalog(), 'OCProperties')
        holder, prefix = (int(properties[1].split()[0]), '') if properties[0] == 'xref' else (other.pdf_catalog(), 'OCProperties/')
        other.xref_set_key(holder, f'{prefix}D/OFF', '[]')
        other.xref_set_key(holder, f'{prefix}D/BaseState', '/ON')
        with pymupdf.open(stream=other.tobytes()) as shown:
            before = len(found.kinds.get('layers', {'items': ()})['items'])
            for page in shown:
                plain = {(round(word[0]), round(word[1]), word[4]) for word in doc[page.number].get_text('words')}
                words = [word for word in page.get_text('words') if (round(word[0]), round(word[1]), word[4]) not in plain]
                if words:
                    box = pymupdf.Rect(words[0][:4])
                    for word in words:
                        box |= pymupdf.Rect(word[:4])
                    found.add('layers', ' '.join(word[4] for word in words), page=page.number, box=share(box, page))
            if len(found.kinds.get('layers', {'items': ()})['items']) == before:
                found.add('layers', ', '.join(name for name in off.values() if name), secret=False)


def look_versions(doc, path, found):
    try:
        count = doc.version_count
    except (RuntimeError, ValueError):
        return
    if count < 2:
        return
    found.add('versions', count=count - 1, secret=False, label='version')
    if os.path.getsize(path) > MAX_VERSION_FILE or doc.page_count > MAX_VERSION_PAGES or doc.needs_pass:
        return
    with open(path, 'rb') as handle:
        data = handle.read()
    now = {' '.join(line.split()) for page in doc for line in page.get_text().splitlines()}
    ends = [match.end() for match in re.finditer(rb'%%EOF\s*', data)][:-1]
    lines = []
    for end in ends[-MAX_VERSIONS:]:
        try:
            with pymupdf.open(stream=data[:end], filetype='pdf') as old:
                for page in old:
                    for line in page.get_text().splitlines():
                        line = ' '.join(line.split())
                        if line and line not in now and line not in lines:
                            lines.append(line)
        except Exception:
            continue
    if lines:
        found.kinds['versions']['items'] = []
        for line in lines:
            found.add('versions', line, count=0, label='old_text')


def look_pdf(path, password=None, clock=None, report=lambda share: None, covers=None):
    clock, found = clock or Clock(), Found()
    with open_pdf(path, password) as doc:
        if lost_pages(doc):
            found.warn('warn_damaged')
        if doc.get_sigflags() > 0:
            found.warn('warn_signed')
        look_metadata(doc, found)
        for key, file in embedded_files(doc):
            found.add('attachments', shown_name(file, key))
        look_versions(doc, path, found)
        images = look_objects(doc, found, clock)
        look_images(doc, found, images)
        look_layers(doc, path, password, found)
        look_pages(doc, found, clock, report, covers or {})
        if doc.xref_get_key(doc.pdf_catalog(), 'AcroForm/XFA')[0] != 'null' and 'fields' in found.kinds:
            found.tell('fields', xfa=True)
        texts = [page.get_text() for page in doc]
        details = {'pages': doc.page_count}
    return found, texts, details
