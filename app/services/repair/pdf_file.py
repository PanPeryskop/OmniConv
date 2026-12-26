import re

import pymupdf

from .. import pdf_health
from ...utils.exceptions import CodedError
from .inflate import WRAPPED, inflate
from .pdf_objects import INHERITED, PARENT, PdfObjects
from .pdf_orphans import orphan_pages

IMAGE_WEIGHT = 200
SHEET_SIDE = 842
PICTURE_FILTERS = ('/DCTDecode', '/JPXDecode', '/CCITTFaxDecode', '/JBIG2Decode')


def opened(source):
    try:
        doc = pymupdf.open(source) if isinstance(source, str) else pymupdf.open('pdf', source)
        if doc.is_pdf and (doc.needs_pass or doc.page_count >= 0):
            return doc
        doc.close()
    except Exception:
        return None
    return None


def weight(doc, damage):
    total = 0
    for index in range(doc.page_count):
        if damage.get(index) == 'lost':
            continue
        try:
            page = doc[index]
            total += len(page.get_text().strip()) + IMAGE_WEIGHT * len(page.get_images()) + 1
        except Exception:
            continue
    return total


def clear_unreadable(doc):
    for xref in range(1, doc.xref_length()):
        try:
            doc.xref_object(xref)
        except Exception:
            doc.update_object(xref, 'null')


def inherit(doc, objects, page, tree):
    parent, seen = PARENT.search(objects.items[page].body), set()
    while parent and int(parent[1]) in objects.items and int(parent[1]) not in seen:
        number = int(parent[1])
        seen.add(number)
        for key in INHERITED:
            if doc.xref_get_key(page, key)[0] == 'null':
                kind, value = doc.xref_get_key(number, key)
                if kind != 'null':
                    doc.xref_set_key(page, key, value)
        parent = PARENT.search(objects.items[number].body)
    if doc.xref_get_key(page, 'MediaBox')[0] == 'null':
        doc.xref_set_key(page, 'MediaBox', '[0 0 595 842]')
    doc.xref_set_key(page, 'Parent', f'{tree} 0 R')


class Rebuilt:
    def __init__(self, source, budget):
        self.doc, self.lost, self.total, self.unsure, self.loose, self.composed, self.unread = None, [], None, 0, 0, 0, 0
        objects = PdfObjects(source, budget)
        self.locked = objects.locked
        if self.locked or not objects.items:
            return
        self.top = max(objects.items)
        order, pages, complete = objects.page_order()
        self.total = len(order) if complete else None
        self.lost = [number for number, page in enumerate(order, 1) if page not in pages] if complete else []
        used = {int(number) for page in pages for number in re.findall(rb'(\d+)\s+\d+\s+R', b' '.join(re.findall(rb'/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)', objects.items[page].body)))}
        nested = {int(number) for item in objects.items.values() if not item.is_stream and item.body.startswith(b'[') for number in re.findall(rb'(\d+)\s+\d+\s+R', item.body) if item.number in used}
        made, extra = [], []
        if not complete or self.lost:
            made, extra, self.unsure, self.unread = orphan_pages(objects, used | nested, self.number)
        kept = [page for page in order if page in pages]
        new = [(self.number(), body) for body in made]
        self.composed = len(new)
        if not kept and not new:
            loose = self.pictures(objects, set())
            if not loose:
                return
        else:
            loose = self.pictures(objects, pages) if new else []
        tree = self.number()
        extra += [(number, body + b'/Parent %d 0 R>>' % tree) for number, body in new]
        for item in loose:
            extra += self.picture_page(item, tree)
        kids = kept + [number for number, body in extra if body.startswith(b'<</Type/Page/')]
        extra.append((tree, b'<</Type/Pages/Count %d/Kids[%s]>>' % (len(kids), b' '.join(b'%d 0 R' % number for number in kids))))
        extra.append((self.number(), b'<</Type/Catalog/Pages %d 0 R>>' % tree))
        self.loose = len(loose)
        doc = opened(objects.written(extra))
        if doc:
            clear_unreadable(doc)
            for page in kept:
                try:
                    inherit(doc, objects, page, tree)
                except Exception:
                    continue
            try:
                self.doc = opened(doc.tobytes())
            except Exception:
                self.doc = None
            doc.close()

    def number(self):
        self.top += 1
        return self.top

    @staticmethod
    def pictures(objects, pages):
        masks = {int(found[1]) for item in objects.items.values() if item.is_stream for found in re.finditer(rb'/S?Mask\s+(\d+)\s+\d+\s+R', item.body)}
        named = b' '.join(item.body for item in objects.items.values() if not item.is_stream) if pages else b''
        used = {int(number) for number in re.findall(rb'(\d+)\s+\d+\s+R', named)}
        return [item for item in objects.items.values() if item.is_stream and item.says(rb'/Subtype\s*/Image') and item.number not in masks | used and item.stop > item.start]

    def picture_page(self, item, tree):
        sizes = [int(found[1]) if (found := re.search(rb'/%s\s+(\d+)' % side, item.body)) else 0 for side in (b'Width', b'Height')]
        if not all(sizes):
            return []
        scale = min(1, SHEET_SIDE / max(sizes))
        width, height = (max(1, round(side * scale)) for side in sizes)
        drawing = b'q %d 0 0 %d 0 0 cm /P Do Q' % (width, height)
        contents, page = self.number(), self.number()
        return [
            (contents, b'<</Length %d>>\nstream\n%s\nendstream' % (len(drawing), drawing)),
            (page, b'<</Type/Page/MediaBox[0 0 %d %d]/Resources<</XObject<</P %d 0 R>>>>/Contents %d 0 R/Parent %d 0 R>>' % (width, height, item.number, contents, tree)),
        ]


