import base64
import hashlib
import json
import os
import threading
from collections import OrderedDict

import pymupdf

from . import pdf_collisions, pdf_order, pdf_scan
from .font_match import FontLibrary
from .pdf_changes import apply_page_ops, ocr_able, page_images
from .pdf_extras import Extras, forget_files, keep_files, keep_labels, keep_language
from .pdf_page import COLORED_ANNOTS, FILLED_ANNOTS, MOVABLE_ANNOTS, SHAPE_ANNOTS, WIDGET_TYPES, annot_frame, bare_name, page_fonts, prepare_page, rect_of, text_blocks
from .pdf_privacy import clear_metadata, forget_hidden
from .pdf_search import MAX_MATCHES, search_page
from .pdf_typeset import EditContext
from .web_fonts import web_font_bytes

PAGE_SIZE_LIMIT = (36, 14400)
WHOLE_DOCUMENT = ('page', 'sanitize', 'digital_sign')


def annot_color(values):
    values = list(values or [])
    if len(values) == 1:
        values *= 3
    return '#' + ''.join(f'{round(max(0, min(1, v)) * 255):02x}' for v in values) if len(values) == 3 else None


def annot_look(annot):
    kind = annot.type[1]
    if kind not in COLORED_ANNOTS:
        return {}
    look = {'color': annot_color(annot.colors.get('stroke')), 'opacity': round(annot.opacity, 2) if annot.opacity >= 0 else 1}
    if kind in SHAPE_ANNOTS:
        width = annot.border.get('width')
        look['width'] = round(width, 2) if width is not None and width >= 0 else 1
    if kind in FILLED_ANNOTS:
        look['fill'] = annot_color(annot.colors.get('fill'))
    return look


def page_layout(page, ctx=None):
    ctx = ctx or EditContext(page.parent)
    fonts = page_fonts(page)
    images = []
    for image in page_images(page):
        bbox = image['bbox'] & page.rect
        if bbox.width > 4 and bbox.height > 4:
            images.append({
                'xref': image['xref'], 'bbox': [round(v, 2) for v in image['bbox']], 'movable': image['movable'],
                'stable': 0 < image['xref'] < ctx.original_xrefs,
            })
    annots = []
    for annot in page.annots():
        kind = annot.type[1]
        if kind in ('Popup', 'Link', 'Widget'):
            continue
        annots.append({'kind': kind, 'rect': [round(v, 2) for v in annot_frame(annot)], 'movable': kind in MOVABLE_ANNOTS, 'text': annot.info.get('content', ''), **annot_look(annot)})
    widgets = []
    for widget in page.widgets():
        kind = WIDGET_TYPES.get(widget.field_type)
        if not kind:
            continue
        widgets.append({
            'name': widget.field_name, 'kind': kind, 'rect': [round(v, 2) for v in widget.rect],
            'value': widget.field_value if kind not in ('checkbox', 'radio') else widget.field_value not in (False, 'Off', '', None),
            'options': widget.choice_values or [], 'multiline': bool(widget.field_flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE),
            'readonly': bool(widget.field_flags & pymupdf.PDF_FIELD_IS_READ_ONLY),
        })
    words = [[round(w[0], 1), round(w[1], 1), round(w[2], 1), round(w[3], 1), w[5], w[6]] for w in page.get_text('words', flags=pymupdf.TEXT_MEDIABOX_CLIP)]
    turned = []
    blocks = text_blocks(page, fonts, ctx, turned)
    covered = sum((pymupdf.Rect(i['bbox']) & page.rect).get_area() for i in images)
    return {
        'width': round(page.rect.width, 2), 'height': round(page.rect.height, 2),
        'blocks': blocks, 'images': images, 'annots': annots, 'widgets': widgets, 'words': words,
        'fixed_text': [{'bbox': [round(v, 2) for v in item['bbox']], 'text': item['text'], 'angle': item['angle']} for item in turned],
        'scanned': not words and covered >= page.rect.get_area() * 0.5,
    }


def group_ops(ops, page_count):
    pages = {}
    for op in ops or []:
        if op.get('type') in WHOLE_DOCUMENT:
            continue
        try:
            index = int(op.get('page'))
        except (TypeError, ValueError):
            continue
        if 0 <= index < page_count:
            pages.setdefault(index, []).append(op)
    return pages


def blank_size(op):
    try:
        width, height = [float(v) for v in op.get('size')[:2]]
    except (TypeError, ValueError, IndexError):
        return 595.0, 842.0
    low, high = PAGE_SIZE_LIMIT
    return max(low, min(high, width)), max(low, min(high, height))


