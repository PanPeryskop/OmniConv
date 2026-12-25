import io
import os
import shutil
import tempfile

from flask import Blueprint, current_app, request, send_file

from ..services.comparing.describing import Describer
from ..services.comparing.files import COMPARABLE
from ..services.comparing.report import FORMATS, file_name, make
from ..services.comparing.rules import mirrored
from ..services.llm import LLMService
from ..services.reviews import reviews
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps, comparing
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import get_file_extension, save_uploaded_file
from ..utils.remote import check_free_space
from ..utils.ui_languages import UI_LANGUAGES
from .api_anki import STATUS_ERRORS, handle_anki_error, start_job
from .api_common import api_response, json_body, known, register_upload
from .api_documents import model_status, owned_file
from .api_steps import ui_language

compare_bp = Blueprint('compare', __name__)
compare_bp.register_error_handler(CodedError, handle_anki_error)


def checked_name(name):
    if get_file_extension(name) not in COMPARABLE:
        raise CodedError('err_compare_type', 'This file cannot be compared', name=name)


def comparison(review_id):
    review = reviews.load(review_id, client_id())
    if review.kind != comparing.KIND:
        raise CodedError('err_review_gone', 'This list no longer exists')
    return review


def model_state():
    status, model = model_status()
    if status != 'ok':
        return ''
    service = LLMService()
    return 'loaded' if service.resolve_model(model) in [key for key, _instance in service.loaded_instances() or []] else 'ready'


def shown(review):
    return api_response(data={**review.data, 'id': review.id, 'title': review.title, 'model': model_state()})


@compare_bp.route('/compare/upload', methods=['POST'])
def upload_compared():
    upload = request.files.get('file')
    checked_name(upload.filename if upload else '')
    folder = current_app.config['UPLOAD_FOLDER']
    check_free_space(folder, request.content_length or 0)
    return api_response(data=register_upload(*save_uploaded_file(upload, folder)))


@compare_bp.route('/compare', methods=['POST'])
def compare_files():
    data = json_body()
    files = [owned_file(data.get(side)) for side in ('left', 'right')]
    for file in files:
        checked_name(file['name'])
    steps = checked_steps([{'id': 'compare_files'}])
    job_id = step_jobs.launch(client_id(), steps, [(file['path'], file['name']) for file in files], ui_language(data), title=f'{files[0]["name"]} ↔ {files[1]["name"]}', label='compare_files')
    return api_response(data={'job_id': job_id, 'status': 'processing'})


@compare_bp.route('/compare/<review_id>', methods=['GET'])
def get_comparison(review_id):
    return shown(comparison(review_id))


@compare_bp.route('/compare/<review_id>/swap', methods=['POST'])
def swap_sides(review_id):
    review = comparison(review_id)
    reviews.keep_data(review_id, client_id(), mirrored(review.data), {'left': 'right', 'right': 'left'})
    return shown(comparison(review_id))


@compare_bp.route('/compare/<review_id>/describe', methods=['POST'])
def describe_changes(review_id):
    review, owner = comparison(review_id), client_id()
    status, model = model_status()
    if status != 'ok':
        raise CodedError(STATUS_ERRORS.get(status, 'err_anki_llm_offline'), 'The language model is not available', model=model)
    worker, language = Describer(), ui_language(json_body())

    def work(job):
        def report(share):
            job['progress'] = max(job['progress'], min(99, round(share * 100)))
        found, asked = worker.describe(review.data['changes'], language, report)
        with reviews.lock:
            data = reviews.load(review_id, owner).data
            if data.get('swaps', 0) == review.data.get('swaps', 0):
                for number, sentence in found.items():
                    data['changes'][number]['about'] = sentence
                data['described'] = True
                reviews.keep_data(review_id, owner, data)
        return {'described': len(found), 'asked': asked}

    return start_job('compare', worker, work)


@compare_bp.route('/compare/<review_id>/report', methods=['GET'])
def download_report(review_id):
    review, extension, language = comparison(review_id), request.args.get('format'), request.args.get('language')
    extension = extension if extension in FORMATS else FORMATS[0]
    language = language if known(language, UI_LANGUAGES) else review.language
    folder = tempfile.mkdtemp(dir=reviews.folder, prefix='report_')
    try:
        path = make(review.data, review.files, language, os.path.join(folder, f'report.{extension}'))
        with open(path, 'rb') as handle:
            data = handle.read()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=file_name(review.data, language, extension))
