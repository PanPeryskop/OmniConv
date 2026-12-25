import logging
import os
from flask import Blueprint, request, send_file, current_app

from .api_common import conversion_jobs, finish_cancelled, start_job, api_response, touch_file, file_expiry, register_result_file, register_upload, uploaded_file, json_body, known, output_name, unique_output_base
from .api_anki import handle_anki_error, start_job as start_model_job
from ..utils.file_handler import clean_filename, get_file_extension, get_file_type, save_uploaded_file, generate_file_id, download_file_from_url, DownloadStopped
from ..utils.requested import link_downloads
from ..utils.exceptions import CodedError, ConversionError, UnsupportedFormatError, error_code_of, public_message
from ..utils.disk import check_room_for_work
from ..utils.local import is_local_request, local_only
from ..utils.remote import check_free_space
from ..services import abilities
from ..services.formats import TRANSLATE, canonical, split_target
from ..services.ocr.models import page_models
from ..services.speech_convert import SpeechConverter
from ..services.reviews import reviews
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps, missing_parts
from ..services import AudioConverter, VideoConverter, ImageConverter, DocumentConverter, OCRService
from ..utils.slots import heavy_slots, light_slots
from .websocket import emit_progress, emit_complete, emit_error
from ..services.job_registry import registry
from ..utils.client import client_id
from ..utils.ui_languages import UI_LANGUAGES

logger = logging.getLogger(__name__)

convert_bp = Blueprint('convert', __name__)
convert_bp.register_error_handler(CodedError, handle_anki_error)

ARCHIVE_EXTENSIONS = ('.zip', '.tar', '.tgz', '.gz', '.bz2', '.tbz2', '.xz', '.txz')

def known_name(source, filename):
    if get_file_type(filename):
        return filename
    from ..services.recognize import right_name_of
    name = right_name_of(source, filename)
    if not get_file_type(name):
        raise CodedError('unsupported_format', f'Unsupported file format: {get_file_extension(filename)}')
    return name

def not_supported(error):
    details = {'details': error.details} if error.details else {}
    return api_response(error={'type': 'UnsupportedFormatError', 'code': error.code, 'message': str(error), **details}, success=False), 400

@convert_bp.route('/recognize', methods=['POST'])
def recognize_file():
    from ..services.recognize import START, right_name
    parts = [request.files[key].stream.read(START) if key in request.files else b'' for key in ('start', 'end')]
    try:
        return api_response(data={'name': right_name(clean_filename(request.form.get('name')), *parts)})
    except CodedError as error:
        return not_supported(error)

@convert_bp.route('/ocr', methods=['POST'])
def ocr_file():
    data = json_body()
    if not data or 'file_id' not in data:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'file_id required'}, success=False), 400

    file_id = data['file_id']
    lang = data['lang'] if isinstance(data.get('lang'), str) else 'en'

    job = conversion_jobs.owned(file_id)
    if not job:
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404

    try:
        with heavy_slots.turn():
            text = OCRService().get_text_from_image(job['input_path'], lang)
        return api_response(data={'text': text, 'file_id': file_id})
    except Exception as e:
        return api_response(error={'type': 'OCRError', 'code': error_code_of(e, 'err_ocr_failed'), 'message': str(e)}, success=False), 500

@convert_bp.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return api_response(error={'type': 'NoFileError', 'message': 'No file provided'}, success=False), 400

    file = request.files['file']

    if not file.filename:
        return api_response(error={'type': 'NoFileError', 'message': 'No file selected'}, success=False), 400

    try:
        file.filename = known_name(file.stream, file.filename)
    except CodedError as error:
        return not_supported(error)

    try:
        upload_folder = current_app.config['UPLOAD_FOLDER']
        check_free_space(upload_folder, request.content_length or 0)
        file_id, saved_path, original_filename = save_uploaded_file(file, upload_folder)
        return api_response(data=register_upload(file_id, saved_path, original_filename))
    except Exception as e:
        return api_response(error={'type': 'UploadError', 'code': error_code_of(e, 'err_upload_failed'), 'message': str(e)}, success=False), 500

