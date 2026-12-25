import re
from datetime import date

from flask import Blueprint, Response, request

from ..services.anki_source import IMAGE_FORMATS, source_kind
from ..services.file_table import FileTable
from ..services.forms.fill import quiet_failures
from ..services.letters import output, reading
from ..services.letters.plan import plan_of
from ..services.letters.terms import CHECKED_ON, RULES, UNITS, count
from ..services.letters.warnings import warnings_of
from ..services.steps.core import Context
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field
from .api_documents import model_status, owned_file, run_in_context
from .api_invoices import extension_of, finished_file, language_asked, new_path

letters_bp = Blueprint('letters', __name__)
letters_bp.register_error_handler(CodedError, handle_anki_error)

LETTER_TYPES = ('pdf', 'docx', *IMAGE_FORMATS)
SHOWN = ('pdf', *IMAGE_FORMATS)
MAX_PAGES = 20


@letters_bp.after_request
def never_kept(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def read_job(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or '_letter' not in job:
        raise CodedError('err_file_missing', 'This letter is no longer open')
    return job


def plain(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return [plain(item) for item in value] if isinstance(value, list) else value


def view_of(job):
    letter = job['_letter']
    made = plan_of(letter, **job['_asked'])
    if not job['_shown']:
        for item in [*made['items'], *letter.fields.values()]:
            item['place'] = None
    return plain({
        'kind': letter.kind, 'family': letter.family, 'polish': letter.language == 'pl', 'language': letter.language, 'scanned': letter.scanned, 'helped': letter.helped, 'unread': letter.unread, 'remark': letter.remark,
        'fields': [{'name': name, **letter.fields[name]} for name in reading.FIELDS], 'plan': made, 'asked': job['_asked'], 'warnings': warnings_of(letter), 'checked_on': CHECKED_ON, 'files': job['source_file_ids'],
    })


@letters_bp.route('/letters/read', methods=['POST'])
def read_letters():
    data = json_body()
    given = data.get('file_ids')
    ids = list(dict.fromkeys(item for item in given if isinstance(item, str))) if isinstance(given, list) else []
    if not ids:
        raise CodedError('err_file_missing', 'Choose files')
    if len(ids) > MAX_PAGES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_PAGES)
    files = [owned_file(file_id) for file_id in ids]
    wrong = next((file['name'] for file in files if extension_of(file['name']) not in LETTER_TYPES), None)
    if wrong:
        raise CodedError('err_letter_type', 'This file cannot be read as a letter', name=wrong)
    context = Context('', language_asked(data))

    def work(job, _uploads):
        job['phase'] = 'reading'
        reader = context.hold(FileTable()) if model_status()[0] == 'ok' else None
        try:
            with quiet_failures():
                letter, sources = reading.read_letter(files, context, reader)
        except CodedError as error:
            if error.code == 'err_form_failed':
                raise CodedError('err_letter_failed', 'The letter could not be read') from None
            raise
        for file, source in zip(files, sources, strict=True):
            if extension_of(file['name']) in SHOWN:
                conversion_jobs[file['id']]['anki'] = {**source, 'kind': source_kind(file['name'])}
        job['_letter'], job['_asked'], job['_shown'] = letter, {'received': None, 'way': '', 'place': 'pl'}, all(extension_of(file['name']) in SHOWN for file in files)
        return {'job_id': job['job_id']}

    return start_job('letters', context, run_in_context(context, work), slots=heavy_slots, file_ids=ids)


@letters_bp.route('/letters/<job_id>', methods=['GET'])
def show_letter(job_id):
    return api_response(data=view_of(read_job(job_id)))


@letters_bp.route('/letters/<job_id>', methods=['PATCH'])
def change_letter(job_id):
    job, data = read_job(job_id), json_body()
    letter = job['_letter']
    if 'received' in data:
        asked = {'received': data.get('received') or None, 'way': text_field(data, 'way', 30), 'place': text_field(data, 'place', 5) or 'pl'}
        plan_of(letter, **asked)
        job['_asked'] = asked
    fields = data.get('fields') if isinstance(data.get('fields'), dict) else {}
    for name, value in fields.items():
        reading.correct_field(letter, name, value)
    if data.get('confirmed') is True:
        for name, field in letter.fields.items():
            if field['value']:
                letter.fields[name] = {**field, 'unsure': False}
    return api_response(data=view_of(job))


@letters_bp.route('/letters/count', methods=['POST'])
def count_term():
    data = json_body()
    try:
        start = date.fromisoformat(data.get('start'))
    except (TypeError, ValueError):
        raise CodedError('err_letter_day', 'This is not a date') from None
    counted = count(start, data.get('amount'), data.get('unit') if data.get('unit') in UNITS else '', data.get('moves') is not False)
    holidays = RULES['holidays']
    return api_response(data=plain({
        'last': counted.last, 'plain': counted.plain, 'moved': counted.moved, 'free': counted.free, 'left': (counted.last - date.today()).days, 'checked_on': CHECKED_ON,
        'sources': [{'base': item['base'], 'journal': RULES['acts'][item['act']]['journal'], 'url': RULES['acts'][item['act']]['url']} for item in (RULES['counting']['work'], RULES['counting']['office'], holidays)]}))


def chosen_item(made, index):
    items = made['items']
    if not index.isdigit() or int(index) >= len(items) or items[int(index)]['state'] != 'dated':
        raise CodedError('err_letter_term', 'There is no date to save')
    return items[int(index)]


@letters_bp.route('/letters/<job_id>/calendar.ics', methods=['GET'])
def save_calendar(job_id):
    job = read_job(job_id)
    item = chosen_item(plan_of(job['_letter'], **job['_asked']), request.args.get('item', ''))
    data = output.calendar_file(job['_letter'], item, language_asked())
    return Response(data, mimetype='text/calendar', headers={'Content-Disposition': f'attachment; filename="{item["last"].isoformat()}.ics"'})


@letters_bp.route('/letters/<job_id>/reply', methods=['POST'])
def save_reply(job_id):
    job, language = read_job(job_id), language_asked(json_body())
    letter, asked = job['_letter'], job['_asked']
    made = plan_of(letter, **asked)
    title = {'pl': 'Szkic odpowiedzi', 'de': 'Antwortentwurf', 'es': 'Borrador de respuesta'}.get(language, 'Draft reply')
    path = new_path(f'{title} {date.today().isoformat()}', 'docx')
    output.write_reply(path, letter, language, made['rule'], made['received'], made['way'])
    return api_response(data=finished_file(client_id(), path, re.sub(r'\.docx$', '', path.replace('\\', '/').rsplit('/', 1)[-1]), 'docx', source='pdf'))
