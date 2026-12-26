import json
import os

from flask import Blueprint, current_app, redirect, render_template, request, send_from_directory, url_for

from ..navigation import SECTIONS, extensions_of, section_of, site_map
from ..services.reviews import reviews
from ..services.settings import START_PAGES, settings as saved_settings
from ..utils.client import client_id
from ..utils.local import is_local_request
from ..version import VERSION

views_bp = Blueprint('views', __name__)


@views_bp.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(current_app.root_path, 'static'),
                               'ico.ico', mimetype='image/vnd.microsoft.icon')


@views_bp.route('/')
def index():
    from ..services.speech import LANGUAGES
    return render_template('index.html', speech_languages=LANGUAGES)


@views_bp.route('/start')
def start():
    page = saved_settings.get('start_page')
    return redirect(page if page in START_PAGES else '/')


@views_bp.route('/batch')
def batch():
    return redirect('/')


@views_bp.route('/compress')
def compress():
    return render_template('compress.html')


@views_bp.route('/settings')
def settings():
    return render_template('settings.html', local=is_local_request())


@views_bp.route('/about')
def about():
    from ..services.formats import INPUTS, OUTPUTS, SPEECH_TARGETS, TRANSLATABLE, split_target
    formats = {
        group: {'input': INPUTS[group], 'output': [fmt for fmt in OUTPUTS[group] if not split_target(fmt)[0]]}
        for group in OUTPUTS
    }
    formats['ocr'] = {
        'input': sorted({fmt for group in ('image', 'pdf') for fmt in INPUTS[group]}),
        'output': ['txt', 'docx', 'pdf', 'md', 'html'],
    }
    formats['speech'] = {'input': [*INPUTS['audio'], *INPUTS['video']], 'output': [split_target(fmt)[1] for fmt in SPEECH_TARGETS]}
    formats['translate'] = {'input': sorted(TRANSLATABLE), 'output': sorted(set(TRANSLATABLE) - {'doc', 'ppt'})}
    return render_template('about.html', formats=formats)


@views_bp.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')


@views_bp.route('/sw.js')
def service_worker():
    response = send_from_directory(current_app.static_folder, 'sw.js', mimetype='text/javascript')
    response.headers['Cache-Control'] = 'no-cache'
    return response


@views_bp.app_template_global()
def accepted_extensions(*groups):
    return ','.join(f'.{extension}' for extension in extensions_of(*groups))


def printable():
    from ..services.formats import INPUTS, outputs_for
    return [extension for group in INPUTS.values() for extension in group if extension == 'pdf' or 'pdf' in outputs_for(f'x.{extension}')]


@views_bp.app_template_global()
def printable_extensions():
    return ','.join(f'.{extension}' for extension in printable())


@views_bp.app_template_global()
def input_formats():
    from ..services.formats import INPUTS, TRANSLATE_ONLY
    return json.dumps({**INPUTS, **TRANSLATE_ONLY})


@views_bp.app_context_processor
def navigation():
    return {'sections': SECTIONS, 'section': section_of(request.path), 'site_map': site_map}


@views_bp.app_template_global()
def app_version():
    return VERSION


@views_bp.route('/jobs')
def jobs():
    return render_template('jobs.html')


@views_bp.route('/pdf')
def pdf_tools():
    return render_template('pdf.html')


@views_bp.route('/recordings')
def recordings():
    from ..services.anki_source import MEDIA_FORMATS, SUPPORTED_FORMATS
    from ..services.formats import outputs_for
    from ..services.speech import LANGUAGES
    slides = [extension for extension in SUPPORTED_FORMATS if extension not in MEDIA_FORMATS and outputs_for(f'x.{extension}')]
    return render_template(
        'tools.html', page='recordings', drop='steps_drop_recording', tools=('lecture', 'transcript', 'slides', 'subtitles', 'silence', 'clean', 'live'),
        speech_languages=LANGUAGES, recordings=MEDIA_FORMATS, slides=slides)


@views_bp.route('/recipes')
def recipes():
    return render_template('recipes.html')


@views_bp.route('/glossaries')
def glossary_list():
    return render_template('glossaries.html')


@views_bp.route('/scan')
def scan():
    return render_template('tools.html', page='scan', drop='steps_drop_photo', tools=('scan', 'handwriting', 'searchable'))


@views_bp.route('/listen')
def listen():
    return render_template('tools.html', page='listen', drop='steps_drop_document', tools=('listen',))


@views_bp.route('/review/<review_id>')
def review(review_id):
    kind = reviews.kind_of(review_id, client_id())
    if kind == 'pile':
        return redirect(url_for('views.pile', pile_id=review_id))
    if kind == 'compare':
        return redirect(url_for('views.compare', review=review_id))
    return render_template('review.html', review_id=review_id)


@views_bp.route('/repair')
def repair():
    return render_template('tools.html', page='repair', drop='steps_drop_repair', tools=('repair',))


@views_bp.route('/photo')
def photo():
    from .api_photo import KINDS
    from ..services.formats import INPUTS
    return render_template('photo.html', kinds=KINDS, formats=INPUTS['image'])


@views_bp.route('/check')
def check():
    from ..services.sending import CHECKED
    return render_template('check.html', formats=CHECKED)


@views_bp.route('/pile')
@views_bp.route('/pile/<pile_id>')
def pile(pile_id=''):
    from ..services.pile.gather import KINDS
    return render_template('pile.html', formats=KINDS, pile_id=pile_id)


@views_bp.route('/share')
def share():
    return render_template('share.html')


@views_bp.route('/compare')
def compare():
    from ..services.comparing.files import COMPARABLE
    return render_template('compare.html', formats=COMPARABLE)


@views_bp.route('/table')
def table():
    from ..services.steps.documents import IMAGES, READABLE
    from ..services.anki_source import IMAGE_FORMATS
    return render_template('table.html', formats=[*READABLE, *(name for name in IMAGES if name in IMAGE_FORMATS)])


@views_bp.route('/forms')
def forms():
    from ..services.anki_source import SUPPORTED_FORMATS
    from ..services.forms.sources import SHEET_KINDS
    from .api_forms import FORM_TYPES
    return render_template('forms.html', forms=FORM_TYPES, formats=[*SUPPORTED_FORMATS, *SHEET_KINDS], local=is_local_request())


@views_bp.route('/invoices')
def invoices():
    from .api_invoices import INVOICE_TYPES
    return render_template('invoices.html', formats=INVOICE_TYPES, local=is_local_request())


@views_bp.route('/letters')
def letters():
    from ..services.letters.terms import UNITS
    from .api_letters import LETTER_TYPES
    return render_template('letters.html', formats=LETTER_TYPES, units=UNITS)


@views_bp.route('/chat')
def chat():
    from ..services.anki_source import MEDIA_FORMATS, SUPPORTED_FORMATS
    from ..services.doc_chat import MAX_QUESTION
    return render_template('chat.html', formats=SUPPORTED_FORMATS, media=MEDIA_FORMATS, max_question=MAX_QUESTION)


@views_bp.route('/anki')
def anki():
    from ..services.anki_cards import MAX_COUNT
    from ..services.anki_prompts import LANGUAGES
    from ..services.anki_source import IMAGE_FORMATS, SUPPORTED_FORMATS
    return render_template('anki.html', languages=list(LANGUAGES), max_count=MAX_COUNT, formats=SUPPORTED_FORMATS, image_formats=IMAGE_FORMATS)
