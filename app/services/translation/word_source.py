import re
from collections import defaultdict, deque
from dataclasses import replace

from ..ocr.build import heading_levels
from ..pages.write_docx import write_docx
from . import reading

SHORTEST = 3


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
                'spans': [(key(span.text), reading.reasons_of(replace(block, spans=[span]))) for span in block.spans],
                'spot': {'page': page.number, 'box': block.box, 'size': (page.width, page.height)} if block.box else None,
            })
    return places


def inside(place, whole, text):
    first, at, found = whole.index(text), 0, []
    for words, reasons in place['spans']:
        if at < first + len(text) and at + len(words) > first:
            found += reasons
        at += len(words)
    return found


def around(text, places):
    if len(text) < SHORTEST:
        return None, []
    wider = [(place, inside(place, whole, text)) for whole, spots in places.items() if text in whole for place in spots]
    found = wider or [(place, place['reasons']) for whole, spots in places.items() if len(whole) >= SHORTEST and whole in text for place in spots]
    return next((place['spot'] for place, _reasons in found if place['spot']), None), list(dict.fromkeys(name for _place, reasons in found for name in reasons))


def attach(segments, places):
    for segment in segments:
        found = places.get(key(segment.text))
        if found:
            place = found.popleft() if len(found) > 1 else found[0]
            segment.spot, segment.reasons = place['spot'], place['reasons']
        elif places:
            segment.spot, segment.reasons = around(key(segment.text), places)


def unread(document):
    return sum(block.text.count(reading.UNREAD) for _page, block in document.blocks(nested=True) if not block.cells)