@convert_bp.route('/repair/upload', methods=['POST'])
def upload_damaged():
    from ..services.repair import REPAIRABLE
    file = request.files.get('file')
    if not file or not file.filename:
        return api_response(error={'type': 'NoFileError', 'message': 'No file provided'}, success=False), 400
    if get_file_extension(file.filename) not in REPAIRABLE:
        return api_response(error={'type': 'UnsupportedFormatError', 'message': 'This kind of file cannot be repaired'}, success=False), 400
    try:
        upload_folder = current_app.config['UPLOAD_FOLDER']
        check_free_space(upload_folder, request.content_length or 0)
        file_id, saved_path, original_filename = save_uploaded_file(file, upload_folder)
        return api_response(data=register_upload(file_id, saved_path, original_filename))
    except Exception as e:
        return api_response(error={'type': 'UploadError', 'code': error_code_of(e, 'err_upload_failed'), 'message': str(e)}, success=False), 500

@convert_bp.route('/upload-url', methods=['POST'])
def upload_from_url():
    data = json_body()
    if not data or not isinstance(data.get('url'), str):
        return api_response(error={'type': 'InvalidRequestError', 'message': 'URL required'}, success=False), 400

    url = data['url']
    cancelled = link_downloads.start(data.get('request_id'))

    try:
        upload_folder = current_app.config['UPLOAD_FOLDER']
        file_id, saved_path, original_filename = download_file_from_url(
            url, upload_folder, current_app.config.get('MAX_CONTENT_LENGTH'), cancelled.is_set)

        try:
            with open(saved_path, 'rb') as source:
                name = known_name(source, original_filename)
        except CodedError as error:
            os.remove(saved_path)
            return not_supported(error)
        if name != original_filename:
            named_path = f'{os.path.splitext(saved_path)[0]}.{get_file_extension(name)}'
            os.replace(saved_path, named_path)
            saved_path, original_filename = named_path, name

        return api_response(data=register_upload(file_id, saved_path, original_filename))
    except DownloadStopped:
        return api_response(error={'type': 'CancelledError', 'code': 'err_cancelled', 'message': 'Cancelled'}, success=False), 409
    except ValueError as e:
        return api_response(error={'type': 'InvalidRequestError', 'code': getattr(e, 'code', 'err_url_failed'), 'message': str(e)}, success=False), 400
    except Exception as e:
        return api_response(error={'type': 'DownloadError', 'code': error_code_of(e, 'err_url_failed'), 'message': str(e)}, success=False), 500
    finally:
        link_downloads.finish(cancelled)

@convert_bp.route('/upload-url/cancel', methods=['POST'])
def cancel_url_upload():
    return api_response(data={'cancelled': link_downloads.cancel(json_body().get('request_id'))})

@convert_bp.route('/upload-archive', methods=['POST'])
def upload_archive():
    if 'file' not in request.files:
        return api_response(error={'type': 'NoFileError', 'message': 'No file provided'}, success=False), 400

    file = request.files['file']
    if not file.filename:
        return api_response(error={'type': 'NoFileError', 'message': 'No file selected'}, success=False), 400

    if not file.filename.lower().endswith(ARCHIVE_EXTENSIONS):
        return api_response(error={'type': 'ArchiveError', 'code': 'err_archive_unsupported', 'message': 'Only ZIP, TAR, GZ, BZ2 and XZ archives are supported'}, success=False), 400

    from ..services.archive import ArchiveError, extract_archive
    upload_folder = current_app.config['UPLOAD_FOLDER']
    saved_path = None
    try:
        check_free_space(upload_folder, request.content_length or 0)
        damaged_id, saved_path, original_filename = save_uploaded_file(file, upload_folder)
        files, skipped = extract_archive(saved_path, original_filename, upload_folder)
        results = [register_upload(item['file_id'], item['path'], clean_filename(item['name'])) for item in files]
        if not results:
            raise ArchiveError('err_archive_empty', 'The archive has no supported files')
        return api_response(data={'files': results, 'skipped': len(skipped)})
    except ArchiveError as e:
        details = {}
        if e.code == 'err_archive_damaged':
            register_upload(damaged_id, saved_path, original_filename)
            saved_path, details = None, {'details': {'file_id': damaged_id}}
        return api_response(error={'type': 'ArchiveError', 'code': e.code, 'message': str(e), **details}, success=False), 400
    except Exception as e:
        logger.exception('Archive upload failed')
        return api_response(error={'type': 'ArchiveError', 'code': error_code_of(e, 'err_archive_failed'), 'message': str(e)}, success=False), 500
    finally:
        if saved_path and os.path.exists(saved_path):
            os.remove(saved_path)

