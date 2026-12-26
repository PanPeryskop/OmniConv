import re

import numpy
import pymupdf

from ...utils.exceptions import CodedError
from ..pdf_extras import forget_files
from ..pdf_privacy import clear_metadata
from . import pictures, proof
from .core import Clock
from .pdf_look import DANGER_RE, OUTSIDE_RE, Upright, comments_of, look_pdf, open_pdf
from .pdf_streams import clear_layers, off_layers, spread_letters
from .pdf_traces import Traces, bare, clear_paths, clear_traces, told_elsewhere
from .pdf_words import PageSecrets, touches

TEXT_KINDS = ('covered', 'behind_picture', 'invisible', 'off_page')
UNDER = ('covered', 'behind_picture')
DIFFERENT = 25
BLOCK = 3
EDGE = 1
ACTION_KEYS = ('OpenAction', 'AA', 'A', 'Next')


def redaction(box):
    x0, y0, x1, y1 = box
    side, level = min(0.6, (x1 - x0) * 0.2), (y1 - y0) * 0.35
    return pymupdf.Rect(x0 + side, y0 + level, x1 - side, y1 - level)


def apart(rect, letters):
    return not any(touches(tuple(rect), box) for box in letters)


def clear_text(page, kinds, done):
    secrets = PageSecrets(page)
    words = [word for word in secrets.words if word.kind in kinds]
    letters, spots = secrets.visible_letters(), []
    for word in words:
        areas = [redaction(box) for box in word.boxes]
        if all(apart(area, letters) for area in areas):
            spots += areas
    boxes = secrets.boxes if 'covered' in kinds else []
    if words and spots:
        old = {annot.xref for annot in page.annots(types=[pymupdf.PDF_ANNOT_REDACT])}
        for xref in old:
            keep_as_box(page, xref)
        spread_letters(page, done)
        for spot in spots:
            page.add_redact_annot(spot, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if boxes:
        for box in boxes:
            page.add_redact_annot(pymupdf.Rect(box.x0 + 0.5, box.y0 + 0.5, box.x1 - 0.5, box.y1 - 0.5), cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_NONE)
    if 'covered' in kinds and secrets.covers:
        for annot in page.annots():
            if any(pymupdf.Rect(box).intersects(annot.rect) for box in secrets.covers) and annot.type[1] not in ('Link', 'Widget', 'Popup'):
                forget_words(page.parent, annot.xref)


def keep_as_box(page, xref):
    annot = page.load_annot(xref)
    rect, fill = annot.rect, annot.colors.get('fill') or (0, 0, 0)
    page.delete_annot(annot)
    page.draw_rect(rect, color=None, fill=fill)


def forget_words(doc, xref):
    for key in ('T', 'Contents', 'RC', 'Subj', 'NM'):
        if doc.xref_get_key(xref, key)[0] != 'null':
            doc.xref_set_key(xref, key, 'null')


def clear_comments(page, covers):
    boxes = []
    for xref in [annot.xref for annot in comments_of(page, covers)]:
        annot = page.load_annot(xref)
        boxes.append(annot.rect)
        page.delete_annot(annot)
    return boxes


def clear_attachments(doc):
    forget_files(doc)
    for page in doc:
        for xref in [annot.xref for annot in page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT])]:
            page.delete_annot(page.load_annot(xref))


