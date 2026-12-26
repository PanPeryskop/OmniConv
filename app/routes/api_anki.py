import io
import logging
import os
import re
import threading
from urllib.parse import urlsplit

from flask import Blueprint, current_app, request, send_file
from werkzeug.utils import secure_filename

from ..services import anki_export, anki_source, anki_view, anki_visual, speech
from ..services.anki_cards import MAX_COUNT, MODES, CardGenerator
from ..services.anki_prompts import ACTIONS, CARD_TYPES, LANGUAGES
from ..services.anki_text import locate
from ..services.anki_decks import decks
from ..services.anki_similar import RepeatFinder
from ..utils.exceptions import CodedError, error_code_of
from ..services.doc_index import document_index
from ..services.job_registry import registry
from ..services.library import library
from ..services.scheduler import drop_old_indexes
from ..services.llm import LLMService
from ..services.search_models import search_models
from ..utils.client import client_id
from ..utils.file_handler import after_save, generate_file_id, get_file_extension
from ..utils.local import is_local_request, local_only
from ..utils.slots import heavy_slots
from .api_common import api_response, conversion_jobs, json_body, known, output_name, text_field, touch_file, unique_output_base

logger = logging.getLogger(__name__)

anki_bp = Blueprint('anki', __name__)

MAX_TEXT = 1_000_000
MAX_SOURCES = 20
MAX_LIBRARY_FILES = 50
MAX_EXISTING = 3000
MAX_INSTRUCTIONS = 1000
PROGRESS_FIELDS = ('phase', 'cards_ready', 'cards_wanted', 'parts_seen', 'parts_total', 'parts_done', 'answer', 'queued', 'heard')
FAILURES = {'ocr': 'err_ocr_failed', 'chat': 'err_chat_failed', 'speech': 'err_speech_failed', 'speech_model': 'err_speech_download', 'search_model': 'err_search_model_download', 'note': 'err_note_failed', 'plan': 'err_plan_failed', 'study': 'err_study_failed', 'live': 'err_live_failed', 'lecture': 'err_lecture_failed', 'compare': 'err_compare_failed', 'table': 'err_table_failed', 'private': 'err_private_failed', 'review': 'err_review_failed', 'form': 'err_form_failed', 'invoices': 'err_invoice_failed', 'letters': 'err_letter_failed', 'sound_model': 'err_sound_model_download', 'page_model': 'err_page_model_download', 'check': 'err_check_failed', 'pile': 'err_pile_failed', **dict.fromkeys(('photo_look', 'photo_background', 'photo_erase', 'photo_signature'), 'err_photo_failed'), 'gather': 'err_gather_failed'}
MAX_PARTS = 5000
MAX_CLIP = 4000
SHORTEST_CLIP = 12
CLIP_CHARS = 200
MAX_CLIP_CARDS = 5
OCR_OPTIONS = ('ocr_engine', 'ocr_quality', 'ocr_script')
STATUS_ERRORS = {'llm_offline': 'err_anki_llm_offline', 'llm_model_missing': 'err_anki_model_missing'}
ERROR_STATUS = {
    'err_need_lm_offline': 503, 'err_need_lm_missing': 503, 'err_need_model_missing': 503, 'err_need_weak': 503,
    'err_anki_llm_offline': 503, 'err_anki_model_missing': 503, 'err_file_missing': 404, 'err_library_missing': 404, 'err_live_missing': 404, 'err_review_gone': 404, 'err_pdf_password': 423,
}


def failure(error):
    body = {'type': 'CodedError', 'code': error.code, 'message': str(error), 'details': error.details}
    return api_response(error=body, success=False), ERROR_STATUS.get(error.code, 400)


@anki_bp.errorhandler(CodedError)
def handle_anki_error(error):
    return failure(error)


def public_source(file_id):
    job = conversion_jobs[file_id]
    return {'file_id': file_id, 'filename': job['original_filename'], **anki_source.describe(job['anki'])}


def source_job(path, filename, material):
    return {
        'status': 'uploaded', 'input_path': path, 'original_filename': filename, 'progress': 0,
        'file_type': 'image' if material['kind'] == 'image' else 'document', 'output_formats': [], 'anki': material,
    }


