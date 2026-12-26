import re
from collections import Counter
from itertools import cycle

import numpy as np
import pymupdf
import pymupdf.mupdf as mupdf
from pymupdf import _make_PdfFilterOptions

from . import pdf_collisions, pdf_marks, pdf_order, pdf_scan, pdf_tags
from .pdf_page import COLORED_ANNOTS, DRAWN_ANNOTS, FILLED_ANNOTS, FRAMED_ANNOTS, KEEP_GRAPHICS, MARKUP_KINDS, SHAPE_ANNOTS, WIDGET_TYPES, annot_frame, page_fonts, prepare_page, rect_of, rgb, used_chars
from .pdf_typeset import SMALLEST, readable_scale, write_text


def shrink(rect):
    r = rect_of(rect)
    pad = r.height * 0.25
    return pymupdf.Rect(r.x0 + 0.3, r.y0 + pad, r.x1 - 0.3, r.y1 - pad)


def baked_background(page, area, before):
    after = page.get_pixmap(clip=area, matrix=pymupdf.Matrix(2, 2), alpha=False)
    a, b = after.samples, before.samples
    if len(a) != len(b) or not a:
        return None
    step = max(1, len(a) // 200000)
    old, new = (np.frombuffer(data, np.uint8)[::step].astype(np.int16) for data in (b, a))
    if np.abs(new - old).mean() >= 3:
        return None
    stride = 3 * max(1, len(a) // 60000)
    color = Counter(a[i:i + 3] for i in range(0, len(a) - 2, stride)).most_common(1)[0][0]
    return tuple(c / 255 for c in color)


def apply_own_redactions(page, rects, fill, **options):
    doc = page.parent
    pending = [xref for xref, kind, _id in page.annot_xrefs() if kind == pymupdf.PDF_ANNOT_REDACT]
    if pending:
        keep = [xref for xref, kind, _id in page.annot_xrefs() if kind != pymupdf.PDF_ANNOT_REDACT]
        doc.xref_set_key(page.xref, 'Annots', annots_array(keep))
        page = doc.reload_page(page)
    for rect in rects:
        page.add_redact_annot(rect, fill=fill)
    page.apply_redactions(**options)
    if pending:
        current = [xref for xref, _kind, _id in page.annot_xrefs()]
        doc.xref_set_key(page.xref, 'Annots', annots_array(current + pending))
        page = doc.reload_page(page)
    return page


def annots_array(xrefs):
    return '[' + ' '.join(f'{xref} 0 R' for xref in xrefs) + ']'


def remove_text(ctx, page, op):
    removes = [rect_of(r) for r in op.get('remove') or []]
    marker = None
    carried = pdf_marks.Carried()
    if removes:
        before = pdf_tags.text_ids(pdf_tags.contents(page)[1]) if pdf_tags.is_tagged(ctx.doc, page) else {}
        area = pymupdf.Rect(removes[0])
        for r in removes[1:]:
            area |= r
        area = (area + (-1, -1, 1, 1)) & page.rect
        snapshot = page.get_pixmap(clip=area, matrix=pymupdf.Matrix(2, 2), alpha=False)
        carried = pdf_marks.collect(page, [shrink(r) for r in removes], ctx.drawings(page))
        forget_written(ctx, page, removes)
        page = apply_own_redactions(page, [shrink(r) for r in removes], False, **KEEP_GRAPHICS)
        lines = [rect + (-0.6, -0.6, 0.6, 0.6) for mark in carried.marks for rect in mark.drawn]
        if lines:
            page = apply_own_redactions(page, lines, False, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED, text=pymupdf.PDF_REDACT_TEXT_NONE)
            pdf_marks.forget_kept_rules(page, carried)
            ctx.drawn.pop(page.number, None)
        page = pdf_marks.restore_untouched(page, carried)
        if before:
            marker = pdf_tags.detach(page, before)
            page = ctx.doc.reload_page(page)
        cover = baked_background(page, area, snapshot)
        if cover and not pdf_scan.inpaint(page, area, snapshot, removes):
            page.draw_rect(area, color=None, fill=cover, overlay=True)
    return page, (marker, carried)


def forget_written(ctx, page, rects):
    middle = lambda box: pymupdf.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
    for (number, _index), item in ctx.written.items():
        if number == page.number:
            item['words'] = [word for word in item['words'] if not any(rect.contains(middle(pdf_collisions.tight(word))) for rect in rects)]


def with_room(ctx, page, op, others):
    if not op.get('grow') and readable_scale(op) == SMALLEST:
        return op, None, None
    size = max((float(run.get('s') or 12) for run in op['runs']), default=12)
    rules = pdf_collisions.page_rules(ctx.drawings(page))
    words = page.get_text('words') + [(*rect, '', -1, number, 0) for number, rect in enumerate(others)]
    *room, cell = pdf_collisions.side_room(page, rect_of(op['rect']), size, rules, [pymupdf.Rect(word[:4]) for word in words])
    limited = {**op, 'room': room, 'cell': cell}
    home = [rect_of(r) for r in op.get('remove') or []]
    judge = lambda placed: pdf_collisions.score(page, {'words': placed, 'home': home, 'rules': []}, words, pdf_collisions.page_images(page), rules)
    if op.get('fit'):
        return limited, None, judge
    return limited, None if cell else judge, None


def place_text(ctx, page, op, left, others=()):
    marker, carried = left
    if op.get('runs') and op.get('rect'):
        previous = set(page.get_contents())
        limited, judge, spill = with_room(ctx, page, op, others)
        overflow, words = write_text(page, limited, ctx.picker(page), ctx, judge, spill)
        rules = pdf_marks.place(page, carried, words)
        if rules:
            ctx.drawn.pop(page.number, None)
        ctx.written[ctx.current] = {'words': words, 'home': [rect_of(r) for r in op.get('remove') or []], 'rules': rules, 'place': None, 'step': 0}
        if marker:
            pdf_tags.attach(page, marker, previous)
        if overflow:
            ctx.overflow[ctx.current] = round(overflow, 2)
    return page


def text_places(ctx, page, ops):
    written = {} if ctx.final else {index: item for (number, index), item in ctx.written.items() if number == page.number}
    return pdf_order.places(page, [[tuple(shrink(r)) for r in op.get('remove') or []] for op in ops], written)


def keep_order(ctx, page, places, left, streams):
    step = 1 + max((item['step'] for item in ctx.written.values()), default=0)
    for index, place in places.items():
        item = ctx.written.get((page.number, index))
        if item:
            item.update(place=place, step=step)
    return pdf_order.restore(page, [(places[index], streams[index]) for index in places], left) if ctx.final else page


def added_streams(page, previous):
    return [xref for xref in page.get_contents() if xref not in previous]


def op_text(ctx, page, op):
    places, left = text_places(ctx, page, [op])
    page, kept = remove_text(ctx, page, op)
    previous = set(page.get_contents())
    page = place_text(ctx, page, op, kept)
    index = ctx.current[1]
    return keep_order(ctx, page, {index: places[0]}, left, {index: added_streams(page, previous)})


def rect_distance(a, b):
    return abs(a.x0 - b.x0) + abs(a.y0 - b.y0) + abs(a.x1 - b.x1) + abs(a.y1 - b.y1)


def image_draws(page, drop=None, capture=None):
    pdfpage = pymupdf._as_pdf_page(page)
    page_matrix = mupdf.FzMatrix()
    mupdf.pdf_page_transform(pdfpage, mupdf.FzRect(), page_matrix)
    unit = mupdf.FzRect(mupdf.FzRect.Fixed_UNIT)
    draws = []
    dropped = []

    class Options(mupdf.PdfSanitizeFilterOptions2):
        def __init__(self):
            super().__init__()
            self.use_virtual_image_filter()

        def image_filter(self, _ctx, ctm, _name, image, _scissor):
            ctm = mupdf.FzMatrix(ctm)
            box = mupdf.fz_transform_rect(unit, mupdf.fz_concat(ctm, page_matrix))
            draws.append({
                'bbox': pymupdf.Rect(box.x0, box.y0, box.x1, box.y1),
                'upright': abs(ctm.b) < 1e-6 and abs(ctm.c) < 1e-6 and ctm.a > 0 and ctm.d > 0,
                'mask': bool(image.imagemask),
            })
            if len(draws) - 1 in (drop, capture):
                dropped.append(mupdf.FzImage(mupdf.ll_fz_keep_image(image)))
            if len(draws) - 1 == drop:
                return None
            return mupdf.ll_fz_keep_image(image)

    options = Options()
    filters = _make_PdfFilterOptions(recurse=1, instance_forms=1, no_update=int(drop is None), sanitize=1, sopts=options)
    mupdf.pdf_filter_page_contents(pdfpage.doc(), pdfpage, filters)
    return draws, (dropped[0] if dropped else None)


def page_images(page):
    draws, _ = image_draws(page)
    infos = page.get_image_info(xrefs=True)
    for draw in draws:
        match = min(infos, key=lambda info: rect_distance(pymupdf.Rect(info['bbox']), draw['bbox']), default=None)
        close = match is not None and rect_distance(pymupdf.Rect(match['bbox']), draw['bbox']) < 1
        draw['xref'] = match['xref'] if close else 0
        draw['movable'] = draw['upright'] and not draw['mask']
    return draws


def find_image(images, xref, bbox):
    target = rect_of(bbox)
    scored = [(rect_distance(image['bbox'], target) - (0.5 if xref and image['xref'] == xref else 0), i) for i, image in enumerate(images)]
    score, index = min(scored, default=(99, -1))
    return index if score < 4 else -1


def decoded_pixmap(image):
    pix = pymupdf.Pixmap(mupdf.fz_get_pixmap_from_image(image, mupdf.FzIrect(mupdf.fz_infinite_irect), mupdf.FzMatrix())[0])
    if pix.colorspace and pix.colorspace.n > 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return pix


def copy_image(ctx, page, rect, source):
    xref = int(source.get('xref') or 0)
    if 0 < xref < ctx.original_xrefs:
        page.insert_image(rect, xref=xref, keep_proportion=False)
    elif source.get('bbox'):
        images = page_images(page)
        index = find_image(images, xref, source['bbox'])
        if index >= 0:
            _draws, decoded = image_draws(page, capture=index)
            if decoded is not None:
                page.insert_image(rect, pixmap=decoded_pixmap(decoded), keep_proportion=False)
    return page


def op_image(ctx, page, op):
    rect = rect_of(op['rect']) if op.get('rect') else None
    path = op.get('path')
    if rect and isinstance(op.get('source'), dict) and not path:
        return copy_image(ctx, page, rect, op['source'])
    if op.get('remove'):
        images = page_images(page)
        index = find_image(images, int(op.get('xref') or 0), op['remove'])
        if index >= 0:
            image = images[index]
            if rect and not path and not image['movable']:
                return page
            _draws, decoded = image_draws(page, drop=index)
            page = ctx.doc.reload_page(page)
            if rect and not path:
                if image['xref']:
                    page.insert_image(rect, xref=image['xref'], keep_proportion=False)
                elif decoded is not None:
                    page.insert_image(rect, pixmap=decoded_pixmap(decoded), keep_proportion=False)
                return page
        elif rect and not path:
            return page
    if rect and path:
        page.insert_image(rect, filename=path, keep_proportion=False)
    return page


def border_width(value):
    return max(0.2, min(30.0, float(value or 2)))


def opacity_of(value):
    return max(0.05, min(1.0, float(value)))


def op_annot(ctx, page, op):
    kind = op.get('kind')
    color = rgb(op.get('color'), (1, 0.85, 0) if kind == 'highlight' else (0.9, 0.1, 0.1))
    fill = rgb(op['fill']) if op.get('fill') else None
    width = border_width(op.get('width'))
    if kind in MARKUP_KINDS:
        quads = [rect_of(r).quad for r in op.get('rects') or []]
        if not quads:
            return page
        annot = getattr(page, f'add_{kind}_annot')(quads)
        annot.set_colors(stroke=color)
    elif kind == 'ink':
        strokes = [[(float(x), float(y)) for x, y in stroke] for stroke in op.get('points') or [] if len(stroke) > 1]
        if not strokes:
            return page
        annot = page.add_ink_annot(strokes)
        annot.set_colors(stroke=color)
        annot.set_border(width=width)
    elif kind in ('rect', 'ellipse'):
        rect = rect_of(op['rect'])
        annot = page.add_rect_annot(rect) if kind == 'rect' else page.add_circle_annot(rect)
        annot.set_colors(stroke=color, fill=fill)
        annot.set_border(width=width)
    elif kind in ('line', 'arrow'):
        x0, y0, x1, y1 = [float(v) for v in op['rect'][:4]]
        annot = page.add_line_annot((x0, y0), (x1, y1))
        annot.set_colors(stroke=color, fill=color)
        annot.set_border(width=width)
        if kind == 'arrow':
            annot.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
    elif kind == 'note':
        x, y = [float(v) for v in op['rect'][:2]]
        annot = page.add_text_annot((x, y), str(op.get('text') or ''), icon='Comment')
        annot.set_colors(stroke=color)
    else:
        return page
    if op.get('opacity') is not None:
        annot.set_opacity(opacity_of(op['opacity']))
    annot.update()
    return page


def find_annot(page, rect):
    target = rect_of(rect)
    best, score = None, 3.0
    for annot in page.annots():
        if annot.type[1] in ('Popup', 'Link', 'Widget'):
            continue
        diff = rect_distance(annot_frame(annot), target)
        if diff < score:
            best, score = annot, diff
    return best


def shifted(points, dx, dy):
    return [(x + dx, y + dy) for x, y in points]


def clone_annot(page, annot, dx, dy):
    kind = annot.type[1]
    colors = annot.colors
    rect = annot_frame(annot) + (dx, dy, dx, dy)
    vertices = annot.vertices or []
    if kind in ('Square', 'Circle'):
        copy = page.add_rect_annot(rect) if kind == 'Square' else page.add_circle_annot(rect)
    elif kind == 'Ink':
        copy = page.add_ink_annot([shifted(stroke, dx, dy) for stroke in vertices])
    elif kind == 'Line' and len(vertices) >= 2:
        copy = page.add_line_annot(*shifted(vertices[:2], dx, dy))
        copy.set_line_ends(*annot.line_ends)
    elif kind in ('Highlight', 'Underline', 'StrikeOut', 'Squiggly') and len(vertices) >= 4:
        points = shifted(vertices, dx, dy)
        quads = [pymupdf.Quad(*points[i:i + 4]) for i in range(0, len(points) - 3, 4)]
        copy = getattr(page, f'add_{kind.lower()}_annot')(quads)
    elif kind == 'Text':
        copy = page.add_text_annot(rect.tl, annot.info.get('content', ''), icon='Comment')
    else:
        return
    copy.set_colors(stroke=colors.get('stroke'), fill=colors.get('fill'))
    if annot.border.get('width') is not None and kind not in ('Highlight', 'Underline', 'StrikeOut', 'Squiggly', 'Text'):
        copy.set_border(width=annot.border['width'])
    copy.set_opacity(annot.opacity if annot.opacity >= 0 else 1)
    copy.set_info(annot.info)
    copy.update()


def shifted_numbers(text, dx, dy):
    steps = cycle((dx, dy))
    return re.sub(r'[-+]?(?:\d+\.?\d*|\.\d+)', lambda number: f'{float(number[0]) + next(steps):.4f}', text)


def move_drawing(page, annot, dx, dy):
    doc, xref, key = page.parent, annot.xref, DRAWN_ANNOTS[annot.type[1]]
    values = {name: array_text(doc, xref, name) for name in ('Rect', key)}
    if any(value is None or re.search(r'\d+ \d+ R', value) for value in values.values()):
        return page
    for name, value in values.items():
        doc.xref_set_key(xref, name, shifted_numbers(value, dx, -dy))
    return doc.reload_page(page)


def restyle_annot(annot, style):
    kind = annot.type[1]
    if kind not in COLORED_ANNOTS:
        return
    if style.get('color'):
        color = rgb(style['color'])
        annot.set_colors(stroke=color, fill=color if kind == 'Line' else None)
    if 'fill' in style and kind in FILLED_ANNOTS:
        annot.set_colors(fill=rgb(style['fill']) if style['fill'] else [])
    if style.get('width') and kind in SHAPE_ANNOTS:
        annot.set_border(width=border_width(style['width']))
    if style.get('opacity') is not None:
        annot.set_opacity(opacity_of(style['opacity']))
    annot.update()


def op_annot_edit(ctx, page, op):
    annot = find_annot(page, op['target'])
    if not annot:
        return page
    if isinstance(op.get('copy'), list):
        dx, dy = [float(v) for v in op['copy'][:2]]
        clone_annot(page, annot, dx, dy)
    elif op.get('delete'):
        page.delete_annot(annot)
    elif isinstance(op.get('style'), dict):
        restyle_annot(annot, op['style'])
    elif op.get('rect') and annot.type[1] in DRAWN_ANNOTS:
        frame, rect = annot_frame(annot), rect_of(op['rect'])
        return move_drawing(page, annot, rect.x0 - frame.x0, rect.y0 - frame.y0)
    elif op.get('rect') and annot.type[1] in FRAMED_ANNOTS:
        annot.set_rect(rect_of(op['rect']))
        annot.update()
    return page


def hidden_spans(page):
    found, visible = [], False
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                if not ''.join(c['c'] for c in span.get('chars', [])).strip():
                    continue
                if span.get('alpha', 255) == 0:
                    found.append(pymupdf.Rect(span['bbox']))
                else:
                    visible = True
    return found, visible


def image_cover(page):
    return sum((image['bbox'] & page.rect).get_area() for image in page_images(page))


def ocr_able(page):
    if image_cover(page) < page.rect.get_area() * 0.5:
        return False
    return not hidden_spans(page)[1]


def strip_hidden_text(page):
    rects, _visible = hidden_spans(page)
    if not rects:
        return page
    for rect in rects:
        page.add_redact_annot(rect, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return page.parent.reload_page(page)


def op_ocr(ctx, page, op):
    if op.get('force'):
        if not ocr_able(page):
            return page
        page = strip_hidden_text(page)
    elif page.get_text('words'):
        return page
    progress = pdf_scan.recognize(page, ctx.wait, op.get('retry'))
    if progress:
        page = ctx.doc.reload_page(page)
        progress.update('fonts', pdf_scan.MATCHING)
        ctx.scan_font(page)
        progress.finish()
    return page


def op_whiteout(ctx, page, op):
    fill = rgb(op.get('color'), (1, 1, 1))
    if op.get('erase'):
        page = ctx.doc.reload_page(op_redact(ctx, page, op, fill))
    page.draw_rect(rect_of(op['rect']), color=None, fill=fill, overlay=True)
    return page


def without_ref(value, xref):
    refs = [ref for ref in re.findall(r'(\d+) (\d+) R', value) if int(ref[0]) != xref]
    return '[' + ' '.join(f'{num} {gen} R' for num, gen in refs) + ']'


def key_place(doc, xref, key):
    *path, name = key.split('/')
    owner, inside = xref, []
    for part in path:
        kind, value = doc.xref_get_key(owner, '/'.join([*inside, part]))
        owner, inside = (int(value.split()[0]), []) if kind == 'xref' else (owner, [*inside, part])
    return owner, '/'.join([*inside, name])


def array_text(doc, xref, key):
    kind, value = doc.xref_get_key(xref, key)
    if kind == 'xref':
        value = doc.xref_object(int(value.split()[0]), compressed=True)
        kind = 'array' if value.startswith('[') else 'null'
    return value if kind == 'array' else None


def drop_ref(doc, owner, key, xref):
    refs = array_text(doc, owner, key)
    if refs is None:
        return None
    left = without_ref(refs, xref)
    doc.xref_set_key(owner, key, left)
    return left


def detach_field(doc, xref):
    kind, parent = doc.xref_get_key(xref, 'Parent')
    if kind == 'xref':
        owner = int(parent.split()[0])
        if drop_ref(doc, owner, 'Kids', xref) == '[]':
            detach_field(doc, owner)
        return
    drop_ref(doc, *key_place(doc, doc.pdf_catalog(), 'AcroForm/Fields'), xref)


def set_form_key(doc, key, value):
    doc.xref_set_key(*key_place(doc, doc.pdf_catalog(), f'AcroForm/{key}'), value)


def drop_second_copy(doc):
    owner, key = key_place(doc, doc.pdf_catalog(), 'AcroForm/XFA')
    if doc.xref_get_key(owner, key)[0] != 'null':
        doc.xref_set_key(owner, key, 'null')


def remove_widgets(page, xrefs):
    doc = page.parent
    drop_second_copy(doc)
    keep = [xref for xref, _kind, _id in page.annot_xrefs() if xref not in xrefs]
    doc.xref_set_key(page.xref, 'Annots', annots_array(keep))
    for xref in xrefs:
        detach_field(doc, xref)
    return doc.reload_page(page)


def op_redact(ctx, page, op, fill=(0, 0, 0)):
    rects = [rect_of(r) for r in op.get('rects') or [op['rect']]]
    ctx.hidden.add(page, rects)
    forget_written(ctx, page, rects)
    hits = lambda area: any(area.intersects(r) for r in rects)
    covered = [w.xref for w in page.widgets() if hits(w.rect)]
    if covered:
        page = remove_widgets(page, set(covered))
    for xref in [a.xref for a in page.annots() if a.type[1] not in ('Popup', 'Redact') and hits(a.bounds)]:
        annot = page.load_annot(xref)
        if annot:
            page.delete_annot(annot)
    for link in [link for link in page.get_links() if hits(pymupdf.Rect(link['from']))]:
        page.delete_link(link)
    return apply_own_redactions(page, rects, fill)


def op_form(ctx, page, op):
    target = rect_of(op['rect']) if op.get('rect') else None
    for widget in page.widgets():
        if widget.field_name != op.get('name'):
            continue
        if target and abs(widget.rect.x0 - target.x0) + abs(widget.rect.y0 - target.y0) > 2:
            continue
        kind = WIDGET_TYPES.get(widget.field_type)
        value = op.get('value')
        if kind == 'radio':
            if not value:
                continue
            widget.field_value = True
        elif kind == 'checkbox':
            widget.field_value = widget.on_state() if value else 'Off'
        else:
            widget.field_value = '' if value is None else str(value)
        widget.update()
        set_form_key(ctx.doc, 'NeedAppearances', 'true')
        drop_second_copy(ctx.doc)
    return page


OPS = {
    'text': op_text, 'image': op_image, 'annot': op_annot, 'annot_edit': op_annot_edit,
    'whiteout': op_whiteout, 'redact': op_redact, 'form': op_form, 'ocr': op_ocr,
}
RELOAD_AFTER = {'text', 'image', 'redact', 'ocr'}
SUPERSEDED_BY_OCR = {'text', 'ocr'}


def page_plan(ops):
    plan = list(enumerate(ops))
    last = next((i for i in range(len(ops) - 1, -1, -1) if ops[i].get('type') == 'ocr' and ops[i].get('force')), None)
    if last is None:
        return plan
    kept = [(i, op) for i, op in plan[:last] if op.get('type') not in SUPERSEDED_BY_OCR]
    return [plan[last]] + kept + plan[last + 1:]


def text_batches(plan):
    batches = []
    for index, op in plan:
        head = batches[-1][0][1] if batches else None
        if op.get('type') == 'text' and op.get('g') is not None and head and head.get('type') == 'text' and head.get('g') == op.get('g'):
            batches[-1].append((index, op))
        else:
            batches.append([(index, op)])
    return batches


def apply_text_batch(ctx, page, batch):
    places, text_left = text_places(ctx, page, [op for _index, op in batch])
    removed, streams = [], {}
    for index, op in batch:
        ctx.current = (page.number, index)
        page, left = remove_text(ctx, page, op)
        page = ctx.doc.reload_page(page)
        removed.append(left)
    for (index, op), left in zip(batch, removed, strict=True):
        ctx.current = (page.number, index)
        others = [rect_of(other['rect']) for number, other in batch if number != index and other.get('rect') and other.get('runs')]
        previous = set(page.get_contents())
        page = ctx.doc.reload_page(place_text(ctx, page, op, left, others))
        streams[index] = added_streams(page, previous)
    return keep_order(ctx, page, {index: place for (index, _op), place in zip(batch, places, strict=True)}, text_left, streams)


def apply_page_ops(ctx, page, ops):
    prepare_page(page)
    ctx.chars[page.number], ctx.fonts[page.number] = used_chars(page), page_fonts(page)
    for batch in text_batches(page_plan(ops)):
        if len(batch) > 1:
            page = apply_text_batch(ctx, page, batch)
            continue
        index, op = batch[0]
        handler = OPS.get(op.get('type'))
        if not handler:
            continue
        ctx.current = (page.number, index)
        page = handler(ctx, page, op)
        if op.get('type') != 'text':
            ctx.drawn.pop(page.number, None)
        if op.get('type') in RELOAD_AFTER:
            page = ctx.doc.reload_page(page)
    return page
