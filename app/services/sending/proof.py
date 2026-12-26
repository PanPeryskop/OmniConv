import re
import zipfile
from html import escape

from .core import SHORTEST_PHRASE

TAGS = re.compile(rb'<[^>]+>')
SKIPPED_PARTS = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.emf', '.wmf', '.wdp', '.mp4', '.mp3', '.wav', '.fntdata', '.odttf')
REFERENCES = re.compile(r'\b\d+ \d+ R\b')
OWN_WORDS = ('/ObjStm', '/XRef', '/Image', '/FontFile', '/Length1')
LONG_PHRASE = 8
MAX_PART = 200 * 1024 * 1024


def flat(text):
    return ' '.join(str(text or '').split())


def shapes_of(phrase):
    texts = {phrase, escape(phrase), escape(phrase, quote=False)}
    found = {text.encode(coding, 'ignore') for text in texts for coding in ('utf-8', 'utf-16-be', 'utf-16-le')}
    wide = phrase.encode('utf-16-be', 'ignore').hex()
    try:
        narrow = phrase.encode('cp1250')
        found |= {narrow, narrow.hex().encode(), narrow.hex().upper().encode()}
    except UnicodeEncodeError:
        pass
    found |= {wide.encode(), wide.upper().encode()}
    return [re.compile(rb'(?<![0-9A-Za-z.])' + re.escape(shape) + rb'(?![0-9A-Za-z])') if len(phrase) < LONG_PHRASE and shape == phrase.encode() else shape for shape in found if len(shape) >= SHORTEST_PHRASE]


def word_in(phrase, text):
    return bool(re.search(rf'(?<!\w){re.escape(phrase.casefold())}(?!\w)', text))


def holds(data, shape):
    return bool(shape.search(data)) if isinstance(shape, re.Pattern) else shape in data


class Search:
    def __init__(self, phrases):
        self.waiting = {phrase: shapes_of(phrase) for phrase in phrases}
        self.found = []

    def read(self, data):
        if not data or not self.waiting:
            return
        for phrase in [phrase for phrase, shapes in self.waiting.items() if any(holds(data, shape) for shape in shapes)]:
            self.found.append(phrase)
            del self.waiting[phrase]


def in_zip(path, phrases):
    search = Search(phrases)
    with zipfile.ZipFile(path) as package:
        for item in package.infolist():
            if item.filename.lower().endswith(SKIPPED_PARTS) or item.file_size > MAX_PART:
                continue
            data = package.read(item)
            search.read(data)
            if item.filename.lower().endswith(('.xml', '.rels', '.vml')) and '/worksheets/' not in item.filename.lower():
                search.read(b' '.join(TAGS.sub(b'', data).split()))
    return search.found


def in_pdf(doc, phrases):
    search = Search(phrases)
    for xref in range(1, doc.xref_length()):
        body = doc.xref_object(xref, compressed=True)
        search.read(REFERENCES.sub('', body).encode('utf-8', 'replace'))
        if doc.xref_is_stream(xref) and not any(word in body for word in OWN_WORDS):
            search.read(doc.xref_stream(xref))
    return search.found