def restore_source(file_id):
    saved = (decks.source(file_id, client_id()) or library.source(file_id, client_id())) if isinstance(file_id, str) else None
    if saved:
        conversion_jobs[file_id] = source_job(saved['path'], saved['name'], saved['material'])
    return conversion_jobs.owned(file_id)


def owned_source(file_id):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.exists(job.get('input_path', '')):
        job = restore_source(file_id)
    if not job or 'anki' not in job or not os.path.exists(job.get('input_path', '')):
        raise CodedError('err_file_missing', 'File not found')
    return job


def keep_change(file_id, source):
    library.refresh(file_id, source)
    document_index.forget(file_id)
    touch_file(file_id)


def add_source(path, filename, kind, chapters=None):
    path, material = anki_source.open_source(path, kind)
    return keep_source(path, filename, anki_source.set_chapters(material, chapters))


def keep_source(path, filename, material):
    file_id = generate_file_id()
    conversion_jobs[file_id] = source_job(path, filename, material)
    touch_file(file_id)
    return public_source(file_id)


def source_from_upload(upload):
    filename = os.path.basename((upload.filename or '').replace('\\', '/')).strip()
    kind = anki_source.source_kind(filename)
    path = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.{get_file_extension(filename)}')
    upload.save(path)
    after_save(path)
    try:
        return add_source(path, filename, kind)
    except Exception:
        os.remove(path)
        raise


def safe_name(title):
    return ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', title).split())[:120].strip()


def keep_text(title, text):
    path = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.md')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return add_source(path, f'{safe_name(title) or "Video"}.md', 'md')


def source_from_job(job_id):
    job = registry.get(job_id, client_id()) if isinstance(job_id, str) else None
    path = job and job.get('output_path')
    if not job or job['status'] != 'completed' or not path or not os.path.isfile(path):
        raise CodedError('err_file_missing', 'File not found')
    name = output_name(job.get('output_name') or path, job['kind'], job['title'])
    return add_source(path, name, anki_source.source_kind(name))


def source_from_file(file_id, chapters):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.isfile(job.get('input_path', '')):
        raise CodedError('err_file_missing', 'File not found')
    name = job['original_filename']
    if 'anki' in job:
        return keep_source(job['input_path'], name, job['anki'])
    return add_source(job['input_path'], name, anki_source.source_kind(name), chapters)


@anki_bp.route('/anki/status', methods=['GET'])
def anki_status():
    status, model = LLMService().chosen_status(LLMService.anki_model, max_age=5)
    return api_response(data={'status': status, 'model': model})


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
    cues = conversion_jobs[file_id]['anki'].get('cues') if request.args.get('cues') else None
    return api_response(data={**public_source(file_id), **({'cues': [[round(cue['start'], 1), cue['text']] for cue in cues]} if cues else {})})


def start_job(stage, worker, target, *args, input_path=None, deck=None, details=None, slots=None, file_ids=()):
    job_id = generate_file_id()
    job = {'status': 'processing', 'job_id': job_id, 'stage': stage, 'progress': 0, 'anki_result': {}, '_worker': worker, 'source_file_ids': list(file_ids)}
    if input_path:
        job['input_path'] = input_path
    conversion_jobs[job_id] = job
    owner = client_id()
    if deck:
        registry.forget_deck_runs(owner, deck['id'])
        registry.start(job_id, owner, 'anki', deck['title'], src=deck['id'], dst='cards')

    def run():
        entered = False
        try:
            if slots:
                entered = slots.enter(lambda: job.get('cancel_requested'), lambda position: job.update(queued=True))
                job.pop('queued', None)
                if not entered:
                    raise CodedError('err_cancelled', 'Cancelled')
            result = target(job, *args)
            if job.get('cancel_requested') or result is None:
                raise CodedError('err_cancelled', 'Cancelled')
            job['anki_result'] = result
            if deck:
                decks.attach(deck['id'], owner, job_id, result)
                registry.complete(job_id, None)
            job['progress'] = 100
            job['status'] = 'completed'
        except Exception as e:
            code = getattr(e, 'code', None)
            if not code:
                logger.exception('Anki %s job failed', stage)
            code = 'err_cancelled' if job.get('cancel_requested') else error_code_of(e, FAILURES.get(stage, 'err_anki_failed'))
            job['error_code'] = code
            job['error_details'] = getattr(e, 'details', {})
            job['status'] = 'cancelled' if code == 'err_cancelled' else 'failed'
            if deck:
                registry.fail(job_id, error_code=code, cancelled=code == 'err_cancelled')
        finally:
            if entered:
                slots.leave()
            job.pop('_worker', None)

    threading.Thread(target=run, name=f'anki-{stage}', daemon=True).start()
    return api_response(data={'job_id': job_id, 'status': 'processing', **(details or {})})


