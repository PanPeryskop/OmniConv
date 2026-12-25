from flask import Blueprint, current_app
from werkzeug.exceptions import RequestEntityTooLarge
from .api_common import api_response
from .api_abilities import abilities_bp
from .api_anki import anki_bp
from .api_chat import chat_bp
from .api_gathering import gathering_bp
from .api_library import library_bp
from .api_convert import convert_bp
from .api_compress import compress_bp
from .api_pdf import pdf_bp
from .api_pdf_agent import pdf_agent_bp
from .api_pdf_tasks import pdf_tasks_bp
from .api_jobs import jobs_bp
from .api_documents import documents_bp
from .api_check import check_bp
from .api_compare import compare_bp
from .api_forms import forms_bp
from .api_invoices import invoices_bp
from .api_letters import letters_bp
from .api_lecture import lecture_bp
from .api_live import live_bp
from .api_local import local_bp
from .api_photo import photo_bp
from .api_pile import pile_bp
from .api_reviews import reviews_bp
from .api_steps import steps_bp
from .api_study import study_bp
from .api_translate import translate_bp

api_bp = Blueprint('api', __name__)

api_bp.register_blueprint(convert_bp)
api_bp.register_blueprint(compress_bp)
api_bp.register_blueprint(pdf_bp)
api_bp.register_blueprint(pdf_agent_bp)
api_bp.register_blueprint(pdf_tasks_bp)
api_bp.register_blueprint(jobs_bp)
api_bp.register_blueprint(anki_bp)
api_bp.register_blueprint(chat_bp)
api_bp.register_blueprint(library_bp)
api_bp.register_blueprint(steps_bp)
api_bp.register_blueprint(study_bp)
api_bp.register_blueprint(gathering_bp)
api_bp.register_blueprint(lecture_bp)
api_bp.register_blueprint(live_bp)
api_bp.register_blueprint(local_bp)
api_bp.register_blueprint(documents_bp)
api_bp.register_blueprint(forms_bp)
api_bp.register_blueprint(invoices_bp)
api_bp.register_blueprint(letters_bp)
api_bp.register_blueprint(check_bp)
api_bp.register_blueprint(compare_bp)
api_bp.register_blueprint(abilities_bp)
api_bp.register_blueprint(reviews_bp)
api_bp.register_blueprint(photo_bp)
api_bp.register_blueprint(pile_bp)
api_bp.register_blueprint(translate_bp)

@api_bp.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(e):
    max_size = current_app.config.get('MAX_CONTENT_LENGTH', 0) / (1024 * 1024)
    return api_response(error={'type': 'FileTooLargeError', 'message': f'File exceeds maximum size of {max_size:.0f}MB'}, success=False), 413

@api_bp.route('/capabilities', methods=['GET'])
def get_capabilities():
    from ..services import OCRService, VideoCompressor, AudioCompressor, ImageCompressor, PdfCompressor
    from ..services.ffmpeg import has_graphics_encoder
    from ..services.formats import capabilities as conversion_formats
    capabilities = {
        'graphics_encoder': has_graphics_encoder(),
        **conversion_formats(),
        'ocr': {
            'input': sorted(OCRService.get_supported_input_formats()),
            'output': sorted(OCRService.get_supported_output_formats())
        },
        'compress': {
            'input': sorted(
                VideoCompressor.get_supported_formats()
                | AudioCompressor.get_supported_formats()
                | ImageCompressor.get_supported_formats()
                | PdfCompressor.get_supported_formats()
            ),
            'pdf_modes': ['lossless', 'balanced', 'strong', 'extreme', 'target']
        }
    }
    return api_response(data=capabilities)
