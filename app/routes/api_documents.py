import logging
import os
import shutil
import tempfile

import pymupdf
from flask import Blueprint, current_app

from ..services import anki_source, file_table, pdf_compare, personal_data, table_review
from ..services.formats import outputs_for
from ..services.job_registry import registry
from ..services.llm import LLMService
from ..services.reviews import reviews
from ..services.steps.core import Context, Item, StepsStopped
from ..services.steps.documents import convert_with, read_material, readable_pdf
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.slots import heavy_slots
from .api_anki import STATUS_ERRORS, handle_anki_error, keep_source, safe_name, start_job
from .api_common import api_response, conversion_jobs, json_body, register_result_file, text_field, touch_file, unique_output_base

logger = logging.getLogger(__name__)

documents_bp = Blueprint('documents', __name__)
documents_bp.register_error_handler(CodedError, handle_anki_error)

MAX_TABLE_FILES = 100
COVERED = 0.5


def owned_file(file_id):
    job = conversion_jobs.owned(file_id) if isinstance(file_id, str) else None
    if not job or not os.path.isfile(job.get('input_path', '')):
        raise CodedError('err_file_missing', 'File not found')
    touch_file(file_id)
    return {'id': file_id, 'path': job['input_path'], 'name': job['original_filename'], 'owner': client_id()}


def keep_table(owner, files, columns, rows, sources, language):
    title = files[0]['name'] if len(files) == 1 else f'{files[0]["name"]} +{len(files) - 1}'
    job_id = generate_file_id()
    registry.start(job_id, owner, 'steps', title, src=os.path.splitext(files[0]['name'])[1].lstrip('.').lower(), dst='table')
    try:
        review_id = table_review.keep(owner, title, columns, rows, sources, language, job_id)
    except Exception:
        logger.exception('The table could not be kept for later')
        registry.fail(job_id, error_code='err_table_failed')
        registry.delete(job_id, owner)
        return None
    registry.complete(job_id, None, output_size=reviews.size(review_id))
    return review_id


def model_status():
    model = LLMService.anki_model()
    return LLMService().model_status(model, max_age=2), model


def scanned(path):
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise CodedError('err_pdf_password', 'The PDF is protected with a password')
        for page in doc:
            area = abs(page.rect.width * page.rect.height) or 1
            if not page.get_text().strip() and any(pymupdf.Rect(info['bbox']).get_area() / area > COVERED for info in page.get_image_info()):
                return True
    return False


def as_readable_pdf(file, context, uploads):
    item, path = Item(file['path'], file['name']), file['path']
    if item.extension != 'pdf':
        path = convert_with(item, 'pdf', {}, context)[0].path
    with context.part(0.3, 0.7):
        if scanned(path):
            target = context.target('readable.pdf')
            readable_pdf(path, target, context)
            path = target
    if path == file['path']:
        return file['id'], path
    kept = os.path.join(uploads, f'{generate_file_id()}.pdf')
    shutil.move(path, kept)
    name = f'{os.path.splitext(file["name"])[0]}.pdf'
    return register_result_file(kept, name, file['owner']), kept


def run_in_context(context, work):
    uploads = str(current_app.config['UPLOAD_FOLDER'])

    def run(job):
        def report(percent, _phase=None):
            job['progress'] = max(job['progress'], min(99, percent))
        context.on_progress = report
        with tempfile.TemporaryDirectory(dir=uploads, ignore_cleanup_errors=True) as folder:
            context.folder = folder
            try:
                return work(job, uploads)
            except StepsStopped:
                return None
    return run