@anki_bp.route('/anki/sources/<file_id>/ocr', methods=['POST'])
def ocr_source(file_id):
    source = owned_source(file_id)
    if source['anki']['kind'] not in anki_source.OCR_KINDS:
        raise CodedError('err_anki_format', 'OCR works only for PDF files and images', name=source['original_filename'], format=source['anki']['kind'].upper())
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
        keep_change(file_id, source)
        return {'source': public_source(file_id) if file_id in conversion_jobs else None}

    return start_job('ocr', service, recognize, input_path=source['input_path'], slots=heavy_slots)


def recognized_job(file_id):
    source = owned_source(file_id)
    if source['anki']['kind'] != 'speech':
        raise CodedError('err_anki_format', 'This file is not a recording', name=source['original_filename'], format=source['anki']['kind'].upper())
    return source


@anki_bp.route('/anki/sources/<file_id>/speech', methods=['POST'])
def transcribe_source(file_id):
    source, data = recognized_job(file_id), json_body()
    language = data.get('language') if known(data.get('language'), speech.LANGUAGES) else 'auto'
    if not speech.speech_models.usable():
        raise CodedError('err_speech_model_missing', 'The speech model is not downloaded yet')
    helpers = [owned_source(other) for other in (data.get('file_ids') or [])[:MAX_SOURCES] if other != file_id] if isinstance(data.get('file_ids'), list) else []
    hint = speech.hint_from(segment['text'] for other in helpers if other['anki']['kind'] != 'speech' for segment in other['anki']['segments'])
    touch_file(file_id)
    service = speech.SpeechService()
    sound_path = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.m4a')

    def listen(job):
        service.on_progress = lambda **values: job.update(values)
        try:
            found = service.transcribe(source['input_path'], language, hint)
            sound = speech.compact_sound(source['input_path'], sound_path, service.stopped)
        except speech.SpeechCancelled:
            return None
        source['anki'] = anki_source.apply_speech(source['anki'], found)
        source['input_path'] = sound
        keep_change(file_id, source)
        return {'source': public_source(file_id) if file_id in conversion_jobs else None}

    return start_job('speech', service, listen, input_path=source['input_path'], slots=heavy_slots)


@anki_bp.route('/anki/sources/<file_id>/sound', methods=['GET'])
def source_sound(file_id):
    source = recognized_job(file_id)
    touch_file(file_id)
    return send_file(source['input_path'], conditional=True, max_age=0)


@anki_bp.route('/speech/status', methods=['GET'])
def speech_status():
    return api_response(data={**speech.speech_models.status(), 'can_download': is_local_request()})


@anki_bp.route('/speech/model', methods=['POST'])
@local_only
def download_speech_model():
    worker = speech.SpeechService()

    def fetch(job):
        ready = speech.speech_models.download(lambda value: job.update(progress=min(99, value)), worker.stopped)
        return {'ready': True} if ready else None

    return start_job('speech_model', worker, fetch)


@anki_bp.route('/search/status', methods=['GET'])
def search_status():
    return api_response(data={**search_models.status(), 'can_download': is_local_request()})


@anki_bp.route('/search/model', methods=['POST'])
@local_only
def download_search_models():
    worker = speech.SpeechService()

    def fetch(job):
        ready = search_models.download(lambda value: job.update(progress=min(99, value)), worker.stopped)
        return {'ready': True} if ready else None

    return start_job('search_model', worker, fetch)


