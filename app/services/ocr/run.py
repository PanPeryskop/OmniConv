import json
import os
import tempfile
import zipfile
from dataclasses import dataclass, field

import numpy
import pymupdf

from ...utils.exceptions import OCRError
from .. import reviews
from ..pages import Block, Document, DocumentStore, Page, Span
from ..pages.scans import gather, pack, save_page
from . import build, doubts, latex, second
from .build import UNREAD
from .decimals import FEWEST_POINTS, NUMBER
from .models import page_models
from .order import reading_order
from .service import BUILT_FORMATS, OCRService

KIND = 'ocr'
VERSION = 4
LABEL = 60
READING = 0.9
TYPESET = 0.02
SHARP_ZOOM = 300 / 72
PAGE = {'en': 'Page {}', 'pl': 'Strona {}', 'de': 'Seite {}', 'es': 'Página {}'}


@dataclass
class Sheet:
    page: Page
    found: list
    lines: list = field(default_factory=list)

    @property
    def number(self):
        return self.page.number

    @property
    def spans(self):
        return {span.doubt: span for _, span, _, _ in places_of(self.page) if span.doubt}


def places_of(page):
    for block in page.blocks:
        for held, inner in [(cell, inner) for cell in block.cells for inner in cell.blocks] or [(None, block)]:
            for number, span in enumerate(inner.spans):
                yield inner, span, number, (block, held)


def recognize(item, target, settings, context):
    service, made = context.hold(OCRService()), context.product(item, target)
    if target == 'xlsx':
        settings = {**settings, 'ocr_engine': 'rapid', 'use_llm': False}
        if not page_models.reads_tables():
            raise OCRError('The models that read tables are missing', code='err_ocr_tables_missing')
    engine, correct = service._resolve_engine(settings)
    if engine != 'rapid' or correct or target not in (*BUILT_FORMATS, 'pdf'):
        service._progress_callback = lambda percent: context.report(percent / 100)
        found = service.convert(item.path, made.path, target, settings)
        context.check()
        if not found:
            raise OCRError('No text was recognized', code='err_ocr_no_text')
    else:
        with service._readable_input(item.path) as source:
            service.note_damage(source)
            (searchable if target == 'pdf' else document)(item, source, made.path, target, settings, context, service)
    context.notes += service.notes
    context.info = service.info
    return made


def in_scope(context, name, work):
    before, context.scope = context.scope, f'{context.scope}/{name}'
    try:
        with context.part(0, READING):
            return work()
    finally:
        context.scope = before


def page_total(source):
    if not source.lower().endswith('.pdf'):
        return 1
    with pymupdf.open(source) as pages:
        return pages.page_count


def read_pages(source, context, service, numbers=None):
    made, ready = [], page_models.ready()
    numbers = range(page_total(source)) if numbers is None else numbers
    total = len(numbers)
    try:
        for index in numbers:
            def work(target, index=index):
                with tempfile.TemporaryDirectory(prefix='ocr_page_', ignore_cleanup_errors=True) as temporary, tempfile.TemporaryDirectory(prefix='ocr_made_', ignore_cleanup_errors=True) as folder:
                    found = next(service._read_pages(source, temporary, {index}), None)
                    context.check()
                    frame, items = found[2:]
                    store = DocumentStore(folder)
                    save_page(store, service._built_page(index, frame, items, store, side=service.rapid_side, read=service.piece_reader(), drawn=True), frame, source)
                    pack(folder, target)
            made.append((index, context.unit(['ocr', VERSION, index, ready, service.rapid_quality, service.rapid_script], work, of=total, file='page.zip')))
            context.report(len(made) / total)
    finally:
        page_models.release()
    return made


def document(item, source, path, target, settings, context, service):
    made = in_scope(context, 'pages', lambda: read_pages(source, context, service))
    folder = tempfile.mkdtemp(dir=context.folder)
    found, store, view, _ = gather(source, made, folder)
    build.heading_levels(found)
    service.info = {'engine': 'rapid', 'correction': False, 'pages': len(found.pages), 'quality': service.rapid_quality, 'script': service.rapid_script}
    if not any(block.text.strip() for _, block in found.blocks()):
        raise OCRError('No text was recognized', code='err_ocr_no_text')
    service.note('note_ocr_poor', doubts.poor_pages(found))
    with context.part(READING, TYPESET):
        latex.typeset(found, store, context)
    service.write_built(found, store, path, target, settings)
    sheets = [Sheet(page, doubts.find_doubts(page)) for page in found.pages]
    if target in ('docx', 'html'):
        for sheet in sheets:
            leave_shown(sheet)
    if target == 'xlsx':
        for sheet in sheets:
            tables = {block.id for block in sheet.page.blocks if block.cells}
            sheet.found = [doubt for doubt in sheet.found if doubt.block in tables]
    if not questions(sheets, view, context):
        return
    store.save(found)
    packed = context.target('document.zip')
    with zipfile.ZipFile(packed, 'w', zipfile.ZIP_STORED) as package:
        for name in [store.folder / 'document.json', *(store.folder / 'pictures').glob('*')]:
            package.write(name, name.relative_to(store.folder).as_posix())
    ask_the_user(item, sheets, target, settings, context, {'document': (packed, 'document.zip'), 'view': (view, f'{item.base}.pdf')})