@documents_bp.route('/compare', methods=['POST'])
def compare_files():
    data = json_body()
    files = [owned_file(data.get(side)) for side in ('left', 'right')]
    for file in files:
        if not file['name'].lower().endswith('.pdf') and 'pdf' not in outputs_for(file['name']):
            raise CodedError('err_compare_type', 'This file cannot be compared', name=file['name'])
    context = Context('', text_field(data, 'ui_language', 8) or 'en')

    def work(job, uploads):
        ready = []
        for number, file in enumerate(files):
            with context.part(number * 0.4, 0.4):
                ready.append(as_readable_pdf(file, context, uploads))
        result = pdf_compare.compare(ready[0][1], ready[1][1], lambda share: context.report(0.8 + share * 0.2), context.check)
        for side, (file_id, _path), file in zip(('left', 'right'), ready, files, strict=True):
            result[side].update(file_id=file_id, name=file['name'])
        return result

    return start_job('compare', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id'] for file in files])


@documents_bp.route('/table', methods=['POST'])
def make_table():
    data = json_body()
    columns = file_table.checked_columns(data.get('columns'))
    ids = data.get('file_ids') if isinstance(data.get('file_ids'), list) else []
    if len(ids) > MAX_TABLE_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_TABLE_FILES)
    files = [owned_file(file_id) for file_id in dict.fromkeys(file_id for file_id in ids if isinstance(file_id, str))]
    if not files:
        raise CodedError('err_anki_no_material', 'Add a file')
    for file in files:
        anki_source.source_kind(file['name'])
    status, model = model_status()
    if status != 'ok':
        raise CodedError(STATUS_ERRORS.get(status, 'err_anki_llm_offline'), 'The language model is not available', model=model)
    many, whole = data.get('many') is True, data.get('whole') is True
    context = Context('', text_field(data, 'ui_language', 8) or 'en')
    table = context.hold(file_table.FileTable())

    def work(job, _uploads):
        sources, problems = [], {}
        for number, file in enumerate(files):
            context.check()
            job['phase'] = 'reading'
            with context.part(number / len(files) * 0.5, 0.5 / len(files)):
                try:
                    material = read_material(Item(file['path'], file['name']), context)
                except CodedError as error:
                    if error.code == 'err_cancelled':
                        raise
                    problems[number] = error.code
                    continue
                context.report(1)
            sources.append((number, {**material, 'name': file['name'], 'id': keep_source(file['path'], file['name'], material)['file_id'], 'path': file['path']}))
        context.check()
        job['phase'] = 'filling'
        done = lambda count: context.report(0.5 + 0.5 * count / len(sources))
        found = dict(zip((number for number, _source in sources), table.build([source for _number, source in sources], columns, many, done, whole), strict=True))
        rows, failed, partial = [], [], []
        for number, file in enumerate(files):
            problem = problems.get(number) or found[number]['problem']
            if problem:
                failed.append({'file': file['name'], 'code': problem})
                continue
            rows += [{'file': file['name'], 'cells': cells} for cells in found[number]['rows']]
            if found[number]['lost'] or found[number]['read']:
                partial.append({'file': file['name'], **{key: found[number].get(key) for key in ('lost', 'read', 'total', 'unit')}})
        review_id = keep_table(files[0]['owner'], files, columns, rows, [source for _number, source in sources], context.language) if rows else None
        return {'columns': columns, 'rows': rows, 'failed': failed, 'partial': partial, 'review_id': review_id}

    return start_job('table', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id'] for file in files])


@documents_bp.route('/table/export', methods=['POST'])
def export_table():
    data = json_body()
    columns = file_table.checked_columns(data.get('columns'))
    rows = file_table.checked_rows(data.get('rows'), len(columns))
    language = text_field(data, 'ui_language', 8)
    title = safe_name(text_field(data, 'title', 120)) or file_table.SHEETS.get(language, file_table.SHEETS['en'])[0]
    path = unique_output_base(str(current_app.config['OUTPUT_FOLDER']), title, '', ('.xlsx',)) + '.xlsx'
    file_table.write_table(path, columns, rows, language)
    job_id = generate_file_id()
    registry.start(job_id, client_id(), 'steps', title, src='xlsx', dst='table')
    registry.complete(job_id, path)
    return api_response(data={'job_id': job_id, 'filename': os.path.basename(path), 'download_url': f'/api/jobs/{job_id}/download'})


@documents_bp.route('/pdf/private', methods=['POST'])
def find_private():
    data = json_body()
    file = owned_file(data.get('file_id'))
    if not file['name'].lower().endswith('.pdf'):
        raise CodedError('err_compare_type', 'This file is not a PDF', name=file['name'])
    wanted = data.get('kinds') if isinstance(data.get('kinds'), list) else []
    kinds = [kind for kind in personal_data.PATTERNS if kind in wanted]
    given = data.get('words') if isinstance(data.get('words'), list) else []
    phrases = [('word', ' '.join(word.split())[:200]) for word in given[:personal_data.MAX_WORDS] if isinstance(word, str) and word.strip()]
    smart = data.get('names') is True
    if not kinds and not phrases and not smart:
        raise CodedError('err_private_nothing', 'Choose what to look for')
    context = Context('', text_field(data, 'ui_language', 8) or 'en')
    helper = context.hold(personal_data.PersonalData())

    def work(job, uploads):
        with context.part(0, 0.4):
            file_id, path = as_readable_pdf(file, context, uploads)
        problem, details = None, {}
        found = list(phrases)
        if smart:
            status, model = model_status()
            if status == 'ok':
                shares = []

                def report(part):
                    shares.append(part)
                    context.report(0.4 + 0.5 * sum(shares))
                try:
                    found += helper.names(personal_data.read_texts(path), report)
                except CodedError as error:
                    if error.code == 'err_cancelled':
                        raise
                    problem, details = error.code, error.details
            else:
                problem, details = STATUS_ERRORS.get(status, 'err_anki_llm_offline'), {'model': model}
        matches, truncated = personal_data.find(path, kinds, found, context.check)
        return {'file_id': file_id, 'matches': matches, 'truncated': truncated, 'problem': problem, 'details': details}

    return start_job('private', context, run_in_context(context, work), slots=heavy_slots, file_ids=[file['id']])