@anki_bp.route('/anki/sources/<file_id>/topics', methods=['POST'])
def find_topics(file_id):
    source = owned_source(file_id)
    if not anki_source.can_split(source['anki']):
        raise CodedError('err_anki_topics_failed', 'This file cannot be split into topics')
    require_model()
    touch_file(file_id)
    generator = CardGenerator()

    def split(job):
        generator.on_progress = lambda **values: job.update(values)
        material = source['anki']
        topics = generator.find_topics({**material, 'name': source['original_filename']})
        source['anki'] = {**material, 'chapters': topics, 'topics': True}
        keep_change(file_id, source)
        return {'source': public_source(file_id) if file_id in conversion_jobs else None}

    return start_job('topics', generator, split, input_path=source['input_path'])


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
    if len(file_ids) > MAX_LIBRARY_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_LIBRARY_FILES)
    sources = []
    for file_id in dict.fromkeys(f for f in file_ids if isinstance(f, str)):
        job = owned_source(file_id)
        touch_file(file_id)
        status = anki_source.status_of(job['anki'])
        if status in ('needs_ocr', 'needs_speech', 'empty'):
            raise CodedError(f'err_anki_{status}', 'The file has no text', name=job['original_filename'])
        sources.append({**selected_material(job['anki'], picked.get(file_id)), 'name': job['original_filename'], 'id': file_id, 'path': job['input_path']})
    text = data.get('text') if isinstance(data.get('text'), str) else ''
    if len(text) > MAX_TEXT:
        raise CodedError('err_anki_text_too_long', 'The text is too long', max=MAX_TEXT)
    pasted = anki_source.from_text(text)
    if pasted['segments']:
        name = str(data.get('text_name') or '').strip()[:120] or 'Pasted text'
        sources.append({**pasted, 'name': name})
    if not any(source['segments'] for source in sources):
        raise CodedError('err_anki_no_material', 'Add a file or paste some text')
    return sources


def ids_of(sources):
    return [source['id'] for source in sources if 'id' in source]


def existing_cards(data):
    cards = data.get('existing') if isinstance(data.get('existing'), list) else []
    names = ('front', 'back', 'text', 'quote')
    return [{
        **{name: card[name][:2000] for name in names if isinstance(card.get(name), str)},
        'source': {key: card['source'].get(key) for key in ('file', 'unit')} if isinstance(card.get('source'), dict) else {},
    } for card in cards[:MAX_EXISTING] if isinstance(card, dict)]


def require_model():
    status, model = LLMService().chosen_status(LLMService.anki_model, max_age=2)
    if status != 'ok':
        raise CodedError(STATUS_ERRORS[status], 'The flashcard model is not available', model=model)


