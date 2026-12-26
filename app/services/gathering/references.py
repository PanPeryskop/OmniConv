import re

from ..library import library
from ..library_search import UNREADABLE, library_search
from ...utils.exceptions import CodedError
from . import citing, sources

MAX_TEXT = 500
EDITED = ('title', 'container', 'publisher', 'place', 'edition', 'year', 'volume', 'issue', 'pages', 'doi', 'isbn', 'arxiv', 'url')


def files_of(writer, owner, files):
    from ..anki_decks import decks
    found, unsearched = [], []
    for file_id, status, stamp, title in library_search.files(owner, files, writer.check_cancelled):
        source = library.source(file_id, owner) or decks.source(file_id, owner) if status not in UNREADABLE else None
        if source:
            found.append((file_id, stamp, title, source))
        if status != 'ready':
            unsearched.append({'file_id': file_id, 'file': title, 'reason': status})
    return found, unsearched


def make(writer, owner, files, with_model, known=None):
    found, unsearched = files_of(writer, owner, files)
    if not found:
        raise CodedError('err_gather_nothing', 'There is nothing to describe in these files')
    edited = {entry['place']['file_id']: entry for entry in (known or {}).get('entries', ()) if entry['edited']}
    lost = 0

    def describe(item):
        nonlocal lost
        file_id, _stamp, title, source = item
        if file_id in edited:
            return edited[file_id]
        record, doubts, failed = sources.describe(writer, source['path'], title, source['material'], with_model)
        lost += failed
        segment = next(iter(source['material']['segments']), {'page': None, 'unit': 1})
        place = {'file': title, 'file_id': file_id, 'page': segment['page'], 'chapter': '', 'unit': segment['unit'], 'added': None}
        return {'place': place, 'record': record, 'doubts': doubts, 'edited': False, 'chosen': bool(record['title'])}

    entries = [{**entry, 'id': number} for number, entry in enumerate(writer.each('describing', found, describe))]
    for number, entry in enumerate(entries):
        twin = next((other for other in entries[:number] if not entry['edited'] and other['chosen'] and citing.same_work(other['record'], entry['record'])), None)
        entry['same'] = twin['id'] if twin else None
        entry['chosen'] = entry['chosen'] and not twin
    return {
        'entries': entries, 'style': (known or {}).get('style'), 'language': (known or {}).get('language'), 'unwritten': not with_model, 'lost': lost,
        'files': [{'file_id': file_id, 'file': title} for file_id, _stamp, title, _source in found], 'unsearched': unsearched, 'left_out': [],
    }


def without_files(body, held):
    return {**body, 'entries': [entry for entry in body['entries'] if entry['place']['file_id'] in held], 'files': [file for file in body['files'] if file['file_id'] in held]}


def text_of(value):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', value).split())[:MAX_TEXT] if isinstance(value, str) else ''


def people_of(value):
    people = value if isinstance(value, list) else []
    made = [{'given': text_of(person.get('given')), 'family': text_of(person.get('family'))} for person in people[:sources.MAX_AUTHORS] if isinstance(person, dict)]
    return [person for person in made if person['family']]


def record_of(data):
    record = {'kind': data.get('kind') if data.get('kind') in sources.KINDS else 'other', **{name: text_of(data.get(name)) for name in EDITED}, **{name: people_of(data.get(name)) for name in ('authors', 'editors')}}
    record['doi'] = re.sub(r'(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', record['doi'])
    record['arxiv'] = re.sub(r'(?i)^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)', '', record['arxiv'])
    record['pages'] = re.sub(r'\s*[-–—]+\s*', '–', record['pages'])
    record['url'] = record['url'] if re.match(r'(?i)https?://', record['url']) else ''
    return record


def changed(body, data):
    made = {**body}
    if data.get('style') in citing.STYLES:
        made['style'] = data['style']
    if data.get('language') in citing.LANGUAGES:
        made['language'] = data['language']
    wanted = data.get('entry') if isinstance(data.get('entry'), dict) else {}

    def renewed(entry):
        if entry['id'] != wanted.get('id'):
            return entry
        if isinstance(wanted.get('record'), dict):
            record = record_of(wanted['record'])
            entry = {**entry, 'record': record, 'edited': True, 'doubts': [], 'chosen': entry['chosen'] or not entry['record']['title'] and bool(record['title'])}
        return {**entry, 'chosen': wanted['chosen'] and citing.usable(entry)} if isinstance(wanted.get('chosen'), bool) else entry

    return {**made, 'entries': [renewed(entry) for entry in body['entries']]}


def shown(body, fallback):
    style, language = body.get('style') or 'apa', body.get('language') or fallback
    return {
        'style': style, 'language': language, 'lines': citing.lines_of(body['entries'], style, language),
        'entries': [{**entry, 'lacking': sources.lacking(entry['record'])} for entry in body['entries']],
    }
