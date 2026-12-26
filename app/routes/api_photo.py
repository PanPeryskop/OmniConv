import base64
import binascii
import os
import re

from flask import Blueprint, current_app, send_file

from ..services import abilities
from ..services.photo import work
from ..services.sound_models import SOUND_PACKS
from ..services.speech import SpeechService
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps
from ..services.worker import WorkerStopped
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.slots import heavy_slots, light_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, conversion_jobs, json_body, known
from .api_steps import owned_files, ui_language

photo_bp = Blueprint('photo', __name__)
photo_bp.register_error_handler(CodedError, handle_anki_error)

KINDS = ('background', 'erase', 'signature')
MAX_PATCHED = 60
MAX_MARKS = 8 * 1024 * 1024
PNG = b'\x89PNG\r\n\x1a\n'
COLOR = re.compile(r'#[0-9a-f]{6}', re.IGNORECASE)


def owned_photo(data):
    files = owned_files([data.get('file_id')])
    if not files:
        raise CodedError('err_no_file', 'Add a file first')
    return files[0]


def photo_job(job_id, stage):
    job = conversion_jobs.owned(job_id)
    if not job or job.get('stage') != stage or job.get('status') != 'completed':
        raise CodedError('err_file_missing', 'File not found')
    return job


def earlier_patches(data):
    job_ids = data.get('patches') if isinstance(data.get('patches'), list) else []
    if len(job_ids) > MAX_PATCHED:
        raise CodedError('err_photo_many', 'Too many changes', max=MAX_PATCHED)
    patches = []
    for job_id in job_ids:
        job = photo_job(job_id, 'photo_erase')
        if job['photo_of'] != data.get('file_id'):
            raise CodedError('err_photo_mask', 'The marked area does not fit this picture')
        patches += job['photo_patches']
    if not all(os.path.isfile(patch['path']) for patch in patches):
        raise CodedError('err_file_missing', 'File not found')
    return patches


def sent_marks(data):
    raw = data.get('marks')
    if not isinstance(raw, str) or not raw:
        return None
    if len(raw) > MAX_MARKS:
        raise CodedError('err_photo_mask', 'The marked area is too large')
    try:
        found = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as error:
        raise CodedError('err_photo_mask', 'The marked area could not be read') from error
    if not found.startswith(PNG):
        raise CodedError('err_photo_mask', 'The marked area could not be read')
    return found


def in_uploads(name):
    return os.path.join(os.path.abspath(current_app.config['UPLOAD_FOLDER']), name)


def start(stage, data, make, slots):
    file_id, worker, place = data.get('file_id'), SpeechService(), in_uploads('')

    def do(job):
        base = os.path.join(place, job['job_id'])
        task, images = make(base)
        try:
            found = work.run(task, worker.stopped, lambda share: job.update(progress=min(99, share * 100)))
        except WorkerStopped:
            return None
        job.update(photo_images=images, photo_of=file_id, photo_found=task.get('found'), photo_patches=found.pop('patches', []))
        return found

    return start_job(stage, worker, do, slots=slots, file_ids=[file_id])


@photo_bp.route('/photo/look', methods=['POST'])
def look_at_photo():
    data = json_body()
    source, _name = owned_photo(data)

    def make(base):
        images = {'view': f'{base}_view.png'}
        return {'work': 'look', 'source': source, **images}, images
    return start('photo_look', data, make, light_slots)


@photo_bp.route('/photo/background', methods=['POST'])
def find_background():
    data = json_body()
    source, patches = owned_photo(data)[0], earlier_patches(data)
    abilities.require(['background'])

    def make(base):
        images = {'mask': f'{base}_mask.png', 'front': f'{base}_front.jpg'}
        return {'work': 'find', 'source': source, 'patches': patches, 'model': SOUND_PACKS['background'].file('model.onnx'), 'found': f'{base}_found.png', **images}, images
    return start('photo_background', data, make, heavy_slots)


@photo_bp.route('/photo/erase', methods=['POST'])
def erase_from_photo():
    data = json_body()
    source, patches, marks = owned_photo(data)[0], earlier_patches(data), sent_marks(data)
    if not marks:
        raise CodedError('err_photo_mark_none', 'Nothing is marked')
    abilities.require(['erase'])

    def make(base):
        with open(f'{base}_marks.png', 'wb') as handle:
            handle.write(marks)
        images = {'over': f'{base}_over.png'}
        return {'work': 'erase', 'source': source, 'patches': patches, 'model': SOUND_PACKS['erase'].file('model.onnx'), 'marks': f'{base}_marks.png', 'base': base, **images}, images
    return start('photo_erase', data, make, heavy_slots)


@photo_bp.route('/photo/signature', methods=['POST'])
def lift_signature():
    data = json_body()
    source, _name = owned_photo(data)

    def make(base):
        images = {'ink': f'{base}_ink.png'}
        return {'work': 'sign', 'source': source, 'target': images['ink']}, images
    return start('photo_signature', data, make, light_slots)


@photo_bp.route('/photo/<job_id>/<any(view, mask, front, over, ink):name>', methods=['GET'])
def photo_image(job_id, name):
    job = conversion_jobs.owned(job_id)
    path = job and (job.get('photo_images') or {}).get(name)
    if not path or not os.path.isfile(path):
        raise CodedError('err_file_missing', 'File not found')
    return send_file(path, max_age=0)


@photo_bp.route('/photo/save', methods=['POST'])
def save_photo():
    data = json_body()
    source, name = owned_photo(data)
    kind, color = data.get('kind'), data.get('color')
    if not known(kind, KINDS):
        raise CodedError('err_steps_unknown', 'Unknown step')
    color = [int(color[place:place + 2], 16) for place in (1, 3, 5)] if isinstance(color, str) and COLOR.fullmatch(color) else None
    clear = kind == 'signature' or (kind == 'background' and not color)
    settings = {'kind': kind, 'color': color, 'format': 'jpg' if data.get('format') == 'jpg' and not clear else 'png', 'parts': ['photo'], 'patches': {}}
    files = [(source, name)]

    def add(part, path):
        settings['parts'].append(part)
        files.append((path, f'{part}.png'))

    if kind != 'signature':
        for number, patch in enumerate(earlier_patches(data)):
            settings['patches'][f'patch{number}'] = {'left': patch['left'], 'top': patch['top']}
            add(f'patch{number}', patch['path'])
    if kind == 'background':
        found = photo_job(data.get('found'), 'photo_background')
        if found['photo_of'] != data.get('file_id') or not os.path.isfile(found['photo_found']):
            raise CodedError('err_file_missing', 'File not found')
        add('found', found['photo_found'])
        marks = sent_marks(data)
        if marks:
            path = in_uploads(f'{generate_file_id()}_marks.png')
            with open(path, 'wb') as handle:
                handle.write(marks)
            add('marks', path)
    job_id = step_jobs.launch(client_id(), checked_steps([{'id': 'write_photo', 'options': {'settings': settings}}]), files, ui_language(data), title=name, label=kind)
    return api_response(data={'job_id': job_id, 'status': 'processing'})
