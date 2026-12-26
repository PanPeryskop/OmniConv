import os

from flask import Blueprint, current_app, request

from ..services.anki_source import IMAGE_FORMATS
from ..services.forms import fill
from ..services.forms import sources as form_sources
from ..services.forms.profile import KEYS, RELATIONS, problems, profiles
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import save_uploaded_file
from ..utils.local import is_local_request, local_only
from ..utils.remote import check_free_space
from .api_anki import handle_anki_error
from .api_common import api_response, json_body, register_upload
from .api_documents import owned_file
from .api_steps import ui_language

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
    steps = checked_steps([{'id': 'fill_form', 'options': {'profile': chosen, 'flat': data.get('flat') is True}}])
    job_id = step_jobs.launch(client_id(), steps, [(item['path'], item['name']) for item in (file, *given)], ui_language(data), title=file['name'], label=fill.FORM)
    return api_response(data={'job_id': job_id})
