import re
from collections import defaultdict, deque

from ..ocr.build import heading_levels
from ..pages.write_docx import write_docx
from . import reading


def key(text):
    return re.sub(r'\s+', '', text)


def write(document, store, path):
    heading_levels(document)
    places = noted(document)
    reading.join_pages(document)
    for name, spots in noted(document).items():
        places.setdefault(name, spots)
    write_docx(document, store, path, reading.flowing(document))
    return places


def noted(document):
    places = defaultdict(deque)
    for page, block in document.blocks(nested=True):
        if not block.cells and block.text.strip():
            places[key(block.text)].append({
                'reasons': reading.reasons_of(block),
                'spot': {'page': page.number, 'box': block.box, 'size': (page.width, page.height)} if block.box else None,
            })
    return places


def attach(segments, places):
    for segment in segments:
        found = places.get(key(segment.text))
        if found:
            place = found.popleft() if len(found) > 1 else found[0]
            segment.spot, segment.reasons = place['spot'], place['reasons']


def unread(document):
    return sum(block.text.count(reading.UNREAD) for _page, block in document.blocks(nested=True) if not block.cells)