def leave_shown(sheet):
    shown = {span.doubt for block, span, _, _ in places_of(sheet.page) if span.doubt and span.outline and (span.picture or block.picture)}
    sheet.found = [doubt for doubt in sheet.found if doubt.id not in shown]
    for _, span, _, _ in places_of(sheet.page):
        span.doubt = '' if span.doubt in shown else span.doubt


def questions(sheets, view, context):
    with context.part(READING, 1 - READING):
        second.read_again(sheets, view, context)
    return any(sheet.found for sheet in sheets)


def read_lines(pages, picture, settings, context, service):
    sheets, skipped, wanted = [], 0, []
    for page in pages:
        if not settings.get('ocr_force') and page.get_text().strip():
            skipped += 1
        else:
            wanted.append(page.number)
    for done, index in enumerate(wanted, 1):
        def work(index=index):
            page = pages[index]
            with tempfile.TemporaryDirectory(prefix='ocr_page_', ignore_cleanup_errors=True) as folder:
                found = service._ocr_pdf_page(page, 'rapid', 'txt', settings, os.path.join(folder, 'page.png'), source=picture)
            context.check()
            if not found.layout:
                return []
            shown = found.layout[1] * page.rotation_matrix
            return [
                [text, score, list(pymupdf.Rect(box) * shown), [*start, *end], height]
                for (_, score, box), (text, start, end, height) in zip(reading_order(found.layout[0]), found.lines, strict=True)
            ]
        lines = context.unit(['lines', VERSION, index, service.rapid_quality, service.rapid_script], work, of=len(wanted))
        size = pages[index].rect
        made = Page(index + 1, size.width, size.height, blocks=[
            Block(f'l{number}', box=tuple(box), spans=[Span(text, box=tuple(box), score=score)]) for number, (text, score, box, _, _) in enumerate(lines)
        ])
        mend_lines(made, pages[index])
        sheets.append(Sheet(made, [], lines))
        context.report(done / len(wanted))
    return sheets, skipped


def own_zoom(page):
    scans = [image for image in page.get_image_info() if abs(pymupdf.Rect(image['bbox']) & page.rect) > abs(page.rect) / 2]
    return min(SHARP_ZOOM, max(max(image['width'], image['height']) / max(pymupdf.Rect(image['bbox']).br - pymupdf.Rect(image['bbox']).tl) for image in scans)) if scans else SHARP_ZOOM


def mend_lines(made, page):
    if sum(bool(NUMBER.fullmatch(block.text)) and '.' in block.text for block in made.blocks) < FEWEST_POINTS:
        return doubts.mended(made)
    zoom = own_zoom(page)
    found = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    picture = numpy.frombuffer(found.samples, numpy.uint8).reshape(found.height, found.stride)[:, :found.width]
    return doubts.mended(made, picture, lambda box: tuple(value * zoom for value in box))


def searchable(item, source, path, _target, settings, context, service):
    folder = tempfile.mkdtemp(dir=context.folder)
    pages, picture = service._open_for_text(source, folder)
    with pages:
        sheets, skipped = in_scope(context, 'pages', lambda: read_lines(pages, picture, settings, context, service))
    base = os.path.join(folder, 'picture.pdf') if picture else source
    for sheet in sheets:
        sheet.found = doubts.find_doubts(sheet.page)
    service.note('note_ocr_poor', doubts.poor_pages(Document([sheet.page for sheet in sheets])))
    kept = [{'index': sheet.number - 1, 'lines': [[block.text, *line[3:]] for block, line in zip(sheet.page.blocks, sheet.lines, strict=True)]} for sheet in sheets]
    write_layer(base, kept, path)
    service.info = {'engine': 'rapid', 'pages_ocr': len(sheets), 'pages_skipped': skipped, 'quality': service.rapid_quality, 'script': service.rapid_script}
    if not questions(sheets, base, context):
        return
    for sheet, about in zip(sheets, kept):
        about['places'] = {span.doubt: number for number, block in enumerate(sheet.page.blocks) for span in block.spans if span.doubt}
    lines = context.target('lines.json')
    with open(lines, 'w', encoding='utf-8') as handle:
        json.dump(kept, handle, ensure_ascii=False)
    ask_the_user(item, sheets, 'pdf', settings, context, {'lines': (lines, 'lines.json'), 'view': (base, f'{item.base}.pdf')})