@convert_bp.route('/formats/<file_id>', methods=['GET'])
def get_formats(file_id):
    job = conversion_jobs.owned(file_id)
    if not job:
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404
    return api_response(data={'file_id': file_id, 'file_type': job['file_type'], 'output_formats': job['output_formats']})

@convert_bp.route('/convert', methods=['POST'])
def start_conversion():
    data = json_body()

    if not data:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'JSON body required'}, success=False), 400

    file_id = data.get('file_id')
    output_format = data.get('output_format')
    options = data.get('options') or {}
    if not isinstance(options, dict):
        return api_response(error={'type': 'InvalidRequestError', 'message': 'options must be an object'}, success=False), 400

    if not file_id or not output_format:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'file_id and output_format required'}, success=False), 400

    source = conversion_jobs.owned(file_id)
    if not source or 'output_formats' not in source:
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404

    if not isinstance(output_format, str):
        return api_response(error={'type': 'InvalidRequestError', 'message': 'output_format must be text'}, success=False), 400
    output_format = canonical(output_format)
    if output_format not in source['output_formats']:
        return api_response(error={'type': 'UnsupportedFormatError', 'message': f'Format {output_format} not available'}, success=False), 400

    if not os.path.exists(source['input_path']):
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404

    if output_format == TRANSLATE:
        steps = checked_steps([{'id': TRANSLATE, 'options': options}])
        abilities.require(missing_parts(steps))
        touch_file(file_id)
        language = data.get('ui_language') if known(data.get('ui_language'), UI_LANGUAGES) else 'en'
        job_id = step_jobs.launch(
            client_id(), steps, [(source['input_path'], source['original_filename'])], language, label=TRANSLATE, tonight=data.get('tonight') is True)
        return api_response(data={'job_id': job_id, 'status': 'converting', 'starts_at': conversion_jobs[job_id].get('starts_at')})

    tonight = data.get('tonight') is True
    if tonight or split_target(output_format)[0] == 'ocr':
        touch_file(file_id)
        steps = checked_steps([{'id': 'convert_fully', 'options': {'format': output_format, 'settings': options}}])
        language = data.get('ui_language') if known(data.get('ui_language'), UI_LANGUAGES) else 'en'
        job_id = step_jobs.launch(
            client_id(), steps, [(source['input_path'], source['original_filename'])], language, label=f'convert:{output_format}' if tonight else output_format, tonight=tonight)
        return api_response(data={'job_id': job_id, 'status': 'converting', 'starts_at': conversion_jobs[job_id].get('starts_at')})

    options['language'] = data.get('ui_language') if known(data.get('ui_language'), UI_LANGUAGES) else 'en'
    output_folder = current_app.config['OUTPUT_FOLDER']

    target_extension = split_target(output_format.lower())[1]

    images = target_extension == 'images'
    extension = '.zip' if images else f'.{target_extension}'
    stem = os.path.splitext(clean_filename(source['original_filename']))[0]
    output_path = unique_output_base(output_folder, stem, 'images' if images else '', (extension,)) + extension

    job_id = generate_file_id()
    touch_file(file_id)

    job = {
        'status': 'converting',
        'job_id': job_id,
        'source_file_id': file_id,
        'input_path': source['input_path'],
        'original_filename': source['original_filename'],
        'file_type': source['file_type'],
        'output_format': output_format,
        'output_path': output_path,
        'progress': 0,
    }
    conversion_jobs[job_id] = job
    registry.start(
        job_id, client_id(), 'convert', source['original_filename'],
        src=get_file_extension(source['original_filename']), dst=output_format.lower(),
    )

    def progress_callback(progress):
        job['progress'] = progress
        registry.progress(job_id, progress)
        emit_progress(job_id, progress)

    heavy = source['file_type'] == 'video' or split_target(output_format)[0]
    start_job(job, heavy_slots if heavy else light_slots, run_conversion, output_format, options, progress_callback)

    return api_response(data={'job_id': job_id, 'status': 'converting'})

