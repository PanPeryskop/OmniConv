import os
from datetime import date

from flask import Blueprint, current_app, request

from ..services.anki_source import IMAGE_FORMATS, source_kind
from ..services.file_table import FileTable
from ..services.forms.fill import quiet_failures
from ..services.forms.values import in_groups
from ..services.invoices import checks, export, labels, payment, reading
from ..services.invoices.accounts import accounts, used_accounts
from ..services.invoices.ksef import ksef_number, read_invoice
from ..services.invoices.model import SCAN, XML
from ..services.invoices.render import invoice_html
from ..services.job_registry import registry
from ..services.steps.core import Context
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id, save_uploaded_file
from ..utils.local import is_local_request, local_only
from ..utils.remote import check_free_space
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, start_job
from .api_common import api_response, conversion_jobs, json_body, register_upload, text_field, unique_output_base
from .api_documents import model_status, owned_file, run_in_context

invoices_bp = Blueprint('invoices', __name__)
invoices_bp.register_error_handler(CodedError, handle_anki_error)

INVOICE_TYPES = ('xml', 'pdf', *IMAGE_FORMATS)
MAX_FILES = 1000
HIDING = {'other': 'other_account', 'lost': 'history_lost'}


def extension_of(name):
    return os.path.splitext(name)[1].lstrip('.').lower()


