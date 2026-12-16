import logging
import os
import threading

from flask import Blueprint, current_app, request
from werkzeug.utils import secure_filename

from ..services import anki_export, anki_source
from ..services.anki_cards import CARD_TYPES, LANGUAGES, MAX_COUNT, CardGenerator
from ..services.anki_source import AnkiError
from ..services.job_registry import registry
from ..services.llm import LLMService
from ..utils.client import client_id
from ..utils.file_handler import generate_file_id, get_file_extension
from .api_common import api_response, conversion_jobs, touch_file, unique_output_base
from .api_jobs import JOB_SUFFIX

logger = logging.getLogger(__name__)

anki_bp = Blueprint('anki', __name__)

MAX_TEXT = 1_000_000
MAX_SOURCES = 20
MAX_EXISTING = 1000
MAX_INSTRUCTIONS = 1000
PROGRESS_FIELDS = ('phase', 'cards_ready', 'cards_wanted', 'parts_seen', 'parts_total')
OCR_OPTIONS = ('ocr_engine', 'ocr_quality', 'ocr_script')
STATUS_ERRORS = {'llm_offline': 'err_anki_llm_offline', 'llm_model_missing': 'err_anki_model_missing'}
ERROR_STATUS = {'err_anki_llm_offline': 503, 'err_anki_model_missing': 503, 'err_file_missing': 404}


def failure(error):
    body = {'type': 'AnkiError', 'code': error.code, 'message': str(error), 'details': error.details}
    return api_response(error=body, success=False), ERROR_STATUS.get(error.code, 400)


@anki_bp.errorhandler(AnkiError)
def handle_anki_error(error):
    return failure(error)


def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def public_source(file_id):
    job = conversion_jobs[file_id]
    return {'file_id': file_id, 'filename': job['original_filename'], **anki_source.describe(job['anki'])}


def owned_source(file_id):
    job = conversion_jobs.owned(file_id)
    if not job or 'anki' not in job or not os.path.exists(job.get('input_path', '')):
        raise AnkiError('err_file_missing', 'File not found')
    return job


def add_source(path, filename, kind, chapters=None):
    material = anki_source.set_chapters(anki_source.extract(path, kind), chapters)
    file_id = generate_file_id()
    conversion_jobs[file_id] = {
        'status': 'uploaded', 'input_path': path, 'original_filename': filename, 'progress': 0,
        'file_type': 'image' if kind == 'image' else 'document', 'output_formats': [], 'anki': material,
    }
    touch_file(file_id)
    return public_source(file_id)


def source_from_upload(upload):
    filename = os.path.basename((upload.filename or '').replace('\\', '/')).strip()
    kind = anki_source.source_kind(filename)
    path = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.{get_file_extension(filename)}')
    upload.save(path)
    try:
        return add_source(path, filename, kind)
    except Exception:
        os.remove(path)
        raise


def source_from_job(job_id):
    job = registry.get(job_id, client_id()) if isinstance(job_id, str) else None
    path = job and job.get('output_path')
    if not job or job['status'] != 'completed' or not path or not os.path.isfile(path):
        raise AnkiError('err_file_missing', 'File not found')
    name = job.get('output_name') or os.path.basename(path)
    if job['kind'] == 'convert':
        name = JOB_SUFFIX.sub('', name)
    return add_source(path, name, anki_source.source_kind(name))


def source_from_file(file_id, chapters):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.isfile(job.get('input_path', '')):
        raise AnkiError('err_file_missing', 'File not found')
    name = job['original_filename']
    return add_source(job['input_path'], name, anki_source.source_kind(name), chapters)


@anki_bp.route('/anki/status', methods=['GET'])
def anki_status():
    model = LLMService.anki_model()
    return api_response(data={'status': LLMService().model_status(model, max_age=5), 'model': model})


@anki_bp.route('/anki/sources', methods=['POST'])
def create_source():
    upload = request.files.get('file')
    if upload and upload.filename:
        return api_response(data=source_from_upload(upload))
    data = json_body()
    if data.get('file_id'):
        return api_response(data=source_from_file(data['file_id'], data.get('chapters')))
    return api_response(data=source_from_job(data.get('job_id')))