def write_layer(base, sheets, path, marked=()):
    font = pymupdf.Font('helv')
    with pymupdf.open(base) as pages:
        for sheet in sheets:
            OCRService._place_lines(pages[sheet['index']], [(text, pymupdf.Point(ends[:2]), pymupdf.Point(ends[2:]), height) for text, ends, height in sheet['lines'] if text], font)
        for number, box in marked:
            page = pages[number - 1]
            page.add_highlight_annot(pymupdf.Rect(box) * page.derotation_matrix)
        pages.save(path, garbage=3, deflate=True)


def shortened(text):
    words = ' '.join(text.split())
    return f'{words[:LABEL]}{"…" if len(words) > LABEL else ""}'


def label_of(block, cell):
    if not cell:
        return shortened(block.text)
    head = next((other.text for other in block.cells if other.header and other.column == cell.column and other.row != cell.row), '')
    start = next((other.text for other in block.cells if other.row == cell.row and other.column < cell.column and other.text.strip()), '')
    return ' · '.join(filter(None, (shortened(start), shortened(head)))) or shortened(cell.text)


def items_of(sheets, language):
    items = []
    for sheet in sheets:
        places = {span.doubt: owner for _, span, _, owner in places_of(sheet.page) if span.doubt}
        for doubt in sheet.found:
            span, value = sheet.spans[doubt.id], next((choice.text for choice in doubt.choices if choice.source == 'ocr'), '')
            choices = [{'text': choice.text, 'source': choice.source} for choice in doubt.choices]
            items.append({
                'id': doubt.id, 'kind': 'text', 'group': PAGE.get(language, PAGE['en']).format(sheet.number), 'label': label_of(*places[doubt.id]), 'value': value, 'before': None,
                'choices': choices if len(choices) > 1 or not value else [], 'unsure': True, 'reason': doubt.reason,
                'place': {'file': 'view', 'page': sheet.number, 'box': span.box, 'size': (sheet.page.width, sheet.page.height)},
            })
    return items


def ask_the_user(item, sheets, target, settings, context, files):
    context.review(KIND, item.stem, items_of(sheets, context.language), files, {'target': target, 'stem': item.base, 'theme': settings.get('ocr_theme', '')})


def answers_of(review):
    found = {}
    for item in review.items:
        answer = item['value'] if item['state'] == 'rejected' else review.final(item)
        if answer.strip() and answer != item['value']:
            found[item['id']] = ' '.join(answer.split())
    return found


def corrected(block, span, number, answer):
    marker = block.marker if block.kind == 'list_item' and not number else ''
    if marker and answer.startswith(marker):
        answer = answer[len(marker):].lstrip()
    if span.readings and span.readings[0].text.rstrip().endswith('-') and not span.text.rstrip().endswith('-'):
        answer = answer.removesuffix('-')
    return answer + span.text[len(span.text.rstrip()):]


def apply(review, folder):
    target, answers, waiting = review.data['target'], answers_of(review), {item['id']: item['place'] for item in review.unchecked()}
    name = f'{review.data["stem"]}.{target}'
    path = os.path.join(folder, name)
    if target == 'pdf':
        with open(review.files['lines']['path'], encoding='utf-8') as handle:
            sheets = json.load(handle)
        for sheet in sheets:
            for doubt, number in sheet['places'].items():
                if doubt in answers:
                    sheet['lines'][number][0] = answers[doubt]
        write_layer(review.files['view']['path'], sheets, path, [(place['page'], place['box']) for place in waiting.values()])
        return path, name
    with tempfile.TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as place:
        with zipfile.ZipFile(review.files['document']['path']) as package:
            package.extractall(place)
        store = DocumentStore(place)
        found: Document = store.load()
        for page in found.pages:
            for block, span, number, _ in places_of(page):
                if span.doubt in answers:
                    span.text = corrected(block, span, number, answers[span.doubt])
                if span.doubt not in waiting:
                    span.doubt = ''
                elif target in ('html', 'md', 'txt') and UNREAD not in span.text:
                    end = len(span.text.rstrip())
                    span.text = f'{span.text[:end]} {UNREAD}{span.text[end:]}'
        OCRService().write_built(found, store, path, target, {'ocr_theme': review.data['theme']})
    return path, name


reviews.register(KIND, apply, 'ocr')