@invoices_bp.after_request
def never_kept(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def language_asked(data=None):
    return labels.language_of(request.args.get('ui_language', '') if data is None else text_field(data, 'ui_language', 8))


def read_job(job_id):
    job = conversion_jobs.owned(job_id)
    if not job or '_invoices' not in job:
        raise CodedError('err_file_missing', 'These invoices are no longer open')
    return job


def one_of(job, index):
    if not 0 <= index < len(job['_invoices']):
        raise CodedError('err_file_missing', 'Invoice not found')
    return job['_invoices'][index]


def compared(invoice):
    try:
        history = accounts.compare(invoice)
    except CodedError:
        history = {'state': 'lost', 'count': 0, 'saved': False}
    if history['state'] == 'first' and accounts.trouble():
        history['state'] = 'lost'
    return history if is_local_request() else {'state': history['state']}


def remarks(job, index, invoice, history, twins):
    found = checks.problems(invoice)
    if index in twins:
        found.insert(0, checks.problem(checks.BAD, 'repeated', file=job['_invoices'][twins[index]].file))
    elif history.get('again') and index not in job['_remembered']:
        found.insert(0, checks.problem(checks.BAD, 'repeated_saved'))
    if history['state'] == 'other':
        found.insert(0, checks.problem(checks.BAD, 'other_account', count=history['count']) if 'count' in history else checks.problem(checks.BAD, 'other_account_far'))
    return found


def described(found, language):
    return [{'level': problem['level'], 'code': problem['code'], 'text': labels.problem_text(problem, language)} for problem in found]


def row_of(job, index, invoice, twins, language):
    history = compared(invoice)
    found = [problem for problem in remarks(job, index, invoice, history, twins) if problem['level'] != checks.NOTE]
    level = checks.BAD if any(problem['level'] == checks.BAD for problem in found) else checks.LOOK if found else ''
    return {
        'index': index, 'file': invoice.file, 'number': invoice.number, 'seller': invoice.seller.name, 'issued': labels.day(invoice.issued, language), 'due': labels.day(invoice.last_due(), language),
        'total': labels.money(invoice.total, language), 'currency': invoice.currency, 'level': level, 'remarks': len(found),
    }


def transfer_view(invoice, history, language, private, known):
    transfer = payment.transfer_of(invoice, private=private)
    if transfer.code and history['state'] in HIDING and not known:
        transfer.reason, transfer.code = HIDING[history['state']], ''
    return {
        'name': transfer.name, 'account': in_groups(transfer.account), 'amount': labels.money(transfer.amount, language), 'currency': transfer.currency, 'title': transfer.title, 'ksef': transfer.ksef,
        'kind': transfer.kind, 'reason': transfer.reason, 'notes': transfer.notes, 'companies': payment.between_companies(invoice), 'picture': payment.qr_picture(transfer) if transfer.code else '',
    }


def page_html(invoice, language):
    body = invoice_html(invoice, language)
    for old, new in (('h3', 'h4'), ('h2', 'h4'), ('h1', 'h3')):
        body = body.replace(f'<{old}>', f'<{new}>').replace(f'</{old}>', f'</{new}>')
    return body


def field_name(name, language):
    if name in reading.NIPS:
        return export.heading(name, language)
    return labels.text(language, {'seller_name': 'seller', 'buyer_name': 'buyer', 'total': 'gross'}.get(name, name))


def view_of(job, index, language, private=False, known=False):
    invoice = one_of(job, index)
    history = compared(invoice)
    paper = invoice.source != XML
    return {
        'index': index, 'file': invoice.file, 'source': invoice.source, 'number': invoice.number, 'ksef': invoice.ksef, 'history': history,
        'problems': described(remarks(job, index, invoice, history, checks.repeated(job['_invoices'])), language),
        'fields': [{'name': name, 'label': field_name(name, language), **invoice.fields[name]} for name in reading.FIELDS] if paper else [],
        'file_id': job['_ids'][index] if paper else '', 'html': '' if paper else page_html(invoice, language), 'transfer': transfer_view(invoice, history, language, private, known),
    }


@invoices_bp.route('/invoices/upload', methods=['POST'])
def upload_file():
    upload = request.files.get('file')
    name = upload.filename if upload else ''
    if not name or extension_of(name) not in INVOICE_TYPES:
        raise CodedError('err_invoice_type', 'This file is not an invoice that can be read', name=name)
    folder = current_app.config['UPLOAD_FOLDER']
    check_free_space(folder, request.content_length or 0)
    return api_response(data=register_upload(*save_uploaded_file(upload, folder)))


def read_file(file, context, reader):
    if extension_of(file['name']) == 'xml':
        with open(file['path'], 'rb') as handle:
            return read_invoice(handle.read(), file['name']), True
    invoice, helped, source = reading.read_document(file, context, reader)
    conversion_jobs[file['id']]['anki'] = {**source, 'kind': source_kind(file['name'])}
    return invoice, helped


@invoices_bp.route('/invoices/read', methods=['POST'])
def read_invoices():
    data = json_body()
    given = data.get('file_ids')
    ids = list(dict.fromkeys(item for item in given if isinstance(item, str))) if isinstance(given, list) else []
    if not ids:
        raise CodedError('err_file_missing', 'Choose files')
    if len(ids) > MAX_FILES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_FILES)
    files = [owned_file(file_id) for file_id in ids]
    wrong = next((file['name'] for file in files if extension_of(file['name']) not in INVOICE_TYPES), None)
    if wrong:
        raise CodedError('err_invoice_type', 'This file is not an invoice that can be read', name=wrong)
    papers = any(extension_of(file['name']) != 'xml' for file in files)
    context = Context('', language_asked(data))

    def work(job, _uploads):
        job['phase'] = 'reading'
        reader = context.hold(FileTable()) if papers and model_status()[0] == 'ok' else None
        found, failed, alone = [], [], 0
        for number, file in enumerate(files):
            context.check()
            with context.part(number / len(files), 1 / len(files)):
                try:
                    with quiet_failures():
                        invoice, helped = read_file(file, context, reader)
                except CodedError as error:
                    if error.code == 'err_cancelled':
                        raise
                    failed.append({'file': file['name'], 'code': 'err_invoice_failed' if error.code == 'err_form_failed' else error.code})
                    continue
                context.report(1)
            alone += not helped
            found.append((invoice, file['id']))
        job['_invoices'], job['_ids'], job['_remembered'] = [invoice for invoice, _id in found], [file_id for _invoice, file_id in found], set()
        return {'job_id': job['job_id'], 'count': len(found), 'failed': failed, 'without_model': alone}

    return start_job('invoices', context, run_in_context(context, work), slots=heavy_slots if papers else None, file_ids=ids)


@invoices_bp.route('/invoices/<job_id>', methods=['GET'])
def list_invoices(job_id):
    job, language = read_job(job_id), language_asked()
    twins = checks.repeated(job['_invoices'])
    rows = [row_of(job, index, invoice, twins, language) for index, invoice in enumerate(job['_invoices'])]
    return api_response(data={'rows': rows, 'local': is_local_request(), 'history': accounts.trouble(), 'checked_on': labels.day(labels.CHECKED_ON, language)})


@invoices_bp.route('/invoices/<job_id>/<int:index>', methods=['GET'])
def show_invoice(job_id, index):
    return api_response(data=view_of(read_job(job_id), index, language_asked(), request.args.get('private') == '1', request.args.get('known') == '1'))


