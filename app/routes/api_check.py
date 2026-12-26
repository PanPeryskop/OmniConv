import io

import pymupdf
from flask import Blueprint, current_app, request, send_file

from ..services import personal_data
from ..services.sending import CHECKED, checked_choices
from ..services.sending.about import really_there
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps, checking
from ..services.steps.core import Context
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import get_file_extension, save_uploaded_file
from ..utils.remote import check_free_space
from ..utils.slots import heavy_slots
from .api_anki import STATUS_ERRORS, handle_anki_error, start_job
from .api_common import api_response, json_body, register_upload
from .api_documents import model_status, owned_file, run_in_context
from .api_steps import MAX_FILES, ui_language

check_bp = Blueprint('check', __name__)
check_bp.register_error_handler(CodedError, handle_anki_error)

MAX_NAMES = 200
WIDEST = 1200


@check_bp.after_request
def never_kept(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def checked_file(file_id):
    file = owned_file(file_id)
    if get_file_extension(file['name']) not in CHECKED:
        raise CodedError('err_check_type', 'This kind of file cannot be checked', name=file['name'])
    return file


@check_bp.route('/check/upload', methods=['POST'])
def upload_checked():
    upload = request.files.get('file')
    name = upload.filename if upload else ''
    if not name or get_file_extension(name) not in CHECKED:
        raise CodedError('err_check_type', 'This kind of file cannot be checked', name=name)
    folder = current_app.config['UPLOAD_FOLDER']
    check_free_space(folder, request.content_length or 0)
    return api_response(data=register_upload(*save_uploaded_file(upload, folder)))


@check_bp.route('/check', methods=['POST'])
def check_file():
    data = json_body()
    file = checked_file(data.get('file_id'))
    given = data.get('password') if isinstance(data.get('password'), str) else ''
    password = given or checking.passwords.of(file['id'])
    context = Context('', ui_language(data))

    def work(_job, _uploads):
        result = checking.look(context, file, password)
        if password:
            checking.passwords.keep(file['id'], password)
        return {**result, 'file_id': file['id'], 'name': file['name']}

    return start_job('check', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id']])


@check_bp.route('/check/names', methods=['POST'])
def find_names():
    file = checked_file(json_body().get('file_id'))
    status, model = model_status()
    if status != 'ok':
        raise CodedError(STATUS_ERRORS.get(status, 'err_anki_llm_offline'), 'The language model is not ready', model=model)
    context = Context('')
    helper, shares = context.hold(personal_data.PersonalData()), []

    def report(part):
        shares.append(part)
        context.report(0.2 + 0.8 * sum(shares))

    def work(_job, _uploads):
        texts = checking.read_texts(context, file, checking.passwords.of(file['id']))
        context.report(0.2)
        phrases = really_there(helper.names(texts, report), texts)
        return {'names': [{'kind': kind, 'quote': phrase} for kind, phrase in phrases[:MAX_NAMES]], 'count': len(phrases)}

    return start_job('check', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id']])


@check_bp.route('/check/page/<file_id>/<int:page>', methods=['GET'])
def page_image(file_id, page):
    file = checked_file(file_id)
    width = min(WIDEST, max(60, request.args.get('w', 700, type=int)))
    try:
        with pymupdf.open(file['path']) as doc:
            if doc.needs_pass and not doc.authenticate(checking.passwords.of(file_id) or ''):
                raise CodedError('err_pdf_password', 'The PDF is protected with a password')
            if not 0 <= page < doc.page_count:
                raise CodedError('err_file_missing', 'File not found')
            zoom = min(4.0, width / max(1.0, doc[page].rect.width))
            image = doc[page].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes(output='jpeg', jpg_quality=82)
    except (RuntimeError, ValueError) as error:
        raise CodedError('err_check_failed', 'The file could not be checked') from error
    return send_file(io.BytesIO(image), mimetype='image/jpeg')


@check_bp.route('/check/clean', methods=['POST'])
def clean_files():
    data = json_body()
    given = data.get('files') if isinstance(data.get('files'), list) else []
    if len(given) > MAX_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_FILES)
    files, settings = [], []
    for entry in given:
        chosen = checked_choices(entry.get('chosen')) if isinstance(entry, dict) else {}
        if chosen:
            file = checked_file(entry.get('file_id'))
            files.append((file['path'], file['name']))
            settings.append({'id': file['id'], 'chosen': chosen, 'signed': entry.get('signed') is True})
    if not files:
        raise CodedError('err_check_nothing', 'Choose what to remove')
    steps = checked_steps([{'id': 'safe_copy', 'options': {'settings': {'files': settings}}}])
    job_id = step_jobs.launch(client_id(), steps, files, ui_language(data), label='check')
    return api_response(data={'job_id': job_id, 'status': 'processing'})