def clear_actions(doc):
    acting = set()
    for xref in range(1, doc.xref_length()):
        if DANGER_RE.search(doc.xref_object(xref, compressed=True)):
            acting.add(xref)
    root = doc.pdf_catalog()
    if doc.xref_get_key(root, 'Names/JavaScript')[0] != 'null':
        doc.xref_set_key(root, 'Names/JavaScript', 'null')
    for xref in range(1, doc.xref_length()):
        for key in ACTION_KEYS:
            kind, value = doc.xref_get_key(xref, key)
            if kind not in ('dict', 'xref', 'array'):
                continue
            body = value if kind != 'xref' else doc.xref_object(int(value.split()[0]), compressed=True)
            leads = any(int(number) in acting for number in re.findall(r'(\d+) 0 R', value if kind == 'xref' else body)) and key != 'OpenAction' or kind == 'xref' and int(value.split()[0]) in acting
            if DANGER_RE.search(body) or leads or key in ('OpenAction', 'AA') and OUTSIDE_RE.search(body):
                doc.xref_set_key(xref, key, 'null')
    for xref in acting:
        if doc.xref_get_key(xref, 'JS')[0] != 'null' and doc.xref_get_key(xref, 'S')[1] == '/JavaScript':
            doc.update_object(xref, '<</S/JavaScript/JS()>>')


def clear_fields(doc, way):
    boxes = {page.number: [widget.rect for widget in page.widgets()] for page in doc}
    root = doc.pdf_catalog()
    if doc.xref_get_key(root, 'AcroForm/XFA')[0] != 'null':
        kind, value = doc.xref_get_key(root, 'AcroForm')
        doc.xref_set_key(int(value.split()[0]) if kind == 'xref' else root, 'XFA' if kind == 'xref' else 'AcroForm/XFA', 'null')
    if way == 'flat':
        doc.bake(annots=False, widgets=True)
        return {}
    for page in doc:
        for widget in page.widgets():
            if widget.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
                continue
            for key in ('DV', 'V'):
                doc.xref_set_key(widget.xref, key, 'null')
            parent = doc.xref_get_key(widget.xref, 'Parent')
            if parent[0] == 'xref' and doc.xref_get_key(int(parent[1].split()[0]), 'V')[0] != 'null':
                doc.xref_set_key(int(parent[1].split()[0]), 'V', 'null')
            if widget.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
                doc.xref_set_key(widget.xref, 'AS', '/Off')
            else:
                widget.field_value = ''
                widget.update()
    return boxes


def clear_images(doc, kinds):
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'Subtype')[1] != '/Image' or doc.xref_get_key(xref, 'Filter')[1].strip('[] ') != '/DCTDecode':
            continue
        data = doc.xref_stream_raw(xref) or b''
        if b'Exif' not in data[:65536] and b'GPS' not in data[:65536]:
            continue
        try:
            cleaned = pictures.strip(data, kinds)
        except CodedError:
            continue
        doc.update_stream(xref, cleaned, compress=False)
        doc.xref_set_key(xref, 'Filter', '/DCTDecode')


def clear_details(doc):
    clear_metadata(doc)
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'Type')[1] == '/Metadata':
            continue
        for key in ('PieceInfo', 'Thumb', 'Metadata'):
            if doc.xref_get_key(xref, key)[0] != 'null':
                doc.xref_set_key(xref, key, 'null')


