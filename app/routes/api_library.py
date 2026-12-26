import os

from flask import Blueprint, current_app, request

from ..services import lecture_note
from ..utils.exceptions import CodedError
from ..services.document import DocumentConverter
from ..services.job_registry import registry
from ..services.finder import finder
from ..services.library import ALL, all_of, library, new_id
from ..services.scheduler import drop_old_indexes
from ..utils.client import client_id
from ..utils.file_handler import generate_file_id
from .api_anki import MAX_LIBRARY_FILES, generation_sources, handle_anki_error, ids_of, keep_text, owned_source, public_source, require_model, safe_name, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field, touch_file, unique_output_base
from .api_lecture import writer_for

library_bp = Blueprint('library', __name__)
library_bp.register_error_handler(CodedError, handle_anki_error)

NOTE_FORMATS = ('md', 'docx', 'pdf')
NOTE_LANGUAGES = tuple(lecture_note.LABELS)
MAX_TITLE = 200


def owned_library(library_id):
    found = library.owned(library_id, client_id())
    if not found:
        raise CodedError('err_library_missing', 'This collection no longer exists')
    return found


def owned_child(kind, child_id):
    found = getattr(library, kind)(child_id, client_id())
    if not found:
        raise CodedError('err_library_missing', 'This item no longer exists')
    return found


def described(library_id):
    files = []
    for file_id in library.file_ids(library_id):
        try:
            owned_source(file_id)
        except CodedError:
            continue
        touch_file(file_id)
        files.append(public_source(file_id))
    return {**owned_library(library_id), 'files': files, 'talks': library.talks(library_id), 'notes': library.notes(library_id), 'studies': library.studies(library_id)}


def set_files(library_id, file_ids):
    wanted = list(dict.fromkeys(file_id for file_id in file_ids if isinstance(file_id, str))) if isinstance(file_ids, list) else []
    if len(wanted) > MAX_LIBRARY_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_LIBRARY_FILES)
    sources = {file_id: owned_source(file_id) for file_id in wanted}
    library.set_files(library_id, wanted, sources.get)


@library_bp.route('/find', methods=['GET'])
def find_everywhere():
    return api_response(data=finder.find(client_id(), request.args.get('q', '')[:MAX_TITLE]))


@library_bp.route('/library', methods=['GET'])
def list_library():
    return api_response(data={'items': library.list(client_id())})


@library_bp.route('/library', methods=['POST'])
def create_library():
    data = json_body()
    library_id = library.create(client_id(), text_field(data, 'title', MAX_TITLE))
    try:
        set_files(library_id, data.get('file_ids'))
    except Exception:
        library.delete(library_id, client_id())
        raise
    return api_response(data=described(library_id))


@library_bp.route('/library/<library_id>', methods=['GET'])
def open_library(library_id):
    if library_id == ALL:
        return api_response(data={'id': ALL, 'title': '', 'files': [], 'talks': library.talks(all_of(client_id())), 'notes': [], 'studies': library.studies(all_of(client_id()))})
    return api_response(data=described(library_id))


@library_bp.route('/library/<library_id>', methods=['PUT'])
def change_library(library_id):
    owned_library(library_id)
    data = json_body()
    if 'file_ids' in data:
        set_files(library_id, data['file_ids'])
    title = text_field(data, 'title', MAX_TITLE)
    if title:
        library.rename(library_id, title)
    return api_response(data=described(library_id))


@library_bp.route('/library/<library_id>', methods=['DELETE'])
def delete_library(library_id):
    owned_library(library_id)
    deleted = library.delete(library_id, client_id())
    drop_old_indexes()
    return api_response(data={'deleted': deleted})


@library_bp.route('/library/talks/<talk_id>', methods=['GET'])
def open_talk(talk_id):
    talk = owned_child('talk', talk_id)
    for turn in talk['turns']:
        if turn['status'] == 'pending' and (conversion_jobs.get(turn.get('job')) or {}).get('status') != 'processing':
            turn.update(status='stopped', answer='')
    return api_response(data=talk)


@library_bp.route('/library/talks/<talk_id>', methods=['DELETE'])
def delete_talk(talk_id):
    owned_child('talk', talk_id)
    library.delete_talk(talk_id)
    return api_response(data={'deleted': True})


@library_bp.route('/library/<library_id>/notes', methods=['POST'])
def write_note(library_id):
    owned_library(library_id)
    sources = generation_sources({'file_ids': json_body().get('file_ids') or library.file_ids(library_id)})
    require_model()
    about = 'meeting' if any(source.get('about') == 'meeting' for source in sources) else 'lecture'
    writer = writer_for(about, json_body().get('ui_language'))

    def write(job):
        writer.on_progress = lambda **values: job.update(values)
        note = writer.write(sources)
        writer.check_cancelled()
        note_id = library.add_note(library_id, note['title'], note)
        return note_id and {'note_id': note_id}

    return start_job('note', writer, write, file_ids=ids_of(sources))


@library_bp.route('/library/notes/<note_id>', methods=['GET'])
def open_note(note_id):
    return api_response(data=owned_child('note', note_id))


@library_bp.route('/library/notes/<note_id>', methods=['DELETE'])
def delete_note(note_id):
    owned_child('note', note_id)
    library.delete_note(note_id)
    return api_response(data={'deleted': True})


def note_text(note, data):
    language = data.get('ui_language')
    return lecture_note.as_markdown(note['body'], language if language in NOTE_LANGUAGES else 'en')


@library_bp.route('/library/notes/<note_id>/source', methods=['POST'])
def note_source(note_id):
    note = owned_child('note', note_id)
    return api_response(data=keep_text(note['title'], note_text(note, json_body())))


@library_bp.route('/library/notes/<note_id>/export', methods=['POST'])
def export_note(note_id):
    note, data = owned_child('note', note_id), json_body()
    file_format = data.get('format')
    if file_format not in NOTE_FORMATS:
        raise CodedError('err_anki_options', 'Unknown export format')
    title = safe_name(note['title']) or 'note'
    target = unique_output_base(str(current_app.config['OUTPUT_FOLDER']), title, 'note', tuple(f'.{name}' for name in NOTE_FORMATS)) + f'.{file_format}'
    text_path = target if file_format == 'md' else os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.md')
    with open(text_path, 'w', encoding='utf-8') as handle:
        handle.write(note_text(note, data))
    if file_format != 'md':
        try:
            DocumentConverter().convert(text_path, target, file_format, {'title': note['title']})
        finally:
            os.remove(text_path)
    job_id = new_id()
    registry.start(job_id, client_id(), 'note', f'{title}.{file_format}', src='md', dst=file_format)
    registry.complete(job_id, target)
    return api_response(data={'job_id': job_id, 'download_url': f'/api/jobs/{job_id}/download'})