def page_structure(ops, count):
    order = list(range(count))
    rotation = {}
    blanks = {}
    for op in ops or []:
        if op.get('type') != 'page':
            continue
        try:
            pid = int(op.get('page'))
            target = int(op.get('to') or 0)
        except (TypeError, ValueError):
            continue
        action = op.get('action')
        if action == 'insert' and pid == count + len(blanks) and pid not in order:
            blanks[pid] = blank_size(op)
            order.insert(max(0, min(len(order), target)), pid)
        elif pid not in order:
            continue
        elif action == 'delete' and len(order) > 1:
            order.remove(pid)
        elif action == 'move':
            order.remove(pid)
            order.insert(max(0, min(len(order), target)), pid)
        elif action == 'rotate':
            rotation[pid] = (rotation.get(pid, 0) + int(op.get('angle') or 90)) % 360
    return order, rotation, blanks


def add_blanks(doc, blanks, upto=None):
    for pid in sorted(blanks):
        if upto is not None and pid > upto:
            break
        width, height = blanks[pid]
        doc.new_page(width=width, height=height)


def sanitize(doc, options):
    pick = lambda key: bool(options.get(key))
    if pick('comments'):
        for page in doc:
            for xref in [a.xref for a in page.annots() if a.type[1] not in ('Widget', 'Link')]:
                annot = page.load_annot(xref)
                if annot:
                    page.delete_annot(annot)
    if pick('metadata'):
        clear_metadata(doc)
    if pick('attachments'):
        forget_files(doc)
    doc.scrub(
        attached_files=pick('attachments'), embedded_files=pick('attachments'), hidden_text=pick('hidden_text'),
        javascript=pick('javascript'), metadata=pick('metadata'), xml_metadata=pick('metadata'),
        remove_links=pick('links'), reset_fields=pick('fields'), reset_responses=pick('comments'),
        thumbnails=True, redactions=False, clean_pages=True,
    )


def signature_placement(doc, ops, order):
    op = next((o for o in reversed(ops or []) if o.get('type') == 'digital_sign'), None)
    try:
        pid = int(op['page']) if op else -1
        rect = rect_of(op['rect']) if op else None
    except (KeyError, TypeError, ValueError):
        return None
    if pid not in order or rect is None or rect.is_empty:
        return None
    page = doc[pid]
    prepare_page(page)
    box = (rect * ~page.transformation_matrix).normalize()
    return {
        'page': order.index(pid), 'box': tuple(round(v, 2) for v in box),
        'reason': str(op.get('reason') or '')[:200], 'location': str(op.get('location') or '')[:200],
    }


def apply_ops(doc, ops, progress=None):
    ctx = EditContext(doc, final=True)
    count = doc.page_count
    order, rotation, blanks = page_structure(ops, count)
    add_blanks(doc, blanks)
    grouped = sorted(group_ops(ops, doc.page_count).items())
    for done, (index, page_ops) in enumerate(grouped, 1):
        apply_page_ops(ctx, doc[index], page_ops)
        if progress:
            progress(done, len(grouped))
    placement = signature_placement(doc, ops, order)
    for pid, angle in rotation.items():
        page = doc[pid]
        page.set_rotation((page.rotation + angle) % 360)
    cleanup = next((op for op in reversed(ops or []) if op.get('type') == 'sanitize'), None)
    if cleanup and isinstance(cleanup.get('options'), dict):
        sanitize(doc, cleanup['options'])
    if order != list(range(doc.page_count)):
        extras = Extras(doc)
        doc.select(order)
        keep_files(doc, extras)
        keep_language(doc, [extras])
        keep_labels(doc, [extras], [(0, index) if index < count else None for index in order])
    cleaned = forget_hidden(doc, ctx.hidden) if any(op.get('type') == 'redact' for op in ops or []) else {}
    return {'signature': placement, 'cleaned': cleaned, 'fonts_added': bool(ctx.origins) or any(op.get('type') == 'text' and op.get('runs') for op in ops or [])}


def ops_for_page(ops, page):
    return [op for op in ops or [] if op.get('page') == page or (op.get('type') == 'page' and op.get('action') == 'insert')]


def search_document(path, ops, query, kinds, whole_word=False, progress=None, pages=None, match_case=False, broken=False):
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            return [], False
        ctx = EditContext(doc, wait=False)
        order, _rotation, blanks = page_structure(ops, doc.page_count)
        add_blanks(doc, blanks)
        order = [index for index in order if pages is None or index in pages]
        grouped = group_ops(ops, doc.page_count)
        results = []
        if progress:
            progress(0, len(order))
        for done, index in enumerate(order, 1):
            page = doc[index]
            try:
                page = apply_page_ops(ctx, page, grouped[index]) if grouped.get(index) else page
            except pdf_scan.OcrPending:
                page = doc.reload_page(page)
            prepare_page(page)
            for match in search_page(page, query, kinds, whole_word, match_case=match_case, broken=broken):
                results.append(dict(match, page=index))
                if len(results) >= MAX_MATCHES:
                    return results, True
            if progress:
                progress(done, len(order))
        return results, False