def run_conversion(job, output_format, options, progress_callback):
    file_type = job['file_type']
    recognizer, output_format = split_target(output_format.lower())
    options['force_ocr'] = recognizer == 'ocr'

    options['title'] = os.path.splitext(job['original_filename'])[0]

    try:
        input_path = job['input_path']
        output_path = job['output_path']
        if not os.path.getsize(input_path):
            raise ConversionError('The file is empty', code='err_file_empty')
        check_room_for_work(os.path.dirname(output_path), [input_path])

        if recognizer == 'speech':
            converter = SpeechConverter(progress_callback)
        elif file_type == 'audio':
            converter = AudioConverter(progress_callback)
        elif file_type == 'video':
            converter = VideoConverter(progress_callback)
        elif file_type == 'image':
            if options.get('force_ocr'):
                converter = OCRService(progress_callback)
            else:
                converter = ImageConverter(progress_callback)
        elif file_type == 'document':
            if options.get('force_ocr'):
                converter = OCRService(progress_callback)
            else:
                converter = DocumentConverter(progress_callback)
        else:
            raise UnsupportedFormatError(file_type)

        job['_worker'] = converter
        if job.get('cancel_requested'):
            converter.cancel()

        result_path = converter.convert(input_path, output_path, output_format, options)

        if job.get('cancel_requested') or not result_path:
            finish_cancelled(job)
            return

        job['output_path'] = result_path
        try:
            job['input_size'] = os.path.getsize(input_path)
            job['output_size'] = os.path.getsize(result_path)
        except OSError:
            pass
        info = getattr(converter, 'info', None)
        if info:
            job['ocr_info'] = info
        if getattr(converter, 'notes', None):
            job['notes'] = converter.notes
        if result_path.lower().endswith('.pdf'):
            job['result_file_id'] = register_result_file(result_path, output_name(result_path, 'convert', job['original_filename']), owner=job.get('owner'))
        registry.complete(job['job_id'], result_path, job.get('input_size'), job.get('output_size'))
        job['progress'] = 100
        job['status'] = 'completed'

        emit_complete(job['job_id'], os.path.basename(result_path))

    except UnsupportedFormatError as e:
        job['status'] = 'failed'
        job['error'] = public_message(e)
        job['error_code'] = 'err_conversion_failed'
        registry.fail(job['job_id'], job['error'], job['error_code'])
        emit_error(job['job_id'], job['error'])
    except Exception as e:
        logger.warning('Conversion %s failed: %s', job['job_id'], e)
        job['status'] = 'failed'
        job['error'] = public_message(e)
        job['error_code'] = error_code_of(e, 'err_conversion_failed')
        registry.fail(job['job_id'], job['error'], job['error_code'])
        emit_error(job['job_id'], job['error'])
    finally:
        job.pop('_worker', None)