@anki_bp.route('/anki/sources/<file_id>', methods=['GET'])
def get_source(file_id):
    owned_source(file_id)
    touch_file(file_id)
    return api_response(data=public_source(file_id))


def start_job(stage, worker, target, *args, input_path=None):
    job_id = generate_file_id()
    job = {'status': 'processing', 'job_id': job_id, 'stage': stage, 'progress': 0, 'anki_result': {}, '_worker': worker}
    if input_path:
        job['input_path'] = input_path
    conversion_jobs[job_id] = job

    def run():
        try:
            result = target(job, *args)
            if job.get('cancel_requested') or result is None:
                raise AnkiError('err_cancelled', 'Cancelled')
            job['anki_result'] = result
            job['progress'] = 100
            job['status'] = 'completed'
        except Exception as e:
            code = getattr(e, 'code', None)
            if not code:
                logger.exception('Anki %s job failed', stage)
            code = 'err_cancelled' if job.get('cancel_requested') else code or ('err_ocr_failed' if stage == 'ocr' else 'err_anki_failed')
            job['error_code'] = code
            job['error_details'] = getattr(e, 'details', {})
            job['status'] = 'cancelled' if code == 'err_cancelled' else 'failed'
        finally:
            job.pop('_worker', None)

    threading.Thread(target=run, name=f'anki-{stage}', daemon=True).start()
    return api_response(data={'job_id': job_id, 'status': 'processing'})


@anki_bp.route('/anki/sources/<file_id>/ocr', methods=['POST'])
def ocr_source(file_id):
    source = owned_source(file_id)
    if source['anki']['kind'] not in anki_source.OCR_KINDS:
        raise AnkiError('err_anki_format', 'OCR works only for PDF files and images', name=source['original_filename'], format=source['anki']['kind'].upper())
    options = json_body().get('options')
    options = {key: value for key, value in options.items() if key in OCR_OPTIONS and isinstance(value, str)} if isinstance(options, dict) else {}
    touch_file(file_id)
    state = {}

    def report(value):
        if 'job' in state:
            state['job']['progress'] = min(99, value)

    service = anki_source.ocr_service(report)

    def recognize(job):
        state['job'] = job
        material = anki_source.apply_ocr(source['anki'], source['input_path'], service, options)
        if material is None:
            return None
        source['anki'] = material
        touch_file(file_id)
        return {'source': public_source(file_id) if file_id in conversion_jobs else None}

    return start_job('ocr', service, recognize, input_path=source['input_path'])


def selected_material(material, picked):
    chapters = material['chapters']
    if not isinstance(picked, list) or not chapters:
        return material
    chosen = [chapter for index, chapter in enumerate(chapters) if index in picked]
    segments = [segment for segment in material['segments'] if any(c['start'] <= segment['unit'] <= c['end'] for c in chosen)]
    return {**material, 'chapters': chosen, 'segments': segments}


def generation_sources(data):
    picked = data.get('chapters') if isinstance(data.get('chapters'), dict) else {}
    file_ids = data.get('file_ids') if isinstance(data.get('file_ids'), list) else []
    if len(file_ids) > MAX_SOURCES:
        raise AnkiError('err_anki_too_many_files', 'Too many files', max=MAX_SOURCES)
    sources = []
    for file_id in dict.fromkeys(f for f in file_ids if isinstance(f, str)):
        job = owned_source(file_id)
        touch_file(file_id)
        status = anki_source.status_of(job['anki'])
        if status in ('needs_ocr', 'empty'):
            raise AnkiError(f'err_anki_{status}', 'The file has no text', name=job['original_filename'])
        sources.append({**selected_material(job['anki'], picked.get(file_id)), 'name': job['original_filename']})
    text = data.get('text') if isinstance(data.get('text'), str) else ''
    if len(text) > MAX_TEXT:
        raise AnkiError('err_anki_text_too_long', 'The text is too long', max=MAX_TEXT)
    pasted = anki_source.from_text(text)
    if pasted['segments']:
        name = str(data.get('text_name') or '').strip()[:120] or 'Pasted text'
        sources.append({**pasted, 'name': name})
    if not any(source['segments'] for source in sources):
        raise AnkiError('err_anki_no_material', 'Add a file or paste some text')
    return sources


