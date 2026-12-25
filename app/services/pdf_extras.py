import re

import pymupdf
from pymupdf import mupdf

from ..utils.pdf_lock import one_at_a_time

MAX_DEPTH = 32
PLAIN_LABEL = {'prefix': '', 'style': 'D', 'firstpagenum': 1}


def catalog(doc):
    if not doc.is_pdf:
        raise ValueError('This file is not a PDF')
    return mupdf.pdf_dict_gets(mupdf.pdf_trailer(mupdf.pdf_document_from_fz_document(doc.this)), 'Root')


def named_files(node, depth=0):
    names = mupdf.pdf_dict_gets(node, 'Names')
    for index in range(0, mupdf.pdf_array_len(names) - 1, 2):
        yield mupdf.pdf_to_text_string(mupdf.pdf_array_get(names, index)), mupdf.pdf_array_get(names, index + 1)
    kids = mupdf.pdf_dict_gets(node, 'Kids')
    for index in range(mupdf.pdf_array_len(kids) if depth < MAX_DEPTH else 0):
        yield from named_files(mupdf.pdf_array_get(kids, index), depth + 1)


@one_at_a_time
def shown_name(file, fallback=''):
    return next((text for text in (mupdf.pdf_dict_get_text_string(file, mupdf.pdf_new_name(key)) for key in ('UF', 'F')) if text), fallback)


def free_name(name, used):
    stem, dot, extension = name.rpartition('.') if '.' in name.strip('.') else (name, '', '')
    result, number = name, 2
    while result in used:
        result, number = f'{stem} ({number}){dot}{extension}', number + 1
    used.add(result)
    return result


def name_order(name):
    try:
        return name.encode('latin-1')
    except UnicodeEncodeError:
        return b'\xfe\xff' + name.encode('utf-16-be')


def numbered_labels(doc):
    rules = sorted(doc.get_page_labels(), key=lambda rule: rule['startpage'])
    labels = [{**PLAIN_LABEL, 'firstpagenum': index + 1} for index in range(doc.page_count)]
    for rule, following in zip(rules, [*rules[1:], {'startpage': doc.page_count}]):
        for index in range(max(0, rule['startpage']), min(doc.page_count, following['startpage'])):
            labels[index] = {
                'prefix': rule.get('prefix', ''), 'style': rule.get('style', ''),
                'firstpagenum': rule.get('firstpagenum', 1) + index - rule['startpage'],
            }
    return labels, bool(rules)


def joined_labels(labels):
    rules = []
    for index, label in enumerate(labels):
        last = rules[-1] if rules else None
        if last and (last['prefix'], last['style']) == (label['prefix'], label['style']) and (
                not label['style'] or last['firstpagenum'] + index - last['startpage'] == label['firstpagenum']):
            continue
        rules.append({**label, 'startpage': index})
    return rules


@one_at_a_time
def embedded_files(doc):
    return [(key, file) for key, file in named_files(mupdf.pdf_dict_gets(mupdf.pdf_dict_gets(catalog(doc), 'Names'), 'EmbeddedFiles')) if mupdf.pdf_is_dict(file)]


@one_at_a_time
def related_files(doc):
    related = mupdf.pdf_dict_gets(catalog(doc), 'AF')
    return [mupdf.pdf_array_get(related, index) for index in range(mupdf.pdf_array_len(related))]


def forget_files(doc):
    if embedded_files(doc):
        doc.xref_set_key(doc.pdf_catalog(), 'Names/EmbeddedFiles', 'null')
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'AF')[0] != 'null':
            doc.xref_set_key(xref, 'AF', 'null')


@one_at_a_time
def file_data(file):
    return mupdf.fz_buffer_extract_copy(mupdf.pdf_load_embedded_file_contents(file))


class Extras:
    def __init__(self, doc):
        self.doc = doc
        self.files = embedded_files(doc)
        self.related = related_files(doc)
        kind, language = doc.xref_get_key(doc.pdf_catalog(), 'Lang')
        self.language = language if kind == 'string' else ''
        self.labels, self.labelled = numbered_labels(doc)

    def contents(self):
        used = set()
        for key, file in self.files:
            name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', '_', shown_name(file, key)).strip('. ') or 'file'
            yield free_name(name, used), file_data(file)


@one_at_a_time
def keep_files(target, extras):
    if not extras.files and not extras.related:
        return
    pdf = mupdf.pdf_document_from_fz_document(target.this)
    copies = None if extras.doc is target else mupdf.pdf_new_graft_map(pdf)
    moved = (lambda file: mupdf.pdf_graft_mapped_object(copies, file)) if copies else (lambda file: file)
    files, related = embedded_files(target), [*related_files(target), *map(moved, extras.related)]
    keys, shown = {key for key, _ in files}, {shown_name(file, key) for key, file in files}
    for key, file in extras.files:
        file, name = moved(file), shown_name(file, key)
        unique = free_name(name, shown) if copies else name
        if unique != name:
            for field in ('F', 'UF'):
                mupdf.pdf_dict_put_text_string(file, mupdf.pdf_new_name(field), unique)
        files.append((free_name(key, keys), file))
    root = catalog(target)
    if files:
        names, tree = mupdf.pdf_new_array(pdf, len(files) * 2), mupdf.pdf_new_dict(pdf, 1)
        for key, file in sorted(files, key=lambda entry: name_order(entry[0])):
            mupdf.pdf_array_push(names, mupdf.pdf_new_text_string(key))
            mupdf.pdf_array_push(names, file)
        if not mupdf.pdf_is_dict(mupdf.pdf_dict_gets(root, 'Names')):
            mupdf.pdf_dict_puts(root, 'Names', mupdf.pdf_new_dict(pdf, 1))
        mupdf.pdf_dict_puts(tree, 'Names', names)
        mupdf.pdf_dict_puts(mupdf.pdf_dict_gets(root, 'Names'), 'EmbeddedFiles', tree)
    if related:
        linked = mupdf.pdf_new_array(pdf, len(related))
        for file in related:
            mupdf.pdf_array_push(linked, file)
        mupdf.pdf_dict_puts(root, 'AF', linked)


def keep_language(target, sources):
    languages = {extras.language for extras in sources}
    if len(languages) == 1 and '' not in languages:
        target.xref_set_key(target.pdf_catalog(), 'Lang', pymupdf.get_pdf_str(languages.pop()))


def keep_labels(target, sources, places):
    if any(sources[place[0]].labelled for place in places if place):
        blank = {'prefix': '', 'style': '', 'firstpagenum': 1}
        target.set_page_labels(joined_labels([sources[place[0]].labels[place[1]] if place else blank for place in places]))
