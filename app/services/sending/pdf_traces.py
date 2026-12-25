import re
from urllib.parse import unquote

import pymupdf

from ..pdf_privacy import HIDDEN_TITLE
from .core import SHORTEST_PHRASE
from .office_file import PATH_RE, without_folder
from .proof import flat

OPENING = ('URI', 'Launch', 'GoToR', 'GoToE')
OPENING_RE = re.compile(rf'/S\s*/(?:{"|".join(OPENING)})\b')
FILES = ('URI', 'F', 'F/F', 'F/UF', 'Win/F', 'Win/P', 'Win/D')
HOLDERS = ('A', 'OpenAction', 'Next')
EVENTS = ('E', 'X', 'D', 'U', 'Fo', 'Bl', 'PO', 'PC', 'PV', 'PI', 'O', 'C', 'K', 'F', 'V', 'WC', 'WS', 'DS', 'WP', 'DP')
TAGS = ('ActualText', 'Alt', 'E', 'T')
INFO_TEXTS = ('Title', 'Subject', 'Keywords', 'Author')
TAG_RE = re.compile(r'/(?:ActualText|Alt|E|T)\s*(?:\(|<(?!<)|\d)')
LOCAL_RE = re.compile(r'^(?:file:|[A-Za-z]:[\\/]|\\\\)', re.I)
PUNCTUATION = ' \t,.;:!?()[]{}"\'„”“«»'


def bare(phrase):
    return flat(phrase).strip(PUNCTUATION)


def words_of(text):
    return re.findall(r'\w+', text.casefold())


def text_of(doc, xref, key):
    kind, value = doc.xref_get_key(xref, key)
    return value if kind == 'string' else ''


def paths_at(doc, xref, prefix):
    if doc.xref_get_key(xref, f'{prefix}S')[1].lstrip('/') not in OPENING:
        return []
    values = [(key, text_of(doc, xref, prefix + key)) for key in FILES]
    return list(dict.fromkeys(value for key, value in values if LOCAL_RE.match(value) or key != 'URI' and value.startswith('/')))


def opened_files(doc, xref, body):
    if not OPENING_RE.search(body):
        return
    own = paths_at(doc, xref, '')
    if own:
        yield '', own
    for key in (*HOLDERS, *(f'AA/{event}' for event in EVENTS if '/AA' in body)):
        if doc.xref_get_key(xref, key)[0] == 'dict':
            paths = paths_at(doc, xref, f'{key}/')
            if paths:
                yield key, paths


def tag_texts(doc, xref, body):
    if not TAG_RE.search(body):
        return
    if doc.xref_get_key(xref, 'S')[0] != 'name' or doc.xref_get_key(xref, 'Type')[1] != '/StructElem' and doc.xref_get_key(xref, 'P')[0] != 'xref':
        return
    for key in TAGS:
        text = text_of(doc, xref, key)
        if text:
            yield key, text


def links_of(doc):
    places = {}
    for page in doc:
        for xref, kind, _name in page.annot_xrefs():
            if kind != pymupdf.PDF_ANNOT_LINK:
                continue
            rect = [float(value) for value in re.findall(r'-?\d+(?:\.\d+)?', doc.xref_get_key(xref, 'Rect')[1])]
            place = page.number, pymupdf.Rect(rect) if len(rect) == 4 else None
            places[xref] = place
            action = doc.xref_get_key(xref, 'A')
            if action[0] == 'xref':
                places[int(action[1].split()[0])] = place
    return places


def share(page, rect):
    if rect is None:
        return None
    shown = rect * page.transformation_matrix * page.rotation_matrix
    shown.normalize()
    width, height = page.rect.width or 1, page.rect.height or 1
    return [round(min(1, max(0, value)), 4) for value in (shown.x0 / width, shown.y0 / height, shown.x1 / width, shown.y1 / height)]


def look_paths(doc, found, bodies):
    places, seen = None, set()
    for xref, body in bodies:
        for _key, paths in opened_files(doc, xref, body):
            places = links_of(doc) if places is None else places
            number, rect = places.get(xref, (None, None))
            place = {'page': number, 'box': share(doc[number], rect)} if number is not None else {}
            shown = unquote(paths[0])
            if (shown, number) not in seen:
                seen.add((shown, number))
                found.add('paths', shown, label='path', **place)
            for path in paths:
                found.remember('paths', path)
        for _key, text in tag_texts(doc, xref, body):
            for match in PATH_RE.finditer(text):
                if (match[0], None) not in seen:
                    seen.add((match[0], None))
                    found.add('paths', match[0].strip(), label='picture_words')


def clear_paths(doc):
    for xref in range(1, doc.xref_length()):
        body = doc.xref_object(xref, compressed=True)
        for key, _paths in list(opened_files(doc, xref, body)):
            if key:
                doc.xref_set_key(xref, key, 'null')
            else:
                doc.update_object(xref, 'null')
                break
        else:
            for key, text in list(tag_texts(doc, xref, body)):
                if PATH_RE.search(text):
                    doc.xref_set_key(xref, key, pymupdf.get_pdf_str(PATH_RE.sub(lambda match: without_folder(match[0]) or '-', text)))


class Traces:
    def __init__(self, phrases, visible):
        shown = set(words_of(visible))
        whole = {bare(phrase) for phrase in phrases}
        alone = {word for phrase in whole for word in words_of(phrase) if len(word) >= SHORTEST_PHRASE and word not in shown and not (word.isdigit() and len(word) < 5)}
        parts = sorted({phrase for phrase in whole if len(phrase) >= SHORTEST_PHRASE} | alone, key=len, reverse=True)
        spaced = [r'\s+'.join(map(re.escape, part.split())) for part in parts]
        self.search = re.compile(rf'(?<!\w)(?:{"|".join(spaced)})(?!\w)', re.I) if spaced else None

    def cut(self, text):
        return self.search.sub(HIDDEN_TITLE, text) if self.search else text


def info_of(doc):
    kind, value = doc.xref_get_key(-1, 'Info')
    return int(value.split()[0]) if kind == 'xref' else 0


def clear_traces(doc, traces):
    for number, (_level, title, _page) in enumerate(doc.get_toc(simple=True)):
        if traces.cut(title) != title:
            doc.set_toc_item(number, title=traces.cut(title))
    for xref in range(1, doc.xref_length()):
        for key, text in list(tag_texts(doc, xref, doc.xref_object(xref, compressed=True))):
            if traces.cut(text) != text:
                doc.xref_set_key(xref, key, pymupdf.get_pdf_str(traces.cut(text)))
    info = info_of(doc)
    for key in INFO_TEXTS if info else ():
        text = text_of(doc, info, key)
        if traces.cut(text) != text:
            doc.xref_set_key(info, key, pymupdf.get_pdf_str(traces.cut(text)))
    details = doc.get_xml_metadata() or ''
    if traces.cut(details) != details:
        doc.del_xml_metadata()


def told_elsewhere(doc):
    texts = [title for _level, title, _page in doc.get_toc(simple=True)]
    info = info_of(doc)
    texts += [text_of(doc, info, key) for key in doc.xref_get_keys(info)] if info else []
    for xref in range(1, doc.xref_length()):
        texts += [text for _key, text in tag_texts(doc, xref, doc.xref_object(xref, compressed=True))]
    return [flat(text).casefold() for text in texts if text]
