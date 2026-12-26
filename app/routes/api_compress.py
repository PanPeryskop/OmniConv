import os
from flask import Blueprint, current_app

from .api_common import conversion_jobs, finish_cancelled, start_job, api_response, touch_file, unique_output_base, json_body, known
from ..utils.disk import check_room_for_work
from ..utils.exceptions import ConversionError, error_code_of, public_message
from ..utils.file_handler import generate_file_id
from ..services import VideoCompressor, AudioCompressor, ImageCompressor, PdfCompressor
from ..services.compressor import CompressionError
from ..services.step_jobs import step_jobs
from ..services.steps import checked_steps
from ..utils.slots import heavy_slots, light_slots
from .websocket import emit_progress, emit_complete, emit_error
from ..services.job_registry import registry
from ..utils.client import client_id

compress_bp = Blueprint('compress', __name__)

VIDEO_KEEP_EXT = {'.mp4', '.mkv', '.mov', '.m4v'}
AUDIO_KEEP_EXT = {'.mp3', '.ogg', '.m4a', '.aac'}
PDF_MODES = {'lossless', 'balanced', 'strong', 'extreme', 'target'}


def get_compress_kind(job):
    file_type = job['file_type']
    ext = os.path.splitext(job['original_filename'])[1].lower()
    if file_type in ('video', 'audio', 'image'):
        return file_type
    if file_type == 'document' and ext == '.pdf':
        return 'pdf'
    return None


def get_output_ext(kind, original_ext):
    original_ext = original_ext.lower()
    if kind == 'image':
        return '.jpg'
    if kind == 'pdf':
        return '.pdf'
    if kind == 'video':
        return original_ext if original_ext in VIDEO_KEEP_EXT else '.mp4'
    if kind == 'audio':
        return original_ext if original_ext in AUDIO_KEEP_EXT else '.mp3'
    return original_ext


@compress_bp.route('/compress', methods=['POST'])
def start_compression():
    data = json_body()

    if not data:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'JSON body required'}, success=False), 400

    file_id = data.get('file_id')

    if not file_id:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'file_id required'}, success=False), 400

    source = conversion_jobs.owned(file_id)
    if not source or 'file_type' not in source:
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404

    try:
        target_size_mb = float(data.get('target_size_mb', 10))
    except (TypeError, ValueError):
        return api_response(error={'type': 'InvalidRequestError', 'message': 'target_size_mb must be a number'}, success=False), 400

    if not 0 < target_size_mb < 1_000_000:
        return api_response(error={'type': 'InvalidRequestError', 'message': 'target_size_mb must be greater than 0'}, success=False), 400

    kind = get_compress_kind(source)

    if not kind:
        return api_response(error={'type': 'UnsupportedError', 'message': 'Only video, audio, image and PDF files can be compressed'}, success=False), 400

    if not os.path.exists(source['input_path']):
        return api_response(error={'type': 'NotFoundError', 'message': 'File not found'}, success=False), 404

    options = {}
    if kind == 'pdf':
        mode = data.get('mode', 'balanced')
        if not known(mode, PDF_MODES):
            return api_response(error={'type': 'InvalidRequestError', 'message': f"mode must be one of: {', '.join(sorted(PDF_MODES))}"}, success=False), 400
        options = {
            'mode': mode,
            'grayscale': bool(data.get('grayscale', False)),
            'strip_metadata': bool(data.get('strip_metadata', False)),
        }

    if kind == 'image':
        image_format = data.get('image_format', 'auto')
        if image_format not in ImageCompressor.FORMATS:
            return api_response(error={'type': 'InvalidRequestError', 'message': f"image_format must be one of: {', '.join(sorted(ImageCompressor.FORMATS))}"}, success=False), 400
        options = {'image_format': image_format}

    if data.get('tonight') is True:
        touch_file(file_id)
        steps = checked_steps([{'id': 'compress_fully', 'options': {'settings': {**options, 'megabytes': target_size_mb}}}])
        job_id = step_jobs.launch(client_id(), steps, [(source['input_path'], source['original_filename'])], label='compress', tonight=True)
        return api_response(data={'job_id': job_id, 'status': 'compressing', 'starts_at': conversion_jobs[job_id].get('starts_at')})

    output_folder = current_app.config['OUTPUT_FOLDER']
    base_name, original_ext = os.path.splitext(source['original_filename'])
    output_ext = get_output_ext(kind, original_ext)
    extensions = {output_ext, original_ext.lower(), '.jpg', '.png', '.webp'}
    output_path = unique_output_base(output_folder, base_name, 'compressed', extensions) + output_ext

    job_id = generate_file_id()
    touch_file(file_id)

    job = {
        'status': 'compressing',
        'job_id': job_id,
        'source_file_id': file_id,
        'input_path': source['input_path'],
        'original_filename': source['original_filename'],
        'file_type': source['file_type'],
        'output_path': output_path,
        'progress': 0,
        'target_size_mb': target_size_mb,
        'compression_kind': kind,
    }
    conversion_jobs[job_id] = job
    registry.start(job_id, client_id(), 'compress', source['original_filename'], src=original_ext.lstrip('.').lower(), dst=kind)

    def progress_callback(progress):
        job['progress'] = progress
        registry.progress(job_id, progress)
        emit_progress(job_id, progress, status='compressing')

    slots = heavy_slots if kind in ('video', 'pdf') else light_slots
    start_job(job, slots, run_compression, kind, target_size_mb, options, progress_callback)

    return api_response(data={'job_id': job_id, 'status': 'compressing'})

def run_compression(job, kind, target_size_mb, options, progress_callback):
    try:
        input_path = job['input_path']
        output_path = job['output_path']
        if not os.path.getsize(input_path):
            raise ConversionError('The file is empty', code='err_file_empty')
        check_room_for_work(os.path.dirname(output_path), [input_path])

        compressors = {
            'video': VideoCompressor,
            'audio': AudioCompressor,
            'image': ImageCompressor,
            'pdf': PdfCompressor,
        }
        compressor = compressors[kind](progress_callback)
        job['_worker'] = compressor
        if job.get('cancel_requested'):
            compressor.cancel()

        result_path = compressor.compress(input_path, output_path, target_size_mb, options)
        if job.get('cancel_requested'):
            if result_path and os.path.exists(result_path):
                os.remove(result_path)
            finish_cancelled(job)
            return
        if not result_path or not os.path.exists(result_path):
            raise CompressionError('err_compress_failed', "Compression produced no output")

        input_size = os.path.getsize(input_path)
        output_size = os.path.getsize(result_path)

        job['output_path'] = result_path
        job['input_size'] = input_size
        job['output_size'] = output_size
        job['compression_info'] = getattr(compressor, 'info', {})
        job['notes'] = getattr(compressor, 'notes', [])
        registry.complete(job['job_id'], result_path, input_size, output_size)
        job['progress'] = 100
        job['status'] = 'completed'

        emit_complete(job['job_id'], os.path.basename(result_path))

    except Exception as e:
        job['status'] = 'failed'
        job['error'] = public_message(e)
        job['error_code'] = error_code_of(e, 'err_compress_failed')
        registry.fail(job['job_id'], job['error'], job['error_code'])
        emit_error(job['job_id'], job['error'])
    finally:
        job.pop('_worker', None)
