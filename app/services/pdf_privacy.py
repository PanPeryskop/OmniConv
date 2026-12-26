import re

import pymupdf

from .pdf_extras import embedded_files, forget_files

HIDDEN_TITLE = '\u2588\u2588\u2588'
SHORT_PHRASE = 6
MIN_WORD = 3
TAG_TEXTS = ('ActualText', 'Alt', 'E', 'T')


def words_of(text):
    return re.findall(r'\w+', (text or '').casefold())


class HiddenText:
    def __init__(self):
        self.phrases = []

    def add(self, page, rects):
        words = page.get_text('words')
        for rect in rects:
            text = ' '.join(word[4] for word in words if pymupdf.Rect(word[:4]).intersects(rect))
            if words_of(text):
                self.phrases.append(words_of(text))

    def appears_in(self, text):
        found = words_of(text)
        if not found:
            return False
        line = f" {' '.join(found)} "
        for phrase in self.phrases:
            hidden = f" {' '.join(phrase)} "
            if hidden in line or line in hidden:
                return True
            if len(phrase) <= SHORT_PHRASE and any(len(word) >= MIN_WORD and word in found for word in phrase):
                return True
        return False


def clear_metadata(doc):
    kind, value = doc.xref_get_key(-1, 'Info')
    if kind == 'xref':
        doc.update_object(int(value.split()[0]), '<<>>')
    elif kind != 'null':
        doc.xref_set_key(-1, 'Info', 'null')
    doc.del_xml_metadata()
    doc.init_doc()


def attachments(doc):
    return len(embedded_files(doc)) + sum(annot.type[1] == 'FileAttachment' for page in doc for annot in page.annots())


def hide_bookmarks(doc, hidden):
    changed = 0
    for number, (_level, title, _page) in enumerate(doc.get_toc(simple=True)):
        if hidden.appears_in(title):
            doc.set_toc_item(number, title=HIDDEN_TITLE)
            changed += 1
    return changed


def hide_tag_texts(doc, hidden):
    if doc.xref_get_key(doc.pdf_catalog(), 'StructTreeRoot')[0] == 'null':
        return
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'S')[0] != 'name' or doc.xref_get_key(xref, 'P')[0] != 'xref':
            continue
        for key in TAG_TEXTS:
            kind, value = doc.xref_get_key(xref, key)
            if kind == 'string' and hidden.appears_in(value):
                doc.xref_set_key(xref, key, 'null')


def forget_hidden(doc, hidden):
    described = any((doc.metadata or {}).get(key) for key in ('title', 'author', 'subject', 'keywords')) or bool(doc.get_xml_metadata())
    cleaned = {'metadata': int(described), 'attachments': attachments(doc), 'bookmarks': hide_bookmarks(doc, hidden)}
    hide_tag_texts(doc, hidden)
    clear_metadata(doc)
    forget_files(doc)
    doc.scrub(
        attached_files=True, embedded_files=True, metadata=True, xml_metadata=True, thumbnails=True, clean_pages=False,
        hidden_text=False, javascript=False, redactions=False, remove_links=False, reset_fields=False, reset_responses=False,
    )
    return cleaned