@invoices_bp.route('/invoices/<job_id>/<int:index>', methods=['PATCH'])
def change_invoice(job_id, index):
    job, data = read_job(job_id), json_body()
    invoice = one_of(job, index)
    fields = data.get('fields') if isinstance(data.get('fields'), dict) else {}
    if fields and invoice.source == XML:
        raise CodedError('err_invoice_field', 'A KSeF file cannot be changed')
    if 'ksef' in data:
        said = text_field(data, 'ksef', 60).strip()
        number = ksef_number(said)
        if said and len(said) != len(number):
            raise CodedError('err_invoice_ksef', 'This is not a right KSeF number')
        invoice.ksef = number
    for name, value in fields.items():
        reading.correct_field(invoice, name, value)
    if data.get('confirmed') is True:
        for name, field in invoice.fields.items():
            if field['value']:
                invoice.fields[name] = {**field, 'unsure': False}
    return api_response(data=view_of(job, index, language_asked(data)))


def worth_keeping(invoice):
    unsure = any(invoice.fields.get(name, {}).get('unsure') for name in ('seller_nip', 'number', 'account'))
    return bool(used_accounts(invoice)) and not unsure and not any(problem['code'] in ('seller_nip_wrong', 'account_wrong') for problem in checks.problems(invoice))


@invoices_bp.route('/invoices/<job_id>/remember', methods=['POST'])
@local_only
def remember(job_id):
    job, data = read_job(job_id), json_body()
    given = data.get('indexes')
    indexes = [index for index in given if type(index) is int] if isinstance(given, list) else range(len(job['_invoices']))
    kept = skipped = 0
    for index in indexes:
        invoice = one_of(job, index)
        state = accounts.compare(invoice)
        if not worth_keeping(invoice) or state['state'] == 'unknown' or state['state'] == 'other' and data.get('other') is not True:
            skipped += 1
            continue
        accounts.remember([invoice])
        if not state.get('again'):
            job['_remembered'].add(index)
        kept += 1
    return api_response(data={'kept': kept, 'skipped': skipped})


@invoices_bp.route('/invoices/accounts', methods=['GET'])
@local_only
def account_history():
    trouble = accounts.trouble()
    return api_response(data={**({'invoices': 0, 'companies': 0} if trouble == 'busy' else accounts.size()), 'trouble': trouble})


@invoices_bp.route('/invoices/accounts/seen', methods=['POST'])
@local_only
def history_seen():
    accounts.seen()
    return api_response(data={'trouble': accounts.trouble()})


@invoices_bp.route('/invoices/accounts', methods=['DELETE'])
@local_only
def forget_accounts():
    return api_response(data={'removed': accounts.clear()})


def finished_file(owner, path, title, kind, source='xml'):
    job_id = generate_file_id()
    registry.start(job_id, owner, 'steps', title, src=source, dst=kind)
    registry.complete(job_id, path)
    return {'job_id': job_id, 'filename': os.path.basename(path), 'download_url': f'/api/jobs/{job_id}/download'}


def new_path(title, extension):
    return unique_output_base(str(current_app.config['OUTPUT_FOLDER']), title, '', (f'.{extension}',)) + f'.{extension}'


@invoices_bp.route('/invoices/<job_id>/export', methods=['POST'])
def export_invoices(job_id):
    job, data, owner = read_job(job_id), json_body(), client_id()
    language, wanted, invoices = language_asked(data), data.get('format'), job['_invoices']
    title = f'{labels.text(language, "invoices")} {date.today().isoformat()}'
    if not invoices or wanted not in ('xlsx', 'zip', 'pdf'):
        raise CodedError('err_invoice_nothing', 'There is nothing to save')
    if wanted == 'pdf':
        invoice = one_of(job, data['index'] if type(data.get('index')) is int else -1)
        name = os.path.splitext(export.pdf_name(invoice, language))[0]
        path = new_path(name, 'pdf')
        export.write_invoice(invoice, path, language)
        return api_response(data=finished_file(owner, path, name, 'pdf'))
    if wanted == 'xlsx':
        twins = checks.repeated(invoices)
        notes = {
            index: [item['text'] for item in described(remarks(job, index, invoice, compared(invoice), twins), language) if item['level'] != checks.NOTE or invoice.source == SCAN]
            for index, invoice in enumerate(invoices)}
        path = new_path(title, 'xlsx')
        export.write_excel(path, invoices, notes, language)
        return api_response(data=finished_file(owner, path, title, 'xlsx'))
    path, context = new_path(title, 'zip'), Context('', language)

    def work(running, _uploads):
        running['phase'] = 'packing'

        def on_done(number):
            context.check()
            context.report(number / len(invoices))
        try:
            export.write_zip(path, invoices, context.folder, language, on_done)
        except BaseException:
            if os.path.exists(path):
                os.remove(path)
            raise
        return finished_file(owner, path, title, 'zip')

    return start_job('invoices', context, run_in_context(context, work))