def gray(page):
    shot = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
    height, width = max(1, shot.height // BLOCK), max(1, shot.width // BLOCK)
    pixels = numpy.frombuffer(shot.samples, numpy.uint8).reshape(shot.height, shot.stride)[:height * BLOCK, :width * BLOCK]
    return pixels.reshape(height, -1, width, min(BLOCK, shot.width)).mean(axis=(1, 3)) if pixels.size else numpy.zeros((1, 1))


def changed_pages(before, after, allowed, clock, report):
    changed = []
    for page in before:
        clock.check()
        one, two = gray(page), gray(after[page.number])
        if one.shape != two.shape:
            changed.append(page.number + 1)
            continue
        other = numpy.abs(one - two) > DIFFERENT
        for x0, y0, x1, y1 in allowed.get(page.number, ()):
            height, width = other.shape
            other[max(0, int(y0 * height) - EDGE):int(y1 * height) + EDGE + 1, max(0, int(x0 * width) - EDGE):int(x1 * width) + EDGE + 1] = False
        if other.any():
            changed.append(page.number + 1)
        report((page.number + 1) / before.page_count)
    return changed


def clean_pdf(path, target, chosen, password=None, clock=None, report=lambda share: None):
    clock = clock or Clock()
    before, _texts, _details = look_pdf(path, password, clock, lambda share: report(share * 0.3))
    chosen = {kind: way for kind, way in chosen.items() if kind in before.kinds}
    allowed, known_covers, done = {}, {}, set()
    with open_pdf(path, password) as doc:
        locked = bool((doc.metadata or {}).get('encryption'))
        text_kinds = [kind for kind in TEXT_KINDS if kind in chosen]
        if 'layers' in chosen:
            clear_layers(doc, off_layers(doc))
        for page in doc if text_kinds or 'comments' in chosen else ():
            clock.check()
            with Upright(page) as upright:
                covers = PageSecrets(page).covers if 'comments' in chosen and page.first_annot else []
                known_covers[page.number] = [tuple(box) for box in covers]
                if text_kinds:
                    clear_text(page, text_kinds, done)
                if 'comments' in chosen:
                    allowed.setdefault(page.number, []).extend(upright.share(rect) for rect in clear_comments(page, covers))
            report(0.3 + 0.2 * (page.number + 1) / doc.page_count)
        if 'attachments' in chosen:
            for page in doc:
                with Upright(page) as upright:
                    allowed.setdefault(page.number, []).extend(upright.share(annot.rect) for annot in page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT]))
            clear_attachments(doc)
        if 'fields' in chosen:
            for number, boxes in clear_fields(doc, chosen['fields']).items():
                page = doc[number]
                with Upright(page) as upright:
                    allowed.setdefault(number, []).extend(upright.share(rect) for rect in boxes)
        inside = [*(['gps'] if 'gps' in chosen else []), *(['metadata', 'camera', 'thumbnail'] if 'metadata' in chosen else [])]
        if inside:
            clear_images(doc, inside)
        if 'actions' in chosen:
            clear_actions(doc)
        if 'paths' in chosen:
            clear_paths(doc)
        gone = [(kind, phrase) for kind in (*TEXT_KINDS, 'layers') if kind in chosen for phrase in before.phrases.get(kind, ())]
        if gone:
            shown = proof.flat(' '.join(page.get_text() for page in doc))
            clear_traces(doc, Traces([phrase for kind, phrase in gone if kind in UNDER or bare(phrase) not in shown], shown))
        if 'metadata' in chosen:
            clear_details(doc)
            if not locked:
                doc.xref_set_key(-1, 'ID', 'null')
        doc.save(target, garbage=3, deflate=True, use_objstms=0 if locked else 1, encryption=pymupdf.PDF_ENCRYPT_KEEP if locked else pymupdf.PDF_ENCRYPT_NONE)
    return prove(path, target, chosen, before, password, allowed, clock, report, known_covers)


def prove(path, target, chosen, before, password, allowed, clock, report, covers):
    after, texts, _details = look_pdf(target, password, clock, lambda share: report(0.5 + 0.25 * share), covers)
    phrases = list(dict.fromkeys(bare(phrase) for kind in chosen for phrase in before.phrases.get(kind, ())))
    visible = proof.flat(' '.join(texts))
    with open_pdf(path, password) as one, open_pdf(target, password) as two:
        still = proof.in_pdf(two, phrases) if phrases else []
        told = told_elsewhere(two) if phrases else []
        still += [phrase for phrase in phrases if phrase not in still and any(proof.word_in(phrase, text) for text in told)]
        changed = changed_pages(one, two, allowed, clock, lambda share: report(0.75 + 0.25 * share))
    return {
        'removed': {kind: before.kinds[kind]['count'] - after.kinds.get(kind, {'count': 0})['count'] for kind in chosen},
        'left': {kind: after.kinds[kind]['count'] for kind in chosen if kind in after.kinds},
        'still': [phrase for phrase in still if phrase not in visible], 'visible': [phrase for phrase in phrases if phrase in visible],
        'changed_pages': changed, 'after': after,
    }
