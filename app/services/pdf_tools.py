import contextlib
import logging
import io
import os
import re
import secrets
import zipfile
from typing import Optional, Callable, Dict, Any, List

import pymupdf

from ..utils.doc_cache import previews
from . import pdf_text
from .image import eight_bit, open_picture
from .pdf_editor import apply_ops
from .pdf_extras import Extras, keep_files, keep_labels, keep_language
from .pdf_health import fill_gaps, lost_pages
from .pdf_privacy import clear_metadata
from .pdf_sign import SignError, sign_pdf

logger = logging.getLogger(__name__)


class PdfToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


PAGE_NUMBER_POSITIONS = {
    'top-left', 'top-center', 'top-right',
    'bottom-left', 'bottom-center', 'bottom-right',
}

WATERMARK_COLORS = {
    'gray': (0.5, 0.5, 0.5),
    'black': (0.1, 0.1, 0.1),
    'red': (0.8, 0.1, 0.1),
    'blue': (0.1, 0.3, 0.8),
}

KEPT_METADATA = {'title', 'author', 'subject', 'keywords', 'creator', 'creationDate'}
RESULT_EXTENSIONS = ('.pdf', '.zip', '.png', '.jpg')

MARGINS = {'small': 18.0, 'normal': 30.0, 'large': 48.0}

LEGACY_NUMBER_FORMATS = {'n': '{n}', 'n_of_total': '{n} / {total}', 'dash': '- {n} -'}


def bookmarks_for(doc, title, offset):
    nested = [[level + 1, name, page + offset if page > 0 else -1] for level, name, page in doc.get_toc(simple=True)]
    return [[1, title, offset + 1], *nested]


def page_runs(indices):
    runs = []
    for index in indices:
        if runs and index == runs[-1][1] + 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    return runs


def moved_outline(outline, positions):
    entries, depth = [], 0
    for level, title, page in outline:
        if page - 1 in positions:
            depth = min(level, depth + 1)
            entries.append([depth, title, positions[page - 1] + 1])
    return entries


def pages_copy(doc, indices, extras):
    part = pymupdf.open()
    for start, end in page_runs(indices):
        part.insert_pdf(doc, from_page=start, to_page=end)
    positions = {}
    for position, index in enumerate(indices):
        positions.setdefault(index, position)
    outline = moved_outline(doc.get_toc(simple=True), positions)
    if outline:
        part.set_toc(outline)
    part.set_metadata({key: value for key, value in (doc.metadata or {}).items() if key in KEPT_METADATA and value})
    keep_language(part, [extras])
    keep_labels(part, [extras], [(0, index) for index in indices])
    return part


def image_with_mask(doc, data, mask_xref):
    try:
        with open_picture(io.BytesIO(data['image'])) as image, open_picture(io.BytesIO(doc.extract_image(mask_xref)['image'])) as mask:
            result = eight_bit(image).convert('RGB')
            result.putalpha(mask.convert('L').resize(image.size))
    except (KeyError, OSError, RuntimeError, ValueError):
        return data
    buffer = io.BytesIO()
    result.save(buffer, 'PNG')
    return {**data, 'image': buffer.getvalue(), 'ext': 'png'}


def parse_page_ranges(spec: str, page_count: int) -> List[List[int]]:
    ranges = []
    for part in re.split(r'[,;]', spec or ''):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r'(\d*)\s*-\s*(\d*)', part)
        if match:
            start = int(match.group(1)) if match.group(1) else 1
            end = int(match.group(2)) if match.group(2) else page_count
        elif part.isdigit():
            start = end = int(part)
        else:
            raise PdfToolError('err_pdf_ranges', f"Invalid page range: {part}")
        if start < 1 or end > page_count or start > end:
            raise PdfToolError('err_pdf_ranges', f"Page range out of bounds: {part}")
        ranges.append(list(range(start - 1, end)))
    if not ranges:
        raise PdfToolError('err_pdf_ranges', "No page ranges given")
    return ranges


def selected_pages(spec: Optional[str], page_count: int) -> List[int]:
    if not spec or not str(spec).strip():
        return list(range(page_count))
    seen = set()
    result = []
    for group in parse_page_ranges(str(spec), page_count):
        for i in group:
            if i not in seen:
                seen.add(i)
                result.append(i)
    return sorted(result)


