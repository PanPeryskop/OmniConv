import os

from flask import Blueprint

from ..services.forms import fill
from ..services.forms import review as form_review
from ..services.forms.profile import KEYS, RELATIONS, problems, profiles
from ..services.job_registry import registry
from ..services.reviews import reviews
from ..services.steps.core import Context
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.local import is_local_request, local_only
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, json_body, text_field
from .api_documents import owned_file, run_in_context

forms_bp = Blueprint('forms', __name__)
forms_bp.register_error_handler(CodedError, handle_anki_error)

FORM_TYPES = ('pdf',)
MAX_SOURCES = 20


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


@forms_bp.route('/forms/fill', methods=['POST'])
def fill_form():
    data = json_body()
    file = owned_file(data.get('file_id'))
    if os.path.splitext(file['name'])[1].lstrip('.').lower() not in FORM_TYPES:
        raise CodedError('err_form_type', 'This file cannot be filled', name=file['name'])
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
            form = fill.read_pdf_form(file['path'], file['name'], context.target('form.pdf'), context.check)
            context.report(0.5)
            finds = {field.id: fill.from_profile(field, people, chosen) for field in form.fields}
            review_id = keep_form(file['owner'], form, finds, [], flat, context.language)
        return {'review_id': review_id, 'fields': len(form.fields), 'filled': sum(bool(found) for found in finds.values())}

    return start_job('form', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id']])