class PreviewCache:
    def __init__(self, limit=48):
        self.limit = limit
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def key(self, path, index, ops, width):
        stat = os.stat(path)
        payload = json.dumps(ops, sort_keys=True, separators=(',', ':'), default=str)
        ready = FontLibrary.shared().ready.is_set()
        return (path, stat.st_mtime_ns, stat.st_size, index, width, ready, hashlib.blake2b(payload.encode(), digest_size=16).digest())

    def get(self, key):
        with self.lock:
            if key in self.items:
                self.items.move_to_end(key)
                return self.items[key]
        return None

    def put(self, key, value):
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)
            while len(self.items) > self.limit:
                self.items.popitem(last=False)


PREVIEWS = PreviewCache()


def render_preview(path, index, ops, width):
    key = PREVIEWS.key(path, index, ops, width)
    cached = PREVIEWS.get(key)
    if cached is None:
        cached = build_preview(path, index, ops, width)
        if cached is not None and not cached.get('ocr_pending'):
            PREVIEWS.put(key, cached)
    return dict(cached) if cached is not None else None


def fit_report(ctx, page, written):
    collisions = {str(i): hits for i, hits in pdf_collisions.report(page, written).items()}
    return {
        'collisions': collisions,
        'overflow': {str(i): by for (number, i), by in ctx.overflow.items() if number == page.number and str(i) in collisions},
        'shrunk': {str(i): scale for (number, i), scale in ctx.shrunk.items() if number == page.number},
    }


def check_fit(path, index, ops):
    with pymupdf.open(path) as doc:
        ctx = EditContext(doc, wait=False)
        add_blanks(doc, page_structure(ops, doc.page_count)[2], index)
        try:
            page = apply_page_ops(ctx, doc[index], group_ops(ops, doc.page_count).get(index, []))
        except pdf_scan.OcrPending:
            return {}
        return fit_report(ctx, page, {i: item for (number, i), item in ctx.written.items() if number == index})


def build_preview(path, index, ops, width):
    with pymupdf.open(path) as doc:
        if doc.needs_pass or index < 0:
            return None
        ctx = EditContext(doc, wait=False)
        _order, _rotation, blanks = page_structure(ops, doc.page_count)
        if index >= doc.page_count:
            if index not in blanks:
                return None
            add_blanks(doc, blanks, index)
        able = ocr_able(doc[index])
        try:
            page = apply_page_ops(ctx, doc[index], group_ops(ops, doc.page_count).get(index, []))
        except pdf_scan.OcrPending as pending:
            return {'ocr_pending': True, **({'task_id': pending.task_id} if pending.task_id else {})}
        layout = page_layout(page, ctx)
        layout['ocr_able'] = able
        written = {i: item for (number, i), item in ctx.written.items() if number == index}
        layout['blocks'] = pdf_order.order_blocks(layout['blocks'], written)
        layout['words'] = pdf_order.order_words(layout['words'], written)
        layout.update(fit_report(ctx, page, written))
        zoom = max(0.05, min(5.0, width / max(1.0, page.rect.width)))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        layout['image'] = 'data:image/jpeg;base64,' + base64.b64encode(pix.tobytes(output='jpeg', jpg_quality=85)).decode()
        return layout


def web_font(path, xref):
    with pymupdf.open(path) as doc:
        if xref <= 0 or xref >= doc.xref_length():
            return None
        try:
            name, ext, _type, buffer = doc.extract_font(xref)
        except Exception:
            return None
        if not buffer:
            return None
        data = web_font_bytes(buffer, ext, bare_name(name) or 'Embedded')
        return ('otf' if ext in ('cff', 'cid', 'otf') else 'ttf', data) if data else None


def page_sizes(path):
    with pymupdf.open(path) as doc:
        sizes = []
        for page in doc:
            rect = page.rect
            sizes.append([round(rect.width, 2), round(rect.height, 2)])
        return sizes


def scan_pages(path):
    with pymupdf.open(path) as doc:
        found, unread = [], []
        for page in doc:
            area = page.rect.get_area()
            cover = sum((pymupdf.Rect(info['bbox']) & page.rect).get_area() for info in page.get_image_info())
            if area and cover >= area * 0.5:
                found.append(page.number)
                if not page.get_text().strip():
                    unread.append(page.number)
        return found, unread
