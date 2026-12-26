from flask import Blueprint, current_app

from ..services.gathering import citing, gaps, pages, references, sheet_print, topic, work
from ..services.doc_chat import MARK_RE
from ..services.gathering.drafts import drafts
from ..services.gathering.wording import content_stems
from ..services.job_registry import registry
from ..services.library import ALL, all_of, library, new_id
from ..services.llm import LLMService
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from .api_anki import MAX_LIBRARY_FILES, handle_anki_error, safe_name, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field, unique_output_base
from .api_library import owned_child, owned_library

gathering_bp = Blueprint('gathering', __name__)
gathering_bp.register_error_handler(CodedError, handle_anki_error)

PRINTED = ('docx', 'pdf')


def sheet_title(kind, data):
    return pages.LABELS[language_of(data)].get(kind, '')


def owned_gathering(study_id):
    found = owned_child('study', study_id)
    if found['kind'] not in work.KINDS:
        raise CodedError('err_library_missing', 'This item no longer exists')
    return work.seen_now(found, conversion_jobs)


def language_of(data):
    language = data.get('ui_language')
    return language if language in sheet_print.LABELS else 'en'


def files_wanted(library_id, file_ids):
    known = library.file_ids(library_id)
    wanted = [file_id for file_id in file_ids if file_id in known] if isinstance(file_ids, list) else known
    if not wanted:
        raise CodedError('err_anki_no_material', 'Choose at least one file')
    if len(wanted) > MAX_LIBRARY_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_LIBRARY_FILES)
    return wanted


def start(study_id, library_id, kind):
    owner, writer = client_id(), work.new_writer()
    with_model = LLMService().chosen_status(LLMService.anki_model, max_age=2)[0] == 'ok'
    return start_job('gather', writer, lambda job: work.carry_out(study_id, owner, library_id, kind, with_model, job, writer), details={'study_id': study_id})


@gathering_bp.route('/library/<library_id>/gather', methods=['POST'])
def gather(library_id):
    data = json_body()
    kind, everything = data.get('kind'), library_id == ALL
    if kind not in (work.WITH_ALL if everything else work.KINDS):
        raise CodedError('err_anki_options', 'Unknown options')
    title = '' if everything else owned_library(library_id)['title']
    files = None if everything else files_wanted(library_id, data.get('file_ids'))
    request = {'files': files}
    if kind == 'topic':
        title = text_field(data, 'topic', topic.MAX_TOPIC)
        if not content_stems(title):
            raise CodedError('err_gather_topic', 'Write a topic')
        request.update(topic=MARK_RE.sub('', title), excluded=[] if everything else [file_id for file_id in library.file_ids(library_id) if file_id not in files])
    if kind == 'gaps':
        wanted = data.get('note_ids')
        notes = [file_id for file_id in files if file_id in wanted] if isinstance(wanted, list) else []
        if not notes:
            raise CodedError('err_gather_no_notes', 'Mark at least one file as notes')
        if len(notes) == len(files):
            raise CodedError('err_gather_no_material', 'Leave at least one file as material')
        request.update(notes=notes)
    place = all_of(client_id()) if everything else library_id
    return start(work.begin(place, kind, title, request), place, kind)


@gathering_bp.route('/library/gathered/<study_id>', methods=['GET'])
def open_gathering(study_id):
    return api_response(data=owned_gathering(study_id))


@gathering_bp.route('/library/gathered/<study_id>', methods=['DELETE'])
def delete_gathering(study_id):
    owned_gathering(study_id)
    library.delete_study(study_id)
    drafts.drop(study_id)
    return api_response(data={'deleted': True})


@gathering_bp.route('/library/gathered/<study_id>/again', methods=['POST'])
def carry_on(study_id):
    found = owned_gathering(study_id)
    if found['body']['state'] == work.WORKING:
        raise CodedError('err_gather_busy', 'This is still being prepared')
    return start(study_id, all_of(client_id()) if found['library_id'] == ALL else found['library_id'], found['kind'])


@gathering_bp.route('/library/gathered/<study_id>/tick', methods=['POST'])
def tick(study_id):
    found, data = owned_gathering(study_id), json_body()
    if found['kind'] != 'gaps' or all(fact['id'] != data.get('id') for fact in found['body'].get('facts', ())):
        raise CodedError('err_library_missing', 'This item no longer exists')
    done = data.get('done') is True
    library.change_study(study_id, lambda body: gaps.ticked(body, data['id'], done))
    return api_response(data={'id': data['id'], 'done': done})


@gathering_bp.route('/library/gathered/<study_id>/cite', methods=['POST'])
def cite(study_id):
    found, data = owned_gathering(study_id), json_body()
    if found['kind'] != 'refs' or 'entries' not in found['body']:
        raise CodedError('err_library_missing', 'This item no longer exists')
    body = library.change_study(study_id, lambda body: references.changed(body, data))
    if body is None:
        raise CodedError('err_library_missing', 'This item no longer exists')
    return api_response(data=references.shown(body, language_of(data)))


def chosen_items(body, wanted):
    wanted = set(wanted if isinstance(wanted, list) else body.get('chosen') or ())
    return [item for item in body.get('items', ()) if item['id'] in wanted]


@gathering_bp.route('/library/gathered/<study_id>/layout', methods=['POST'])
def lay_out(study_id):
    found, data = owned_gathering(study_id), json_body()
    if found['kind'] != 'sheet' or 'items' not in found['body']:
        raise CodedError('err_library_missing', 'This item no longer exists')
    labels, items = sheet_print.LABELS[language_of(data)], chosen_items(found['body'], data.get('chosen'))
    library.change_study(study_id, lambda body: {**body, 'chosen': [item['id'] for item in items]})
    fit = sheet_print.layout(items, labels)
    return api_response(data={**fit, 'preview': sheet_print.preview(items, fit['size'], labels) if items else None})


@gathering_bp.route('/library/gathered/<study_id>/print', methods=['POST'])
def print_gathering(study_id):
    found, data = owned_gathering(study_id), json_body()
    file_format = data.get('format')
    formats = citing.FILES if found['kind'] == 'refs' else PRINTED
    if file_format not in formats or 'files' not in found['body']:
        raise CodedError('err_anki_options', 'Unknown export format')
    title = safe_name(found['title'] or sheet_title(found['kind'], data)) or 'sheet'
    target = unique_output_base(str(current_app.config['OUTPUT_FOLDER']), title, found['kind'], tuple(f'.{name}' for name in formats)) + f'.{file_format}'
    if found['kind'] == 'refs':
        body = references.shown(found['body'], language_of(data))
        if not body['lines']:
            raise CodedError('err_gather_no_sources', 'Choose at least one source with a title')
        citing.write_file(body['entries'], file_format, body['style'], body['language'], target)
    else:
        work.write_file(found, file_format, target, language_of(data))
    job_id, name = new_id(), f'{title}.{file_format}'
    registry.start(job_id, client_id(), 'note', name, src='md', dst=file_format)
    registry.complete(job_id, target)
    return api_response(data={'job_id': job_id, 'download_url': f'/api/jobs/{job_id}/download'})
