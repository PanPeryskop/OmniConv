import os
import tempfile
from functools import partial

from flask import Blueprint, current_app, send_file

from ..services import abilities, clean_voice
from ..services import recipes as recipe_service
from ..services import steps as engine
from ..services.ocr.models import page_models
from ..services.recipes import Planner, recipes
from ..services.sound_models import SOUND_PACKS
from ..services.speech import SpeechService
from ..services.step_jobs import night_start, step_jobs
from ..services.translation.memory import glossaries
from ..services.worker import WorkerStopped, run_worker
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.local import is_local_request, local_only
from ..utils.slots import light_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field, touch_file

steps_bp = Blueprint('steps', __name__)
steps_bp.register_error_handler(CodedError, handle_anki_error)

MAX_FILES = 200
TRIAL_FILES = 2
MODEL_PACKS = {**SOUND_PACKS, 'ocr': page_models}
UI_LANGUAGES = ('en', 'pl', 'de', 'es')


def owned_files(file_ids):
    file_ids = list(dict.fromkeys(file_id for file_id in file_ids if isinstance(file_id, str))) if isinstance(file_ids, list) else []
    if len(file_ids) > MAX_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_FILES)
    files = []
    for file_id in file_ids:
        job = conversion_jobs.owned(file_id)
        path = job and job.get('input_path')
        if not path or not os.path.isfile(path):
            raise CodedError('err_file_missing', 'File not found')
        touch_file(file_id)
        files.append((path, job['original_filename']))
    return files


def extensions_of(files):
    return [os.path.splitext(name)[1].lstrip('.').lower() for _, name in files]


def ui_language(data):
    return data.get('ui_language') if data.get('ui_language') in UI_LANGUAGES else 'en'


def check_needs(steps):
    abilities.require(engine.missing_parts(steps))


@steps_bp.route('/steps', methods=['GET'])
def list_steps():
    return api_response(data={
        'steps': [step.describe() for step in engine.STEPS.values() if not step.hidden], 'ready': recipe_service.ready_recipes(),
        'recipes': recipes.list(client_id()), 'night_starts_at': night_start(), 'glossaries': glossaries.list(client_id()),
    })


@steps_bp.route('/steps/check', methods=['POST'])
def check_steps():
    data = json_body()
    steps, files = engine.checked_steps(data.get('steps')), owned_files(data.get('file_ids'))
    current, results = engine.expected_types(steps, extensions_of(files)) if files else (set(), set())
    return api_response(data={
        'steps': steps, 'results': sorted(current | results),
        'needs': [abilities.as_need(found, is_local_request()) for found in abilities.check(engine.missing_parts(steps))],
    })


@steps_bp.route('/steps/run', methods=['POST'])
def run_steps():
    data = json_body()
    steps, files = engine.checked_steps(data.get('steps')), owned_files(data.get('file_ids'))
    if any(engine.STEPS[step['id']].hidden for step in steps):
        raise CodedError('err_steps_unknown', 'Unknown step')
    if not files:
        raise CodedError('err_no_file', 'Add a file first')
    engine.expected_types(steps, extensions_of(files))
    check_needs(steps)
    if data.get('trial') is True and len(files) > TRIAL_FILES:
        steps[0]['trial'] = TRIAL_FILES
    title = text_field(data, 'recipe', recipe_service.MAX_TITLE)
    label = f'recipe:{title}' if title else steps[0]['id'] if len(steps) == 1 else f'many:{len(steps)}'
    job_id = step_jobs.launch(client_id(), steps, files, ui_language(data), label=label, tonight=data.get('tonight') is True)
    return api_response(data={'job_id': job_id, 'status': 'processing', 'starts_at': conversion_jobs[job_id].get('starts_at')})


@steps_bp.route('/steps/plan', methods=['POST'])
def plan_steps():
    data = json_body()
    wish, files = text_field(data, 'wish', recipe_service.MAX_WISH), owned_files(data.get('file_ids'))
    if not wish:
        raise CodedError('err_plan_empty', 'Write what you want to do')
    abilities.require(['model'])
    planner = Planner()
    return start_job('plan', planner, lambda _job: planner.plan(wish, extensions_of(files), [name for _path, name in files]))


@steps_bp.route('/recipes', methods=['POST'])
def save_recipe():
    data = json_body()
    title = text_field(data, 'title', recipe_service.MAX_TITLE)
    if not title:
        raise CodedError('err_recipe_title', 'Give the workflow a name')
    recipe_id = recipes.save(client_id(), title, engine.checked_steps(data.get('steps')), data.get('id') if isinstance(data.get('id'), str) else None)
    return api_response(data={'id': recipe_id, 'recipes': recipes.list(client_id())})


@steps_bp.route('/recipes/<recipe_id>', methods=['DELETE'])
def delete_recipe(recipe_id):
    if not recipes.delete(recipe_id, client_id()):
        raise CodedError('err_library_missing', 'This item no longer exists')
    return api_response(data={'recipes': recipes.list(client_id())})


@steps_bp.route('/<any(speakers, voice, unbend, clean, background, erase):name>/status', methods=['GET'])
def pack_status(name):
    return api_response(data={**SOUND_PACKS[name].status(), 'can_download': is_local_request()})


@steps_bp.route('/<any(speakers, voice, unbend, clean, background, erase):name>/model', methods=['POST'])
@local_only
def download_pack(name):
    worker = SpeechService()

    def fetch(job):
        ready = SOUND_PACKS[name].download(lambda value: job.update(progress=min(99, value)), worker.stopped)
        return {'ready': True} if ready else None

    return start_job('sound_model', worker, fetch)


@steps_bp.route('/models', methods=['GET'])
@local_only
def list_packs():
    return api_response(data={'models': [{'name': name, 'size': pack.status()['size']} for name, pack in MODEL_PACKS.items() if pack.ready()]})


@steps_bp.route('/models/<name>', methods=['DELETE'])
@local_only
def delete_pack(name):
    if name not in MODEL_PACKS:
        raise CodedError('err_file_missing', 'There is no such model')
    MODEL_PACKS[name].remove()
    return list_packs()


@steps_bp.route('/clean/preview', methods=['POST'])
def preview_clean_voice():
    data = json_body()
    path, _name = owned_files([data.get('file_id')])[0]
    strength = data.get('strength') if data.get('strength') in clean_voice.LIMITS else next(iter(clean_voice.LIMITS))
    abilities.require(['clean'])
    uploads, worker = str(current_app.config['UPLOAD_FOLDER']), SpeechService()

    def listen(job):
        sides = {side: os.path.join(uploads, f'{job["job_id"]}_{side}.wav') for side in ('before', 'after')}
        try:
            with tempfile.TemporaryDirectory(prefix='omniconv_preview_', ignore_cleanup_errors=True) as folder:
                found = clean_voice.preview(path, strength, folder, list(sides.values()), partial(run_worker, stopped=worker.stopped), worker.stopped)
        except WorkerStopped:
            return None
        job['preview_sounds'] = sides
        return found

    return start_job('clean_preview', worker, listen, slots=light_slots)


@steps_bp.route('/clean/preview/<job_id>/<any(before, after):side>', methods=['GET'])
def preview_sound(job_id, side):
    job = conversion_jobs.owned(job_id)
    path = job and job.get('preview_sounds', {}).get(side)
    if not path or not os.path.isfile(path):
        raise CodedError('err_file_missing', 'File not found')
    return send_file(path, conditional=True, max_age=0)