@convert_bp.route('/cancel/<job_id>', methods=['POST'])
def cancel_job(job_id):
    job = conversion_jobs.owned(job_id)
    if not job:
        return api_response(error={'type': 'NotFoundError', 'code': 'err_job_gone', 'message': 'Job not found'}, success=False), 404
    if job.get('status') in ('completed', 'failed', 'cancelled'):
        return api_response(data={'job_id': job_id, 'status': job['status']})
    job['cancel_requested'] = True
    worker = job.get('_worker')
    if worker is not None and hasattr(worker, 'cancel'):
        worker.cancel()
    return api_response(data={'job_id': job_id, 'status': 'cancelling'})

@convert_bp.route('/ocr/engines', methods=['GET'])
def ocr_engines():
    return api_response(data=OCRService.engine_status())


@convert_bp.route('/ocr/status', methods=['GET'])
def page_model_status():
    return api_response(data={**page_models.status(), 'can_download': is_local_request()})


@convert_bp.route('/ocr/model', methods=['POST'])
@local_only
def download_page_models():
    worker = OCRService()

    def fetch(job):
        ready = page_models.download(lambda value: job.update(progress=min(99, value)), lambda: worker.is_cancelled)
        return {'ready': True} if ready else None

    return start_model_job('page_model', worker, fetch)

@convert_bp.route('/files/<file_id>/download', methods=['GET'])
def download_uploaded_file(file_id):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.exists(job.get('input_path', '')):
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404
    touch_file(file_id)
    name = job['original_filename']
    kept = os.path.splitext(job['input_path'])[1].lower()
    if os.path.splitext(name)[1].lower() != kept:
        name = f'{os.path.splitext(name)[0]}{kept}'
    return send_file(job['input_path'], as_attachment=True, download_name=name)

@convert_bp.route('/files/<file_id>', methods=['GET'])
def get_uploaded_file(file_id):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.exists(job.get('input_path', '')):
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404
    touch_file(file_id)
    return api_response(data=uploaded_file(file_id, job))

@convert_bp.route('/files/<file_id>/touch', methods=['POST'])
def touch_uploaded_file(file_id):
    job = conversion_jobs.owned(file_id)
    if not job or not os.path.exists(job.get('input_path', '')):
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404
    touch_file(file_id)
    return api_response(data=file_expiry(file_id))

@convert_bp.route('/smart-rename', methods=['POST'])
def smart_rename():
    data = json_body()
    if not data or not isinstance(data.get('filename'), str):
        return api_response(error={'type': 'InvalidRequestError', 'message': 'filename required'}, success=False), 400

    filename = data['filename']
    try:
        from ..services.llm import LLMService
        service = LLMService()
        clean_name = service.clean_name(filename)
        return api_response(data={'clean_name': clean_name})
    except Exception as e:
        return api_response(error={'type': 'RenameError', 'message': str(e)}, success=False), 500

@convert_bp.route('/status/<job_id>', methods=['GET'])
def get_status(job_id):
    job = conversion_jobs.owned(job_id)
    if not job:
        return api_response(error={'type': 'NotFoundError', 'code': 'err_job_gone', 'message': 'Job not found'}, success=False), 404

    response_data = {'job_id': job_id, 'status': job['status'], 'progress': job.get('progress', 0)}
    if job.get('waiting'):
        response_data['waiting'] = True
        response_data['queue_position'] = job['waiting']
    if job.get('error_code'):
        response_data['error_code'] = job['error_code']
        response_data['error_details'] = job.get('error_details') or {}
    for key in ('phase', 'starts_at'):
        if job.get(key):
            response_data[key] = job[key]

    if job['status'] == 'completed':
        response_data['download_ready'] = bool(job['output_path'])
        response_data['filename'] = output_name(job['output_path'], 'convert' if 'output_format' in job else '', job['original_filename'])
        for key in ('input_size', 'output_size', 'compression_info', 'result_file_id', 'tool', 'ocr_info', 'notes', 'result_names'):
            if key in job:
                response_data[key] = job[key]
        response_data['reviews'] = reviews.by_job(client_id(), job_id).get(job_id, [])
    elif job['status'] == 'failed':
        response_data['error'] = job.get('error', 'Unknown error')

    return api_response(data=response_data)