def tidy_streams(doc, budget):
    done = set()
    for index in range(doc.page_count):
        page = doc[index]
        for xref in page.get_contents():
            if xref in done or not 0 < xref < doc.xref_length() or not doc.xref_is_stream(xref):
                continue
            done.add(xref)
            if not pdf_health.whole(doc, xref, {}):
                found = inflate(data := doc.xref_stream_raw(xref), 0, len(data), WRAPPED, budget)
                text = found.data[:found.data.rfind(b'\n') + 1] or found.data
                doc.update_stream(xref, text or b' ')
        for image in page.get_images():
            xref = image[0]
            if xref in done or pdf_health.whole(doc, xref, {}) or not doc.xref_is_stream(xref):
                continue
            done.add(xref)
            kind = doc.xref_get_key(xref, 'Filter')[1].strip('[] ')
            if kind == '/DCTDecode':
                raw = doc.xref_stream_raw(xref)
                doc.update_stream(xref, raw + pdf_health.JPEG_END, compress=False)
                doc.xref_set_key(xref, 'Filter', '/DCTDecode')
            elif kind not in PICTURE_FILTERS:
                redraw(doc, page, xref)


def redraw(doc, page, xref):
    try:
        page.replace_image(xref, pixmap=pymupdf.Pixmap(doc, xref))
    except Exception:
        page.delete_image(xref)


def page_list(numbers):
    runs = []
    for number in sorted(numbers):
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ', '.join(str(first) if first == last else f'{first}-{last}' for first, last in runs[:20]) + (', …' if len(runs) > 20 else '')


def repair_pdf(path, source, target, notes, budget):
    try:
        return work_on_pdf(path, source, target, notes, budget)
    except CodedError:
        raise
    except Exception as error:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered') from error


def work_on_pdf(path, source, target, notes, budget):
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    doc = opened(path)
    if doc and doc.needs_pass:
        raise CodedError('err_pdf_password', 'PDF is password protected')
    count = doc.page_count if doc else 0
    damage = pdf_health.page_damage(doc) if count else {}
    if count and not damage and not doc.is_repaired and source.find(b'%PDF-', 0, 16) == 0:
        doc.close()
        return False
    rebuilt = None
    if not count or 'lost' in damage.values():
        rebuilt = Rebuilt(source, budget)
        if rebuilt.locked and not count:
            raise CodedError('err_repair_locked', 'The damaged file was encrypted')
    if rebuilt and rebuilt.doc:
        other = pdf_health.page_damage(rebuilt.doc)
        if not count or weight(rebuilt.doc, other) > weight(doc, damage):
            return save_rebuilt(rebuilt, other, target, notes, budget)
    if not count or len([index for index in damage if damage[index] == 'lost']) == count:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    lost = [index for index, state in damage.items() if state == 'lost']
    clear_unreadable(doc)
    signed = doc.get_sigflags() > 0
    if lost:
        pdf_health.fill_gaps(doc)
        doc.delete_pages(lost)
    tidy_streams(doc, budget)
    save(doc, target)
    notes.add('note_repair_pages', count - len(lost), total=count)
    if lost:
        notes.add('note_repair_pages_lost', len(lost), pages=page_list(index + 1 for index in lost))
    tell_partial(notes, [index + 1 - sum(gone < index for gone in lost) for index, state in damage.items() if state == 'partial'])
    if signed:
        notes.add('note_repair_signed')
    return True


def tell_partial(notes, pages):
    if pages:
        notes.add('note_repair_pages_partial', len(pages), pages=page_list(pages))


def save(doc, target):
    doc.save(target, garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    doc.close()


def save_rebuilt(rebuilt, damage, target, notes, budget):
    doc = rebuilt.doc
    lost = [index for index, state in damage.items() if state == 'lost']
    shown = doc.page_count - rebuilt.loose
    if len(lost) == doc.page_count:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered')
    if lost:
        doc.delete_pages(lost)
    tidy_streams(doc, budget)
    save(doc, target)
    kept = shown - sum(index < shown for index in lost)
    rebuilt.composed -= sum(shown - rebuilt.composed <= index < shown for index in lost)
    if rebuilt.total:
        notes.add('note_repair_pages', kept - rebuilt.composed, total=rebuilt.total)
        if rebuilt.lost or lost:
            present = [number for number in range(1, rebuilt.total + 1) if number not in rebuilt.lost]
            gone = sorted({*rebuilt.lost, *(present[index] for index in lost if index < len(present))})
            notes.add('note_repair_pages_lost', len(gone), pages=page_list(gone))
    else:
        notes.add('note_repair_pages_unknown', kept)
    notes.add('note_repair_pages_composed', rebuilt.composed)
    notes.add('note_repair_pages_unsure', rebuilt.unsure)
    notes.add('note_repair_pages_unread', rebuilt.unread)
    tell_partial(notes, [index + 1 - sum(gone < index for gone in lost) for index, state in damage.items() if state == 'partial'])
    notes.add('note_repair_pictures_end', rebuilt.loose - sum(index >= shown for index in lost))
    return True
