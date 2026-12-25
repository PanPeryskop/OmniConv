import os

from flask import Blueprint, current_app, request

from ..services.anki_source import IMAGE_FORMATS
from ..services.forms import fill, match
from ..services.forms import sources as form_sources
from ..services.forms import review as form_review
from ..services.forms.profile import KEYS, RELATIONS, problems, profiles
from ..services.job_registry import registry
from ..services.reviews import reviews
from ..services.steps.core import Context
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id, save_uploaded_file
from ..utils.local import is_local_request, local_only
from ..utils.remote import check_free_space
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, json_body, register_upload, text_field
from .api_documents import model_status, owned_file, run_in_context

forms_bp = Blueprint('forms', __name__)
forms_bp.register_error_handler(CodedError, handle_anki_error)

FORM_TYPES = ('pdf', fill.WORD, *IMAGE_FORMATS)
MAX_SOURCES = 20


def extension_of(name):
    return os.path.splitext(name)[1].lstrip('.').lower()


def described(profile):
    return {**profile, 'wrong': problems(profile)}


@forms_bp.after_request
def never_kept(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


@forms_bp.route('/forms/profile', methods=['GET'])
@local_only
def get_profile():
    return api_response(data={'profiles': [described(profile) for profile in profiles.load()], 'keys': KEYS, 'relations': RELATIONS})


@forms_bp.route('/forms/profile', methods=['PUT'])
@local_only
def save_profile():
    with fill.quiet_failures():
        saved = profiles.save(json_body().get('profiles'))
    return api_response(data={'profiles': [described(profile) for profile in saved]})


@forms_bp.route('/forms/profile', methods=['DELETE'])
@local_only
def delete_profile():
    return api_response(data={'removed': profiles.clear()})


@forms_bp.route('/forms/upload', methods=['POST'])
def upload_file():
    upload = request.files.get('file')
    name = upload.filename if upload else ''
    if not name or not (extension_of(name) in FORM_TYPES or form_sources.readable(name)):
        raise CodedError('err_form_source_type', 'Answers cannot be read from this file', name=name)
    folder = current_app.config['UPLOAD_FOLDER']
    check_free_space(folder, request.content_length or 0)
    return api_response(data=register_upload(*save_uploaded_file(upload, folder)))


def keep_form(owner, form, finds, sources, flat, language):
    job_id = generate_file_id()
    registry.start(job_id, owner, 'steps', form.name, src=form.kind, dst=fill.FORM)
    try:
        review_id = form_review.keep(owner, form, finds, sources, flat, language, job_id)
    except BaseException:
        registry.fail(job_id, error_code='err_form_failed')
        registry.delete(job_id, owner)
        raise
    registry.complete(job_id, None, output_size=reviews.size(review_id))
    return review_id


def read_sources(files, context, form):
    found, unread, hidden = [], 0, 0
    for number, file in enumerate(files):
        context.check()
        with context.part(0.3 + 0.2 * number / len(files), 0.2 / len(files)):
            try:
                source = form_sources.read_source(file, context)
            except CodedError as error:
                if error.code == 'err_cancelled':
                    raise
                unread += 1
                continue
        hidden += source['hidden']
        found.append(source)
    form.note('note_form_unread', unread)
    form.note('note_form_hidden', hidden)
    return found


def answers_from(sources, form, context):
    numbers = match.Numbers(sources)
    ruled = {field.id: match.rule_find(field, numbers) for field in form.fields}
    if model_status()[0] != 'ok':
        form.note('note_form_no_model')
        return {}, ruled
    reader = context.hold(match.FormReader())
    found, state = reader.match(form.fields, sources, numbers, lambda share: context.report(0.5 + 0.45 * share))
    if state['problem']:
        form.note('note_form_no_model')
    else:
        form.note('note_form_lost', state['lost'])
    form.note('note_form_cut', state['cut'])
    return found, ruled


@forms_bp.route('/forms/fill', methods=['POST'])
def fill_form():
    data = json_body()
    file = owned_file(data.get('file_id'))
    if extension_of(file['name']) not in FORM_TYPES:
        raise CodedError('err_form_type', 'This file cannot be filled', name=file['name'])
    ids = data.get('source_ids') if isinstance(data.get('source_ids'), list) else []
    if len(ids) > MAX_SOURCES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_SOURCES)
    given = [owned_file(file_id) for file_id in dict.fromkeys(ids) if file_id != file['id']]
    for source in given:
        if not form_sources.readable(source['name']):
            raise CodedError('err_form_source_type', 'Answers cannot be read from this file', name=source['name'])
    chosen = data.get('profile') if isinstance(data.get('profile'), str) else ''
    if chosen and not is_local_request():
        raise CodedError('err_access_local_only', 'Saved details work only on the computer running OmniConv')
    people = profiles.load() if chosen else []
    if chosen and not any(person['id'] == chosen for person in people):
        raise CodedError('err_form_details_gone', 'These details no longer exist')
    flat = data.get('flat') is True
    context = Context('', text_field(data, 'ui_language', 8) or 'en')

    def work(job, _uploads):
        with fill.quiet_failures():
            job['phase'] = 'reading'
            with context.part(0, 0.3):
                form = fill.read_form(file['path'], file['name'], context)
            sources = read_sources(given, context, form)
            job['phase'] = 'filling'
            found, ruled = answers_from(sources, form, context) if sources else ({}, {})
            finds = {field.id: fill.combined(fill.from_profile(field, people, chosen), found.get(field.id), ruled.get(field.id, [])) for field in form.fields}
            context.check()
            review_id = keep_form(file['owner'], form, finds, sources, flat, context.language)
        return {'review_id': review_id, 'fields': len(form.fields), 'filled': sum(bool(found) for found in finds.values())}

    return start_job('form', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id'], *(source['id'] for source in given)])