@anki_bp.route('/anki/generate', methods=['POST'])
def generate_cards():
    data = json_body()
    card_type, language, count = data.get('card_type', 'basic'), data.get('language', 'auto'), data.get('count', 20)
    mode, only_gaps = data.get('mode', 'thorough'), data.get('only_gaps') is True
    reverse, visuals, occlusions = data.get('reverse') is True, data.get('visuals') is True, data.get('occlusions') is True
    if not known(card_type, CARD_TYPES) or not known(language, LANGUAGES) or not known(mode, MODES):
        raise CodedError('err_anki_options', 'Unknown card type or language')
    if count == 'auto' or only_gaps:
        count = None
    elif not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_COUNT:
        raise CodedError('err_anki_count', 'Invalid number of cards', max=MAX_COUNT)
    sources = generation_sources(data)
    require_model()
    generator = CardGenerator()
    done = [part for part in data['done'][:MAX_PARTS] if isinstance(part, str)] if isinstance(data.get('done'), list) else []
    existing = existing_cards(data)
    instructions = data['instructions'][:MAX_INSTRUCTIONS] if isinstance(data.get('instructions'), str) else ''

    def generate(job):
        def report(**values):
            job.update(values)
            if job.get('cards_wanted'):
                job['progress'] = min(99, job['cards_ready'] * 100 // job['cards_wanted'])
            elif job.get('parts_total'):
                job['progress'] = min(95, job.get('parts_seen', 0) * 95 // job['parts_total'])
            registry.progress(job['job_id'], job['progress'])

        generator.on_progress = report
        return generator.generate(sources, card_type, language, count, existing, instructions, mode, done, only_gaps, reverse, visuals, occlusions)

    deck = decks.owned(data['deck_id'], client_id()) if isinstance(data.get('deck_id'), str) else None
    return start_job('generate', generator, generate, deck=deck, file_ids=ids_of(sources))


def card_passages(card):
    source = card.get('source') if isinstance(card.get('source'), dict) else {}
    quote = card['quote'] if isinstance(card.get('quote'), str) else ''
    if isinstance(source.get('file_id'), str) and (conversion_jobs.owned(source['file_id']) or restore_source(source['file_id'])):
        job = owned_source(source['file_id'])
        passages = [{
            'file': job['original_filename'], 'file_id': source['file_id'], 'page': segment['page'], 'unit': segment['unit'],
            'chapter': str(source.get('chapter') or ''), 'text': segment['text'],
        } for segment in job['anki']['segments'] if segment['unit'] == source.get('unit')]
        if passages and locate(quote, passages):
            return passages
    text = '\n'.join(value for value in (quote, *(card.get(name) for name in ('front', 'back', 'text'))) if isinstance(value, str) and value.strip())
    return [{**{key: source.get(key) for key in ('file', 'file_id', 'page', 'unit')}, 'chapter': str(source.get('chapter') or ''), 'text': text[:5000]}]


@anki_bp.route('/anki/card', methods=['POST'])
def revise_card():
    data = json_body()
    card, action, language = data.get('card'), data.get('action'), data.get('language', 'auto')
    if not known(action, ACTIONS) or not known(language, LANGUAGES) or anki_export.checked_card(card) is None:
        raise CodedError('err_anki_options', 'Unknown action or incomplete card')
    require_model()
    passages, generator = card_passages(card), CardGenerator()
    return start_job('card', generator, lambda job: {'cards': generator.revise(card, action, language, passages)})


@anki_bp.route('/anki/clips', methods=['POST'])
def clip_card():
    data, owner = json_body(), client_id()
    text, title, deck = text_field(data, 'text', MAX_CLIP), text_field(data, 'title', 200), text_field(data, 'deck', 100) or 'OmniConv'
    url = anki_export.web_address(data.get('page_url'))
    if len(text) < SHORTEST_CLIP:
        raise CodedError('err_anki_clip_short', 'Select at least a few words')
    known = decks.clipped(owner, url, text)
    if known:
        return api_response(data={'cards': known, 'known': True, 'deck_id': decks.clips_deck(owner)['id']})
    require_model()
    generator, name = CardGenerator(), title or urlsplit(url).netloc or deck
    sources = [{**anki_source.from_text(text), 'name': name}]

    def make(_job):
        made = generator.generate(sources, 'basic', 'auto', min(MAX_CLIP_CARDS, 1 + len(text) // CLIP_CHARS))['cards']
        cards = [{**card, 'clip': text, 'source': {'file': name, 'page': None, 'chapter': '', **({'url': url} if url else {})}} for card in made]
        generator.check_cancelled()
        return {'cards': cards, 'deck_id': decks.add_clips(owner, deck, cards)}

    return start_job('clip', generator, make)


@anki_bp.route('/anki/similar', methods=['POST'])
def find_similar():
    given = json_body().get('cards')
    cards = [{
        name: card[name][:2000] for name in ('front', 'back', 'text') if isinstance(card.get(name), str)
    } if isinstance(card, dict) else {} for card in (given if isinstance(given, list) else [])[:MAX_EXISTING]]
    if len(cards) < 2:
        raise CodedError('err_anki_options', 'Give at least two cards')
    require_model()
    finder = RepeatFinder()

    def find(job):
        finder.on_progress = lambda **values: job.update(values)
        return finder.find(cards)

    return start_job('similar', finder, find)


@anki_bp.route('/anki/sources/<file_id>/place', methods=['GET'])
def source_place(file_id):
    job = owned_source(file_id)
    touch_file(file_id)
    unit, kind = request.args.get('unit', 1, type=int), job['anki']['kind']
    return api_response(data={
        'visual': kind in anki_source.OCR_KINDS, 'page': unit if kind == 'pdf' else None, 'pages': job['anki']['pages'],
        'time': next((segment.get('time') for segment in job['anki']['segments'] if segment['unit'] == unit), None),
        **anki_view.excerpt(job['anki']['segments'], unit, request.args.get('quote', '')),
    })


@anki_bp.route('/anki/sources/<file_id>/graphics/<int:page>', methods=['GET'])
def source_graphics(file_id, page):
    job = owned_source(file_id)
    kind = job['anki']['kind']
    if kind not in anki_source.OCR_KINDS:
        raise CodedError('err_file_missing', 'This file has no pages')
    crops = [[0, 0, 1, 1]] if kind == 'image' else anki_visual.graphics(job['input_path'], anki_view.page_number(kind, page))
    return api_response(data={'crops': crops, 'pages': job['anki']['pages'] or 1})


@anki_bp.route('/anki/sources/<file_id>/page/<int:page>', methods=['GET'])
def source_page(file_id, page):
    job = owned_source(file_id)
    if job['anki']['kind'] not in anki_source.OCR_KINDS:
        raise CodedError('err_file_missing', 'This file has no pages')
    crop = [request.args.get(name, type=float) for name in ('x0', 'y0', 'x1', 'y1')]
    crop = anki_view.checked_crop(crop) if any(value is not None for value in crop) else None
    width = min(1600, max(60, request.args.get('w', 1100, type=int)))
    index = anki_view.page_number(job['anki']['kind'], page)
    image = anki_view.render_page(job['input_path'], index, width, request.args.get('quote', '')[:500], crop)
    response = send_file(io.BytesIO(image), mimetype='image/png' if crop else 'image/jpeg')
    response.headers['Cache-Control'] = 'private, max-age=600'
    return response


@anki_bp.route('/anki/sources/<file_id>/labels', methods=['POST'])
def find_labels(file_id):
    source, data = owned_source(file_id), json_body()
    kind, crop, page = source['anki']['kind'], anki_view.checked_crop(data.get('crop')), data.get('page')
    if kind not in anki_source.OCR_KINDS or not crop or not isinstance(page, int) or isinstance(page, bool):
        raise CodedError('err_anki_options', 'Choose a picture first')
    language = data.get('language') if known(data.get('language'), LANGUAGES) else 'auto'
    model = LLMService.anki_model()
    sees = LLMService().model_status(model, max_age=2) == 'ok' and LLMService().sees_images(model) is not False
    touch_file(file_id)
    generator, path, index = CardGenerator(), source['input_path'], anki_view.page_number(kind, page)

    def find(job):
        generator.on_progress = lambda **values: job.update(values)
        title, labels = generator.choose_labels(path, index, crop, language, anki_source.ocr_service(lambda *_: None), sees)
        return {'title': title, 'labels': labels}

    return start_job('labels', generator, find, input_path=path)


def with_images(cards):
    if not isinstance(cards, list):
        return cards
    return [{**card, 'image': card_image(card['image'])} if isinstance(card, dict) and card.get('image') else card for card in cards]


def card_image(image):
    crop = anki_view.checked_crop(image.get('crop')) if isinstance(image, dict) else None
    if not crop or not isinstance(image.get('file_id'), str) or not isinstance(image.get('page'), int):
        return None
    job = owned_source(image['file_id'])
    if job['anki']['kind'] not in anki_source.OCR_KINDS:
        return None
    data = anki_view.render_page(job['input_path'], anki_view.page_number(job['anki']['kind'], image['page']), anki_view.CROP_WIDTH, crop=crop)
    return {'data': data, 'side': 'front' if image.get('side') == 'front' else 'back'}


@anki_bp.route('/anki/jobs/<job_id>', methods=['GET'])
def job_state(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or 'anki_result' not in job:
        result = decks.result(job_id, client_id())
        if result is None:
            raise CodedError('err_file_missing', 'Job not found')
        return api_response(data={'job_id': job_id, 'stage': 'generate', 'status': 'completed', 'progress': 100, 'result': result})
    status = job['status']
    if status == 'processing' and job.get('cancel_requested'):
        status = 'cancelled'
    data = {'job_id': job_id, 'stage': job['stage'], 'status': status, 'progress': job['progress'], **{key: job[key] for key in PROGRESS_FIELDS if key in job}}
    session = getattr(job.get('_worker'), 'session', None)
    if status == 'processing' and session and not session.draft:
        since = max(0, request.args.get('since', 0, type=int))
        data['cards'] = session.cards[since:]
    if status == 'completed':
        data['result'] = job['anki_result']
    elif status == 'failed':
        data['error'] = {'code': job['error_code'], 'details': job['error_details']}
    return api_response(data=data)


@anki_bp.route('/anki/jobs/<job_id>/finish', methods=['POST'])
def finish_job(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or 'anki_result' not in job:
        raise CodedError('err_file_missing', 'Job not found')
    worker = job.get('_worker')
    if job.get('cards_ready') and isinstance(worker, CardGenerator):
        worker.finish()
        return api_response(data={'finishing': True})
    return api_response(data={'finishing': False})


def export_package(data, file_format):
    cards = anki_export.checked_cards(with_images(data.get('cards')), file_format != 'apkg')
    title = anki_export.deck_title(data.get('deck_name'))
    base = secure_filename(title) or 'fiszki'
    path = unique_output_base(str(current_app.config['OUTPUT_FOLDER']), base, 'anki', ('.apkg', '.csv')) + f'.{file_format}'
    anki_export.WRITERS[file_format](path, title, cards, str(data.get('ui_language') or 'en'), data.get('by_chapter') is True)
    job_id = generate_file_id()
    deck_id = data.get('deck_id')
    deck = decks.owned(deck_id, client_id()) if isinstance(deck_id, str) else None
    registry.start(job_id, client_id(), 'anki', title, src=deck_id if deck else '', dst=file_format)
    registry.complete(job_id, path)
    return path, {'job_id': job_id, 'filename': os.path.basename(path), 'count': len(cards), 'download_url': f'/api/jobs/{job_id}/download'}


@anki_bp.route('/anki/decks', methods=['GET'])
def list_decks():
    return api_response(data={'decks': decks.list(client_id())})


def missing_deck():
    return api_response(error={'type': 'NotFoundError', 'code': 'err_anki_deck_missing', 'message': 'Deck not found'}, success=False), 404


@anki_bp.route('/anki/decks/<deck_id>', methods=['GET'])
def open_deck(deck_id):
    state = decks.open(deck_id, client_id())
    return api_response(data={'id': deck_id, 'state': state}) if state else missing_deck()


@anki_bp.route('/anki/decks/<deck_id>', methods=['PUT'])
def save_deck(deck_id):
    data = json_body()
    state = data.get('state')
    if not isinstance(state, dict) or not isinstance(state.get('cards'), list) or not isinstance(state.get('sources'), list):
        raise CodedError('err_anki_options', 'Incomplete deck')

    def source(file_id):
        job = conversion_jobs.owned(file_id)
        return job if job and 'anki' in job and os.path.isfile(job.get('input_path', '')) else None

    if not decks.save(deck_id, client_id(), data.get('title'), state, source):
        raise CodedError('err_anki_deck_save', 'The deck could not be saved')
    return api_response(data={'id': deck_id})


@anki_bp.route('/anki/decks/<deck_id>', methods=['DELETE'])
def delete_deck(deck_id):
    if not decks.delete(deck_id, client_id()):
        return missing_deck()
    drop_old_indexes()
    return api_response(data={'id': deck_id, 'deleted': True})


@anki_bp.route('/anki/export', methods=['POST'])
def export_cards():
    data = json_body()
    file_format = data.get('format', 'apkg')
    if file_format not in anki_export.FORMATS:
        raise CodedError('err_anki_options', 'Unknown export format')
    return api_response(data=export_package(data, file_format)[1])
