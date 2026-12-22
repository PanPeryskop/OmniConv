import os

from flask import Blueprint

from ..services import recipes as recipe_service
from ..services import steps as engine
from ..services.llm import LLMService
from ..services.recipes import Planner, recipes
from ..services.sound_models import SOUND_PACKS
from ..services.speech import SpeechService, speech_models
from ..services.step_jobs import night_start, step_jobs
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.local import is_local_request, local_only
from .api_anki import STATUS_ERRORS, handle_anki_error, require_model, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field, touch_file

steps_bp = Blueprint('steps', __name__)
steps_bp.register_error_handler(CodedError, handle_anki_error)

MAX_FILES = 200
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


def model_ready(name):
    if name == 'speech':
        return speech_models.usable() is not None
    if name in SOUND_PACKS:
        return SOUND_PACKS[name].ready()
    service = LLMService()
    model = service.ocr_model() if name == 'sight' else service.anki_model()
    return service.model_status(model, max_age=2) == 'ok'


def check_needs(steps):
    for name in engine.missing_parts(steps):
        if model_ready(name):
            continue
        if name in ('model', 'sight'):
            service = LLMService()
            model = service.ocr_model() if name == 'sight' else service.anki_model()
            raise CodedError(STATUS_ERRORS.get(service.model_status(model, max_age=2), 'err_anki_model_missing'), 'The model is not available', model=model)
        raise CodedError(f'err_{name}_model_missing', 'The model is not downloaded yet')


@steps_bp.route('/steps', methods=['GET'])
def list_steps():
    return api_response(data={
        'steps': [step.describe() for step in engine.STEPS.values() if not step.hidden], 'ready': recipe_service.ready_recipes(),
        'recipes': recipes.list(client_id()), 'night_starts_at': night_start(),
    })


@steps_bp.route('/steps/check', methods=['POST'])
def check_steps():
    data = json_body()
    steps, files = engine.checked_steps(data.get('steps')), owned_files(data.get('file_ids'))
    current, results = engine.expected_types(steps, extensions_of(files)) if files else (set(), set())
    return api_response(data={
        'steps': steps, 'results': sorted(current | results),
        'needs': [{'name': name, 'ready': model_ready(name)} for name in engine.missing_parts(steps)],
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
    require_model()
    planner = Planner()
    return start_job('plan', planner, lambda _job: planner.plan(wish, extensions_of(files)))


@steps_bp.route('/recipes', methods=['POST'])
def save_recipe():
    data = json_body()
    title = text_field(data, 'title', recipe_service.MAX_TITLE)
    if not title:
        raise CodedError('err_recipe_title', 'Give the recipe a name')
    recipe_id = recipes.save(client_id(), title, engine.checked_steps(data.get('steps')), data.get('id') if isinstance(data.get('id'), str) else None)
    return api_response(data={'id': recipe_id, 'recipes': recipes.list(client_id())})


@steps_bp.route('/recipes/<recipe_id>', methods=['DELETE'])
def delete_recipe(recipe_id):
    if not recipes.delete(recipe_id, client_id()):
        raise CodedError('err_library_missing', 'This item no longer exists')
    return api_response(data={'recipes': recipes.list(client_id())})


@steps_bp.route('/<any(speakers, voice):name>/status', methods=['GET'])
def pack_status(name):
    return api_response(data={**SOUND_PACKS[name].status(), 'can_download': is_local_request()})


@steps_bp.route('/<any(speakers, voice):name>/model', methods=['POST'])
@local_only
def download_pack(name):
    worker = SpeechService()

    def fetch(job):
        ready = SOUND_PACKS[name].download(lambda value: job.update(progress=min(99, value)), worker.stopped)
        return {'ready': True} if ready else None

    return start_job('sound_model', worker, fetch)
