import json
import os
import shutil

from flask import Blueprint, current_app, request

from ..services.job_registry import registry
from ..services.pile.gather import KINDS
from ..services.pile.run import KIND
from ..services.pile.write import checked_state, write_all
from ..services.reviews import reviews
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps
from ..services.steps.core import Context
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import clean_filename, generate_file_id, get_file_extension, save_uploaded_file
from ..utils.remote import check_free_space
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, json_body, register_upload, unique_output_base
from .api_documents import run_in_context
from .api_steps import owned_files, ui_language

pile_bp = Blueprint('pile', __name__)
pile_bp.register_error_handler(CodedError, handle_anki_error)

WORDS = {'en': 'Document', 'pl': 'Dokument', 'de': 'Dokument', 'es': 'Documento'}


@pile_bp.after_request
def never_kept(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def checked_kind(name):
    if get_file_extension(name) not in KINDS:
        raise CodedError('err_pile_type', 'This file is not a scan', name=name)


def owned_pile(review_id):
    review = reviews.load(review_id, client_id())
    if review.kind != KIND:
        raise CodedError('err_review_gone', 'This pile no longer exists')
    return review


@pile_bp.route('/pile/upload', methods=['POST'])
def upload_scan():
    upload = request.files.get('file')
    checked_kind(upload.filename if upload else '')
    folder = current_app.config['UPLOAD_FOLDER']
    check_free_space(folder, request.content_length or 0)
    return api_response(data=register_upload(*save_uploaded_file(upload, folder)))


@pile_bp.route('/pile/read', methods=['POST'])
def read_pile():
    data = json_body()
    files = owned_files(data.get('file_ids'))
    if not files:
        raise CodedError('err_file_missing', 'Choose files')
    for _path, name in files:
        checked_kind(name)
    job_id = step_jobs.launch(client_id(), checked_steps([{'id': 'split_pile'}]), files, ui_language(data), label='pile')
    return api_response(data={'job_id': job_id, 'status': 'processing'})


@pile_bp.route('/pile/<review_id>', methods=['GET'])
def get_pile(review_id):
    review = owned_pile(review_id)
    return api_response(data={'id': review.id, 'title': review.title, 'notes': review.notes, **review.data})


def keep_state(review, given):
    state = checked_state(given, len(review.data['pages']))
    reviews.keep_data(review.id, review.owner, {**review.data, 'state': state})
    return state


@pile_bp.route('/pile/<review_id>', methods=['PUT'])
def change_pile(review_id):
    keep_state(owned_pile(review_id), json_body().get('state'))
    return api_response(data={'saved': True})


@pile_bp.route('/pile/<review_id>/save', methods=['POST'])
def save_pile(review_id):
    review, data, owner, outputs = owned_pile(review_id), json_body(), client_id(), str(current_app.config['OUTPUT_FOLDER'])
    state, language = keep_state(review, data.get('state')), ui_language(data)
    context = Context('', language)

    def work(_job, _uploads):
        layer = None
        if data.get('layer') is True:
            with open(reviews.file(review.id, owner, 'layer')[0], encoding='utf-8') as handle:
                layer = json.load(handle)
        made, name, summary = write_all(reviews.file(review.id, owner, 'stack')[0], state, context.folder, review.title, WORDS.get(language, WORDS['en']), context, layer)
        stem, extension = os.path.splitext(clean_filename(name))
        path = unique_output_base(outputs, stem, '', (extension,)) + extension
        shutil.move(made, path)
        job_id = generate_file_id()
        registry.start(job_id, owner, 'steps', review.title, src='pdf', dst='pile')
        registry.complete(job_id, path)
        return {**summary, 'job_id': job_id, 'filename': os.path.basename(path), 'size': os.path.getsize(path), 'download_url': f'/api/jobs/{job_id}/download'}

    return start_job('pile', context, run_in_context(context, work), slots=heavy_slots)
