import json
import os
from statistics import median

import pymupdf

from ..ocr import build, layout, strips, tables
from ..ocr.layout import Region
from ..ocr.models import page_models
from ..ocr.prepare import Rendered
from ..pages import Cell, Document, DocumentStore, Span
from ..pages.scans import FACTS
from ..pdf_lines import join_justified
from ..pdf_page import hex_color, raw_lines, style_of
from ..scan_photo import load
from .paragraphs import box_of, group_lines

ZOOM = 2.0
LONG_SIDE = 2500
PALE = 0.6
SMALL_PICTURE = 16
WHOLE_PAGE = 0.7
TOP, BOTTOM = 0.07, 0.93
SHORT = 120


def readable_color(value):
    red, green, blue = (value >> 16) & 255, (value >> 8) & 255, value & 255
    shade = (0.299 * red + 0.587 * green + 0.114 * blue) / 255
    return '' if shade > PALE or max(red, green, blue) < 40 else hex_color(value)


def links_of(page):
    return [(link['from'], link['uri']) for link in page.get_links() if link.get('uri')]


def script_of(span, spans):
    usual = max(other['size'] for other in spans)
    if span['size'] > usual * 0.8:
        return ''
    base = max(other['origin'][1] for other in spans if other['size'] == usual)
    rise = base - span['origin'][1]
    return 'super' if rise > usual * 0.15 else 'sub' if rise < -usual * 0.05 else ''


def styled_line(line, links):
    letters = [('•', {}), (' ', {})] if line['bullet'] else []
    for span in line['spans']:
        bold, italic = style_of(span['font'], span['flags'])
        shown = span.get('alpha', 255) > 0
        look = {'bold': bold and shown, 'italic': italic and shown, 'script': script_of(span, line['spans']), 'color': readable_color(span['color']) if shown else ''}
        for char in span['chars']:
            x, y = (char['bbox'][0] + char['bbox'][2]) / 2, (char['bbox'][1] + char['bbox'][3]) / 2
            link = next((uri for place, uri in links if place.x0 <= x <= place.x1 and place.y0 <= y <= place.y1), '')
            letters.append((char['c'].replace('\u00a0', ' '), {**look, 'link': link}))
    return {'letters': letters, 'text': ''.join(letter for letter, _look in letters), 'box': line['bbox'], 'size': median(span['size'] for span in line['spans'])}


def runs(letters):
    made = []
    for letter, look in letters:
        if made and (made[-1][1] == look or letter == ' ' and not look.get('link') and not made[-1][1].get('link')):
            made[-1][0] += letter
        else:
            made.append([letter, look])
    return made


def with_looks(block, lines):
    spans, sizes = [], []
    for span in block.spans:
        text = span.text.rstrip('\n ')
        line = max(lines, key=lambda line: layout.shared(span.box, line['box']), default=None) if span.box else None
        start = line['text'].find(text) if line and text else -1
        if start < 0:
            spans.append(span)
            continue
        sizes.append(line['size'])
        pieces = runs(line['letters'][start:start + len(text)])
        pieces[-1][0] += span.text[len(text):]
        spans += [Span(piece, box=span.box, readings=span.readings if index == len(pieces) - 1 else [], **look) for index, (piece, look) in enumerate(pieces)]
    block.spans, block.origin = merged(spans), 'pdf_text'
    if sizes:
        block.size = round(median(sizes) * 2) / 2


def merged(spans):
    made = []
    for span in spans:
        same = made and all(getattr(made[-1], name) == getattr(span, name) for name in ('bold', 'italic', 'script', 'color', 'link'))
        if same:
            made[-1].text += span.text
        else:
            made.append(span)
    return made


def ruled_tables(page):
    found = {}
    for table in page.find_tables().tables:
        cells = []
        for row, line in enumerate(table.rows):
            for column, box in enumerate(line.cells):
                if box is None:
                    continue
                across = 1
                while column + across < len(line.cells) and line.cells[column + across] is None and any(
                        other.cells[column + across] and other.cells[column + across][0] < box[2] - 1 for other in table.rows):
                    across += 1
                down = 1
                while row + down < len(table.rows) and table.rows[row + down].cells[column] is None and table.rows[row + down].bbox[1] < box[3] - 1:
                    down += 1
                cells.append(Cell(row, column, down, across, box=tuple(value * ZOOM for value in box)))
        if len(cells) > 1 and table.col_count > 1:
            found[tuple(value * ZOOM for value in table.bbox)] = cells
    return found


def known_regions(page, rows):
    grids = ruled_tables(page)
    regions, others = [], [Region('table', 1.0, box) for box in grids]
    for lines in group_lines(rows):
        box = tuple(value * ZOOM for value in box_of(line['marker'][0] if line.get('marker') else line['bbox'] for line in lines))
        if not any(layout.shared(box, grid) > layout.area(box) * 0.5 for grid in grids):
            regions.append(Region('text', 1.0, box))
    for image in page.get_image_info():
        box = pymupdf.Rect(image['bbox']) & page.rect
        if min(box.width, box.height) >= SMALL_PICTURE and box.get_area() < page.rect.get_area() * WHOLE_PAGE:
            others.append(Region('image', 1.0, tuple(value * ZOOM for value in box)))
    return build.with_orphans(regions, others), lambda _picture, box: grids.get(tuple(box))


def simple_kinds(page):
    for block in page.blocks:
        text = block.text.strip()
        if block.cells or block.picture or not text or not block.box:
            continue
        if block.box[3] < page.height * TOP or block.box[1] > page.height * BOTTOM:
            block.kind = 'page_number' if text.isdigit() else 'header' if block.box[3] < page.height * TOP else 'footer'
        elif block.kind == 'paragraph' and len(text) <= SHORT and '\n' not in text and text[-1] not in '.,;:' and all(span.bold or not span.text.strip() for span in block.spans):
            block.kind, block.level = 'heading', 0


def read_text_page(source, index, folder):
    with pymupdf.open(source) as document:
        page, turned = document[index], []
        if page.rotation:
            page.remove_rotation()
        links = links_of(page)
        rows = join_justified(page, raw_lines(page, turned))
        lines = [styled_line(line, links) for group in rows for line in group]
        lines = [line for line in lines if line['text'].strip()]
        path = os.path.join(folder, 'page.png')
        pixels = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), alpha=False)
        pixels.save(path)
        ready = page_models.ready()
        picture = load(path)
        regions, read_table = (strips.regions_of(page_models.layout(), picture, LONG_SIDE), tables.read_table) if ready else known_regions(page, rows)
    os.remove(path)
    items = [(line['text'].strip(), 1.0, tuple(value * ZOOM for value in line['box'])) for line in lines]
    store = DocumentStore(folder)
    made = build.build_page(index + 1, items, regions, picture, Rendered(path, pixels.width, pixels.height, ZOOM, (1, 0, 0, 1, 0, 0)), store, read_table, partial=not ready)
    for _page, block in Document([made]).blocks(nested=True):
        if not block.cells and block.spans:
            with_looks(block, lines)
    if not ready:
        simple_kinds(made)
    store.save(Document([made]))
    with open(os.path.join(folder, FACTS), 'w', encoding='utf-8') as handle:
        json.dump({'turned': len(turned)}, handle)