def existing_cards(data):
    cards = data.get('existing') if isinstance(data.get('existing'), list) else []
    names = ('front', 'back', 'text', 'quote')
    return [{name: card[name][:2000] for name in names if isinstance(card.get(name), str)} for card in cards[:MAX_EXISTING] if isinstance(card, dict)]


@anki_bp.route('/anki/generate', methods=['POST'])
def generate_cards():
    data = json_body()
    card_type, language, count = data.get('card_type', 'basic'), data.get('language', 'auto'), data.get('count', 20)
    if card_type not in CARD_TYPES or language not in LANGUAGES:
        raise AnkiError('err_anki_options', 'Unknown card type or language')
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_COUNT:
        raise AnkiError('err_anki_count', 'Invalid number of cards', max=MAX_COUNT)
    sources = generation_sources(data)
    model = LLMService.anki_model()
    status = LLMService().model_status(model, max_age=2)
    if status != 'ok':
        raise AnkiError(STATUS_ERRORS[status], 'The flashcard model is not available', model=model)
    generator = CardGenerator()
    existing = existing_cards(data)
    instructions = data['instructions'][:MAX_INSTRUCTIONS] if isinstance(data.get('instructions'), str) else ''

    def generate(job):
        def report(**values):
            job.update(values)
            if job.get('cards_wanted'):
                job['progress'] = job['cards_ready'] * 100 // job['cards_wanted']

        generator.on_progress = report
        return generator.generate(sources, card_type, language, count, existing, instructions)

    return start_job('generate', generator, generate)


@anki_bp.route('/anki/jobs/<job_id>', methods=['GET'])
def job_state(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or 'anki_result' not in job:
        raise AnkiError('err_file_missing', 'Job not found')
    status = job['status']
    if status == 'processing' and job.get('cancel_requested'):
        status = 'cancelled'
    data = {'job_id': job_id, 'stage': job['stage'], 'status': status, 'progress': job['progress'], **{key: job[key] for key in PROGRESS_FIELDS if key in job}}
    if status == 'completed':
        data['result'] = job['anki_result']
    elif status == 'failed':
        data['error'] = {'code': job['error_code'], 'details': job['error_details']}
    return api_response(data=data)


@anki_bp.route('/anki/jobs/<job_id>/finish', methods=['POST'])
def finish_job(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or 'anki_result' not in job:
        raise AnkiError('err_file_missing', 'Job not found')
    worker = job.get('_worker')
    if job.get('cards_ready') and isinstance(worker, CardGenerator):
        worker.finish()
        return api_response(data={'finishing': True})
    return api_response(data={'finishing': False})


@anki_bp.route('/anki/export', methods=['POST'])
def export_cards():
    data = json_body()
    file_format = data.get('format', 'apkg')
    if file_format not in anki_export.FORMATS:
        raise AnkiError('err_anki_options', 'Unknown export format')
    cards = anki_export.checked_cards(data.get('cards'))
    title = anki_export.deck_title(data.get('deck_name'))
    base = secure_filename(title) or 'fiszki'
    path = unique_output_base(str(current_app.config['OUTPUT_FOLDER']), base, 'anki', ('.apkg', '.csv')) + f'.{file_format}'
    anki_export.WRITERS[file_format](path, title, cards, str(data.get('ui_language') or 'en'), data.get('by_chapter') is True)
    job_id = generate_file_id()
    registry.start(job_id, client_id(), 'anki', title, dst=file_format)
    registry.complete(job_id, path)
    return api_response(data={'job_id': job_id, 'filename': os.path.basename(path), 'count': len(cards), 'download_url': f'/api/jobs/{job_id}/download'})
