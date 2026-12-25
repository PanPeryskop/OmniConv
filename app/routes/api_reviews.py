import io
import os
import shutil
import tempfile

from flask import Blueprint, current_app, request, send_file

from ..services import anki_view
from ..services.job_registry import registry
from ..services.reviews import ADAPTERS, PRIVATE, reviews
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import clean_filename, generate_file_id
from ..utils.ui_languages import UI_LANGUAGES
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, json_body, known, unique_output_base

reviews_bp = Blueprint('reviews', __name__)
reviews_bp.register_error_handler(CodedError, handle_anki_error)

MAX_CHANGES = 50000


def states(review, ids):
    return {'items': [{key: review.by_id[name][key] for key in ('id', 'state', 'answer')} for name in ids]}


@reviews_bp.before_request
def keep_private():
    if request.environ.get('omniconv.extension') and reviews.kind_of((request.view_args or {}).get('review_id'), client_id()) in PRIVATE:
        raise CodedError('err_access_local_only', 'Browser extensions cannot use this')


@reviews_bp.route('/reviews/<review_id>', methods=['GET'])
def get_review(review_id):
    review = reviews.load(review_id, client_id())
    return api_response(data={'id': review.id, 'kind': review.kind, 'title': review.title, 'notes': review.notes, 'items': review.items})


@reviews_bp.route('/reviews/<review_id>/items', methods=['POST'])
def change_items(review_id):
    changes = json_body().get('changes')
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise CodedError('err_review_change', 'This change cannot be saved')
    return api_response(data=states(*reviews.change(review_id, client_id(), changes)))


@reviews_bp.route('/reviews/<review_id>/accept', methods=['POST'])
def accept_certain(review_id):
    return api_response(data=states(*reviews.accept_certain(review_id, client_id())))


@reviews_bp.route('/reviews/<review_id>/items/<item_id>/place', methods=['GET'])
def item_place(review_id, item_id):
    return api_response(data=reviews.spot(review_id, client_id(), item_id, 'target' if request.args.get('side') == 'target' else 'place'))


@reviews_bp.route('/reviews/<review_id>/files/<file_id>/page/<int:page>', methods=['GET'])
def review_page(review_id, file_id, page):
    crop = [request.args.get(name, type=float) for name in ('x0', 'y0', 'x1', 'y1')]
    crop = anki_view.checked_crop(crop) if any(value is not None for value in crop) else None
    width = min(2400, max(60, request.args.get('w', 1200, type=int)))
    image = reviews.page(review_id, client_id(), file_id, page, width, crop)
    response = send_file(io.BytesIO(image), mimetype='image/png' if crop else 'image/jpeg')
    response.headers['Cache-Control'] = 'private, max-age=600'
    return response


@reviews_bp.route('/reviews/<review_id>/apply', methods=['POST'])
def apply_review(review_id):
    owner, outputs, language = client_id(), str(current_app.config['OUTPUT_FOLDER']), json_body().get('ui_language')
    review = reviews.load(review_id, owner)
    review.language = language if known(language, UI_LANGUAGES) else review.language
    apply, label = ADAPTERS[review.kind]

    def work(_job):
        with tempfile.TemporaryDirectory(dir=reviews.folder, prefix='apply_', ignore_cleanup_errors=True) as folder:
            made, name = apply(review, folder)
            stem, extension = os.path.splitext(clean_filename(name))
            path = unique_output_base(outputs, stem, '', (extension,)) + extension
            shutil.move(made, path)
        job_id = generate_file_id()
        registry.start(job_id, owner, 'steps', review.title, src=extension.lstrip('.'), dst=label)
        registry.complete(job_id, path)
        return {'job_id': job_id, 'filename': os.path.basename(path), 'unchecked': len(review.unchecked()), 'download_url': f'/api/jobs/{job_id}/download'}

    return start_job('review', None, work)