def safe_name(text: str, fallback: str) -> str:
    cleaned = re.sub(r'[^\w\- ]+', ' ', text or '', flags=re.UNICODE)
    cleaned = re.sub(r'[\s_]+', '_', cleaned).strip('_-')
    return cleaned[:60].rstrip('_-') or fallback


class PdfTools:
    def __init__(self, progress_callback: Optional[Callable[[int], None]] = None):
        self.progress_callback = progress_callback
        self.cancelled = False
        self.info_result = None
        self.notes = []
        self.helper = None

    def note(self, code: str, count: int = 1):
        if count > 0:
            self.notes.append({'code': code, 'count': count})

    def cancel(self):
        self.cancelled = True
        if self.helper:
            self.helper.cancel()

    def report_progress(self, progress: float):
        if self.cancelled:
            raise PdfToolError('err_cancelled', "Cancelled")
        if self.progress_callback:
            self.progress_callback(min(100, max(0, int(progress))))

    @staticmethod
    def _opened(path: str) -> pymupdf.Document:
        try:
            doc = pymupdf.open(path)
        except Exception:
            raise PdfToolError('err_pdf_damaged', "The PDF could not be opened")
        if not doc.is_pdf:
            doc.close()
            raise PdfToolError('err_pdf_not_pdf', "This file is not a PDF")
        if not doc.needs_pass:
            PdfTools._require_pages(doc)
        return doc

    @staticmethod
    def _require_pages(doc: pymupdf.Document):
        try:
            pages = doc.page_count
        except Exception:
            pages = 0
        if not pages:
            doc.close()
            raise PdfToolError('err_pdf_damaged', "The PDF has no readable pages")

    def _source(self, path: str) -> pymupdf.Document:
        doc = self.open(path)
        self._note_damage(doc)
        return doc

    def _note_damage(self, doc: pymupdf.Document):
        lost = lost_pages(doc)
        if lost:
            fill_gaps(doc)
        known = next((note for note in self.notes if note['code'] == 'note_pdf_damaged'), None)
        if known:
            known['count'] += lost
        else:
            self.note('note_pdf_damaged', lost)

    @staticmethod
    def open(path: str, password: Optional[str] = None) -> pymupdf.Document:
        doc = PdfTools._opened(path)
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                doc.close()
                if password:
                    raise PdfToolError('err_pdf_wrong_password', "Wrong password")
                raise PdfToolError('err_pdf_password', "PDF is password protected")
            PdfTools._require_pages(doc)
        return doc

    @staticmethod
    def save(doc: pymupdf.Document, out_path: str, thorough: bool = False, **kwargs):
        doc.save(out_path, garbage=3 if thorough else 2, deflate=True, use_objstms=1, **kwargs)

    @staticmethod
    def info(path: str) -> Dict[str, Any]:
        with PdfTools._opened(path) as doc:
            info = {
                'pages': doc.page_count,
                'encrypted': bool(doc.needs_pass),
                'restricted': bool(doc.is_encrypted) and not doc.needs_pass,
                'size': os.path.getsize(path),
            }
            if doc.needs_pass:
                return info
            meta = doc.metadata or {}
            needed = pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY | pymupdf.PDF_PERM_MODIFY
            info['restricted'] = bool(meta.get('encryption')) or (doc.permissions & needed) != needed
            info['metadata'] = {key: meta.get(key) or '' for key in ('title', 'author', 'subject', 'keywords')}
            info['has_forms'] = bool(doc.is_form_pdf)
            info['lost_pages'] = lost_pages(doc)
            try:
                info['signed'] = doc.get_sigflags() > 0
            except Exception:
                info['signed'] = False
            info['bookmarks'] = sum(1 for level, *_ in doc.get_toc(simple=True) if level == 1)
            sample = range(min(doc.page_count, 30))
            text_pages = sum(1 for i in sample if doc[i].get_text().strip())
            info['text_ratio'] = round(text_pages / max(1, len(sample)), 2)
            if doc.page_count:
                rect = doc[0].rect
                info['page_width'] = round(rect.width, 1)
                info['page_height'] = round(rect.height, 1)
            return info

    @staticmethod
    def render_page(path: str, index: int, width: int = 200) -> bytes:
        with previews.lock:
            doc = previews.get(path, PdfTools.open)
            if index < 0 or index >= doc.page_count:
                raise PdfToolError('err_pdf_ranges', "Page out of range")
            page = doc[index]
            zoom = max(0.05, min(4.0, width / max(1.0, page.rect.width)))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            return pix.tobytes(output='jpeg', jpg_quality=82)

    def run(self, tool: str, input_paths: List[str], out_base: str, options: Dict[str, Any]) -> str:
        handler = getattr(self, f'tool_{tool}', None)
        if not handler:
            raise PdfToolError('err_generic', f"Unknown tool: {tool}")
        self.report_progress(5)
        existing = {extension for extension in RESULT_EXTENSIONS if os.path.exists(out_base + extension)}
        try:
            result = handler(input_paths, out_base, options or {})
            self.report_progress(100)
        except BaseException:
            for extension in set(RESULT_EXTENSIONS) - existing:
                with contextlib.suppress(OSError):
                    os.remove(out_base + extension)
            raise
        return result

    def tool_organize(self, paths, out_base, options):
        pages = options.get('pages') or []
        if not pages:
            raise PdfToolError('err_pdf_no_pages', "At least one page must remain")
        docs = [self._source(p) for p in paths]
        try:
            main = docs[0]
            counts = [doc.page_count for doc in docs]
            chosen = [None if item.get('blank') else self._page_of(item, counts) for item in pages]
            outlines = [doc.get_toc(simple=True) for doc in docs]
            extras = [Extras(doc) for doc in docs]
            offsets = [0]
            for doc in docs[1:]:
                offsets.append(main.page_count)
                main.insert_pdf(doc)
                self.report_progress(5 + len(offsets) / len(docs) * 30)
            order = []
            last_rect = main[0].rect if main.page_count else pymupdf.paper_rect('a4')
            for item, place in zip(pages, chosen):
                if place is None:
                    main.new_page(width=last_rect.width, height=last_rect.height)
                    order.append(main.page_count - 1)
                    continue
                order.append(offsets[place[0]] + place[1])
                last_rect = main[order[-1]].rect
                if int(item.get('rotate', 0)) % 180:
                    last_rect = pymupdf.Rect(0, 0, last_rect.height, last_rect.width)
            main.select(order)
            for found in extras:
                keep_files(main, found)
            keep_language(main, extras)
            keep_labels(main, extras, chosen)
            for page, item in zip(main, pages):
                rotate = 0 if item.get('blank') else int(item.get('rotate', 0)) % 360
                if rotate:
                    page.set_rotation((page.rotation + rotate) % 360)
            self.report_progress(80)
            if any(outlines[1:]):
                main.set_toc(self._joined_outline(outlines, chosen))
            out_path = out_base + '.pdf'
            self.save(main, out_path)
            return out_path
        finally:
            for doc in docs:
                doc.close()

    @staticmethod
    def _page_of(item, counts):
        source, index = int(item.get('src', 0)), int(item.get('index', -1))
        if not 0 <= source < len(counts):
            raise PdfToolError('err_pdf_ranges', "Unknown source document")
        if not 0 <= index < counts[source]:
            raise PdfToolError('err_pdf_ranges', "Page out of range")
        return source, index

    @staticmethod
    def _joined_outline(outlines, chosen):
        joined = []
        for source, outline in enumerate(outlines):
            positions = {}
            for position, place in enumerate(chosen):
                if place and place[0] == source:
                    positions.setdefault(place[1], position)
            entries = moved_outline(outline, positions)
            starts = [number for number, entry in enumerate(entries) if entry[0] == 1] + [len(entries)]
            joined += [entries[start:end] for start, end in zip(starts, starts[1:])]
        return [entry for group in sorted(joined, key=lambda group: group[0][2]) for entry in group]

    def tool_split(self, paths, out_base, options):
        mode = options.get('mode', 'every')
        name = os.path.basename(out_base)
        with self._source(paths[0]) as doc:
            labels, extras = None, Extras(doc)
            if mode == 'every':
                groups = [[i] for i in range(doc.page_count)]
            elif mode == 'every_n':
                n = int(options.get('n') or 0)
                if n < 1:
                    raise PdfToolError('err_pdf_split_n', "Invalid page count")
                groups = [list(range(i, min(i + n, doc.page_count))) for i in range(0, doc.page_count, n)]
            elif mode == 'chapters':
                from .pdf_chapters import groups_from_starts
                parts = groups_from_starts(options.get('chapters'), doc.page_count)
                groups = [list(range(part['start'], part['end'] + 1)) for part in parts]
                labels = [safe_name(part['title'], f"{part['start'] + 1}-{part['end'] + 1}") for part in parts]
            elif mode == 'bookmarks':
                toc = [(page - 1, title) for level, title, page in doc.get_toc(simple=True) if level == 1 and page > 0]
                if not toc:
                    raise PdfToolError('err_pdf_no_bookmarks', "This PDF has no bookmarks")
                starts = sorted({p for p, _ in toc})
                titles = {}
                for p, title in toc:
                    titles.setdefault(p, title)
                if starts[0] != 0:
                    starts.insert(0, 0)
                groups = [list(range(s, (starts[i + 1] if i + 1 < len(starts) else doc.page_count))) for i, s in enumerate(starts)]
                labels = [safe_name(titles.get(g[0], ''), f"{g[0] + 1}-{g[-1] + 1}") for g in groups]
            else:
                groups = parse_page_ranges(options.get('ranges', ''), doc.page_count)
                if mode == 'extract':
                    groups = [[i for group in groups for i in group]]

            if len(groups) == 1:
                out_path = out_base + '.pdf'
                with pages_copy(doc, groups[0], extras) as part:
                    if set(groups[0]) == set(range(doc.page_count)):
                        keep_files(part, extras)
                    else:
                        self.note('note_pdf_attachments_left', len(extras.files))
                    self.save(part, out_path)
                return out_path

            out_path = out_base + '.zip'
            used = set()
            with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for n, group in enumerate(groups, start=1):
                    with pages_copy(doc, group, extras) as part:
                        label = labels[n - 1] if labels else (f"{group[0] + 1}" if len(group) == 1 else f"{group[0] + 1}-{group[-1] + 1}")
                        filename = f"{name}_{n:02d}_{label}.pdf" if labels else f"{name}_{label}.pdf"
                        while filename in used:
                            filename = filename.replace('.pdf', '_.pdf')
                        used.add(filename)
                        zf.writestr(filename, part.tobytes(garbage=2, deflate=True, use_objstms=1))
                    self.report_progress(5 + n / len(groups) * 90)
                for filename, data in extras.contents():
                    zf.writestr(f'attachments/{filename}', data)
                self.note('note_pdf_attachments_zip', len(extras.files))
        return out_path

    def tool_merge(self, paths, out_base, options):
        names = options.get('names') or []
        if len(paths) < 2:
            raise PdfToolError('err_pdf_merge_count', "At least two PDFs are needed")
        with pymupdf.open() as merged:
            toc, extras, places = [], [], []
            for n, path in enumerate(paths):
                with self._source(path) as doc:
                    start = merged.page_count
                    merged.insert_pdf(doc)
                    title = names[n] if n < len(names) and names[n] else os.path.basename(path)
                    toc += bookmarks_for(doc, os.path.splitext(title)[0], start)
                    extras.append(Extras(doc))
                    places += [(n, index) for index in range(doc.page_count)]
                    keep_files(merged, extras[-1])
                    extras[-1].files, extras[-1].related = [], []
                self.report_progress(5 + (n + 1) / len(paths) * 85)
            try:
                merged.set_toc(toc)
            except (RuntimeError, ValueError):
                merged.set_toc([entry for entry in toc if entry[0] == 1])
            keep_language(merged, extras)
            keep_labels(merged, extras, places)
            out_path = out_base + '.pdf'
            self.save(merged, out_path)
        return out_path

    def tool_compress(self, paths, out_base, options):
        from .compressor import PdfCompressor
        compressor = self.helper = PdfCompressor(lambda p: self.report_progress(5 + p * 0.9))
        mode = options.get('mode', 'balanced')
        if mode not in PdfCompressor.PRESETS and mode != 'target':
            mode = 'balanced'
        try:
            target_mb = float(options.get('target_mb') or 0)
        except (TypeError, ValueError):
            target_mb = 0
        if mode == 'target' and target_mb <= 0:
            raise PdfToolError('err_pdf_target_size', "Target size must be greater than 0")
        out_path = out_base + '.pdf'
        done = compressor.compress(paths[0], out_path, target_mb, {
            'mode': mode,
            'grayscale': bool(options.get('grayscale')),
            'strip_metadata': bool(options.get('strip_metadata')),
        })
        if not done:
            raise PdfToolError('err_cancelled', "Cancelled")
        self.info_result = compressor.info
        self.notes += compressor.notes
        return out_path

    def tool_protect(self, paths, out_base, options):
        password = options.get('password') or ''
        if len(password) < 4:
            raise PdfToolError('err_pdf_password_short', "Password must have at least 4 characters")
        require_open = options.get('require_open', True) is not False
        allow_print = options.get('allow_print', True) is not False
        allow_copy = options.get('allow_copy', True) is not False
        allow_edit = options.get('allow_edit', True) is not False
        if not require_open and allow_print and allow_copy and allow_edit:
            raise PdfToolError('err_pdf_protect_nothing', "Nothing to protect")
        permissions = pymupdf.PDF_PERM_ACCESSIBILITY
        if allow_print:
            permissions |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
        if allow_copy:
            permissions |= pymupdf.PDF_PERM_COPY
        if allow_edit:
            permissions |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
        with self._source(paths[0]) as doc:
            out_path = out_base + '.pdf'
            self.save(doc, out_path, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                      owner_pw=secrets.token_urlsafe(24) if require_open else password, user_pw=password if require_open else '',
                      permissions=permissions)
        return out_path

    def tool_unlock(self, paths, out_base, options):
        password = options.get('password') or ''
        with self._opened(paths[0]) as doc:
            if doc.needs_pass and not doc.authenticate(password):
                raise PdfToolError('err_pdf_wrong_password', "Wrong password")
            self._require_pages(doc)
            self._note_damage(doc)
            out_path = out_base + '.pdf'
            self.save(doc, out_path, encryption=pymupdf.PDF_ENCRYPT_NONE)
        return out_path

    @staticmethod
    def _visual_to_page(page: pymupdf.Page, point: pymupdf.Point) -> pymupdf.Point:
        return point * page.derotation_matrix

    @staticmethod
    def _load_watermark_image(path: str, opacity: float) -> pymupdf.Pixmap:
        try:
            pix = pymupdf.Pixmap(path)
        except Exception:
            raise PdfToolError('err_pdf_watermark_image', "The watermark image could not be read")
        if pix.colorspace and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        longest = max(pix.width, pix.height)
        if longest > 1600:
            shrink = 0
            while longest >> shrink > 1600:
                shrink += 1
            pix.shrink(shrink)
        if not pix.alpha:
            pix = pymupdf.Pixmap(pix, 1)
        alpha = pix.samples_mv[pix.n - 1::pix.n]
        pix.set_alpha(bytes(int(a * opacity) for a in alpha))
        return pix

    def tool_watermark(self, paths, out_base, options):
        kind = 'image' if options.get('kind') == 'image' else 'text'
        text = (options.get('text') or '').strip()
        if kind == 'text' and not text:
            raise PdfToolError('err_pdf_watermark_empty', "Watermark text is empty")
        image_path = options.get('image_path')
        if kind == 'image' and not image_path:
            raise PdfToolError('err_pdf_watermark_image', "No watermark image")
        opacity = min(1.0, max(0.05, float(options.get('opacity', 0.2))))
        size_ratio = min(0.3, max(0.02, float(options.get('size', 0.08))))
        position = options.get('position', 'center')
        if position not in ('center', 'top', 'bottom'):
            position = 'center'
        diagonal = bool(options.get('diagonal', True)) and position == 'center'
        overlay = not bool(options.get('behind'))
        color = WATERMARK_COLORS.get(options.get('color'), WATERMARK_COLORS['gray'])
        font = pymupdf.Font('helv')
        image = self._load_watermark_image(image_path, opacity) if kind == 'image' else None

        with self._source(paths[0]) as doc:
            targets = selected_pages(options.get('pages'), doc.page_count)
            for n, index in enumerate(targets):
                page = doc[index]
                visual = page.rect
                if kind == 'image':
                    width = visual.width * min(0.95, size_ratio * 5)
                    height = width * image.height / max(1, image.width)
                    x0 = (visual.width - width) / 2
                    if position == 'top':
                        y0 = visual.height * 0.05
                    elif position == 'bottom':
                        y0 = visual.height * 0.95 - height
                    else:
                        y0 = (visual.height - height) / 2
                    target = pymupdf.Rect(x0, y0, x0 + width, y0 + height) * page.derotation_matrix
                    page.insert_image(target, pixmap=image, overlay=overlay, rotate=page.rotation)
                else:
                    fontsize = max(8.0, min(visual.width, visual.height) * size_ratio)
                    text_width = font.text_length(text, fontsize=fontsize)
                    max_width = (visual.width * 0.85) / (0.75 if diagonal else 1.0)
                    if text_width > max_width:
                        fontsize *= max_width / text_width
                        text_width = font.text_length(text, fontsize=fontsize)
                    if position == 'top':
                        center_y = visual.height * 0.06 + fontsize * 0.5
                    elif position == 'bottom':
                        center_y = visual.height * 0.94 - fontsize * 0.5
                    else:
                        center_y = visual.height / 2
                    pivot = self._visual_to_page(page, pymupdf.Point(visual.width / 2, center_y))
                    origin = pymupdf.Point(pivot.x - text_width / 2, pivot.y + fontsize * 0.35)
                    writer = pymupdf.TextWriter(page.rect)
                    writer.append(origin, text, font=font, fontsize=fontsize)
                    angle = ((45 if diagonal else 0) + page.rotation) % 360
                    morph = (pivot, pymupdf.Matrix(angle)) if angle else None
                    pdf_text.write(writer, page, font, color=color, opacity=opacity, morph=morph, overlay=overlay)
                self.report_progress(5 + (n + 1) / len(targets) * 90)
            out_path = out_base + '.pdf'
            self.save(doc, out_path)
        return out_path

    def tool_page_numbers(self, paths, out_base, options):
        position = options.get('position', 'bottom-center')
        if position not in PAGE_NUMBER_POSITIONS:
            position = 'bottom-center'
        template = str(options.get('template') or LEGACY_NUMBER_FORMATS.get(options.get('format'), '{n}'))[:80]
        if '{n}' not in template:
            raise PdfToolError('err_pdf_numbers_template', "The template must contain {n}")
        start = int(options.get('start', 1) or 0)
        digits = min(12, max(0, int(options.get('digits', 0) or 0)))
        fontsize = min(36.0, max(6.0, float(options.get('font_size', 11))))
        margin = MARGINS.get(options.get('margin'), MARGINS['normal'])
        font = pymupdf.Font('helv')
        with self._source(paths[0]) as doc:
            spec = options.get('pages')
            if not spec and options.get('skip_first') and doc.page_count > 1:
                spec = '2-'
            targets = selected_pages(spec, doc.page_count)
            total = start + len(targets) - 1

            def number(value):
                return str(value).zfill(digits) if digits else str(value)

            for n, index in enumerate(targets):
                page = doc[index]
                label = template.replace('{total}', number(total)).replace('{n}', number(start + n))
                visual = page.rect
                width = font.text_length(label, fontsize=fontsize)
                vertical, horizontal = position.split('-')
                y = margin + fontsize * 0.8 if vertical == 'top' else visual.height - margin
                if horizontal == 'left':
                    x = margin
                elif horizontal == 'right':
                    x = visual.width - margin - width
                else:
                    x = (visual.width - width) / 2
                origin = self._visual_to_page(page, pymupdf.Point(x, y))
                writer = pymupdf.TextWriter(page.rect)
                writer.append(origin, label, font=font, fontsize=fontsize)
                morph = (origin, pymupdf.Matrix(page.rotation)) if page.rotation else None
                pdf_text.write(writer, page, font, color=(0.2, 0.2, 0.2), morph=morph)
                self.report_progress(5 + (n + 1) / len(targets) * 90)
            out_path = out_base + '.pdf'
            self.save(doc, out_path)
        return out_path

    def tool_edit(self, paths, out_base, options):
        out_path = out_base + '.pdf'
        certificate = options.get('certificate')
        with self._source(paths[0]) as doc:
            self.report_progress(20)
            info = apply_ops(doc, options.get('ops') or [], lambda done, total: self.report_progress(20 + done / total * 50))
            for code, count in info['cleaned'].items():
                self.note(f'note_redact_{code}', count)
            self.report_progress(70)
            if info['fonts_added']:
                try:
                    doc.subset_fonts()
                except Exception:
                    logger.debug('Font subsetting failed', exc_info=True)
            self.report_progress(85)
            self.save(doc, out_path, thorough=True)
            self.report_progress(90 if certificate else 95)
        if certificate and not info['signature']:
            os.remove(out_path)
            raise PdfToolError('err_cert_no_field', 'The digital signature box is no longer in the document')
        if certificate:
            unsigned = out_base + '_unsigned.pdf'
            os.replace(out_path, unsigned)
            try:
                sign_pdf(unsigned, out_path, certificate, info['signature'])
            except Exception as e:
                if os.path.exists(out_path):
                    os.remove(out_path)
                raise PdfToolError(e.code if isinstance(e, SignError) else 'err_cert_sign', str(e)) from e
            finally:
                if os.path.exists(unsigned):
                    os.remove(unsigned)
            self.report_progress(97)
        return out_path

    def tool_metadata(self, paths, out_base, options):
        with self._source(paths[0]) as doc:
            if options.get('strip'):
                clear_metadata(doc)
            else:
                meta = dict(doc.metadata or {})
                for key in ('title', 'author', 'subject', 'keywords'):
                    if key in options:
                        meta[key] = str(options.get(key) or '')
                doc.set_metadata(meta)
                doc.del_xml_metadata()
            out_path = out_base + '.pdf'
            self.save(doc, out_path, thorough=True)
        return out_path

    def tool_extract_images(self, paths, out_base, options):
        min_side = int(options.get('min_side', 32))
        out_path = out_base + '.zip'
        count = 0
        seen = set()
        with self._source(paths[0]) as doc, zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for n, page in enumerate(doc):
                for img in page.get_images(full=True):
                    xref = img[0]
                    if xref in seen:
                        continue
                    seen.add(xref)
                    try:
                        data = doc.extract_image(xref)
                    except Exception:
                        continue
                    if not data or min(data.get('width', 0), data.get('height', 0)) < min_side:
                        continue
                    if img[1]:
                        data = image_with_mask(doc, data, img[1])
                    count += 1
                    zf.writestr(f"image_{count:03d}_page{n + 1}.{data.get('ext', 'png')}", data['image'])
                self.report_progress(5 + (n + 1) / doc.page_count * 90)
        if not count:
            os.remove(out_path)
            raise PdfToolError('err_pdf_no_images', "No images found in this PDF")
        return out_path

    def tool_to_images(self, paths, out_base, options):
        dpi = min(300, max(50, int(options.get('dpi', 150))))
        fmt = 'jpg' if options.get('format') == 'jpg' else 'png'
        name = os.path.basename(out_base)
        with self._source(paths[0]) as doc:
            targets = selected_pages(options.get('pages'), doc.page_count)

            def render(page):
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                return pix.tobytes(output='jpeg', jpg_quality=90) if fmt == 'jpg' else pix.tobytes(output='png')

            if len(targets) == 1:
                out_path = f"{out_base}.{fmt}"
                with open(out_path, 'wb') as f:
                    f.write(render(doc[targets[0]]))
                return out_path

            out_path = out_base + '.zip'
            with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_STORED) as zf:
                for n, index in enumerate(targets):
                    zf.writestr(f"{name}_{index + 1:03d}.{fmt}", render(doc[index]))
                    self.report_progress(5 + (n + 1) / len(targets) * 90)
        return out_path
