from ..library import library
from . import checks, gaps, pages, references, sheet, sheet_print, topic
from .drafts import drafts
from .writer import Gatherer

KINDS = ('sheet', 'check', 'topic', 'gaps', 'refs')
WITH_ALL = ('check', 'topic')
WORKING, STOPPED, DONE = 'working', 'stopped', 'done'


def past_questions(library_id):
    past = library.latest_study(library_id, 'past')
    return [question['text'] for test in past['body']['tests'] for question in test['questions']] if past else ()


def make_sheet(writer, owner, library_id, request, with_model, _known):
    material = writer.collect(owner, request['files'])
    made = sheet.make(writer, material, with_model, past_questions(library_id))
    labels = sheet_print.LABELS['en']
    return {**made, **material.about(), 'chosen': sheet_print.first_choice(made['items'], labels, with_model)}


def make_check(writer, owner, _library_id, request, with_model, _known):
    material = writer.collect(owner, request['files'])
    return {**checks.make(writer, material, with_model), **material.about()}


def make_topic(writer, owner, library_id, request, with_model, known):
    files = request['files']
    if known and files is not None:
        files = [file_id for file_id in library.file_ids(library_id) if file_id not in request['excluded']]
    return topic.make(writer, owner, request['topic'], files, with_model, known)


def make_gaps(writer, owner, _library_id, request, with_model, known):
    material = writer.collect(owner, request['files'], request['notes'])
    return {**gaps.make(writer, material, request['notes'], with_model, known), **material.about()}


def make_refs(writer, owner, _library_id, request, with_model, known):
    return references.make(writer, owner, request['files'], with_model, known)


MAKERS = {'sheet': make_sheet, 'check': make_check, 'topic': make_topic, 'gaps': make_gaps, 'refs': make_refs}


def running(body, jobs):
    return body.get('state') == WORKING and (jobs.get(body.get('job')) or {}).get('status') == 'processing'


def seen_now(study, jobs):
    body = study['body']
    return {**study, 'body': {**body, 'state': STOPPED}} if body.get('state') == WORKING and not running(body, jobs) else study


def begin(library_id, kind, title, request):
    return library.save_study(library_id, kind, title, {'request': request, 'state': WORKING})


def carry_out(study_id, owner, library_id, kind, with_model, job, writer):
    def started(body):
        return {**{key: value for key, value in body.items() if key != 'error'}, 'state': WORKING, 'job': job['job_id']}

    body = library.change_study(study_id, started)
    if body is None:
        return None
    writer.on_progress = lambda **values: job.update(values)
    writer.units = drafts.of(study_id)
    try:
        made = MAKERS[kind](writer, owner, library_id, body['request'], with_model, body if 'files' in body else None)
        writer.check_cancelled()
    except Exception as error:
        code = getattr(error, 'code', None) or 'err_gather_failed'
        failure = {} if code == 'err_cancelled' else {'error': {'code': code, 'details': getattr(error, 'details', {})}}
        library.change_study(study_id, lambda body: {**body, 'state': STOPPED, **failure})
        raise
    saved = library.change_study(study_id, lambda body: {'request': body['request'], **made, 'state': DONE})
    drafts.drop(study_id)
    return {'study_id': study_id} if saved else None


def forgotten(kind, body, held):
    if kind == 'refs' and 'entries' in body:
        return references.without_files(body, held)
    if kind == 'gaps' and 'facts' in body:
        body = gaps.without_files(body, held)
    if kind in ('check', 'gaps') and 'pairs' in body:
        return {**body, 'pairs': [pair for pair in body['pairs'] if all(side['place']['file_id'] in held for side in pair['sides'])], 'files': [file for file in body['files'] if file['file_id'] in held]}
    if kind == 'topic' and 'facts' in body:
        return {**topic.without_sources(body, {file_id for file_id in body['stamps'] if file_id not in held}, {}), 'files': [file for file in body['files'] if file['file_id'] in held],
                'stamps': {file_id: stamp for file_id, stamp in body['stamps'].items() if file_id in held}} if set(body['stamps']) - held else body
    return body


def new_writer():
    return Gatherer()


def write_file(study, file_format, target, language):
    if study['kind'] != 'sheet':
        return pages.write_file(study, file_format, target, language)
    labels, body = sheet_print.LABELS[language], study['body']
    items = [item for item in body['items'] if item['id'] in set(body['chosen'])]
    write = sheet_print.write_docx if file_format == 'docx' else sheet_print.write_pdf
    write(items, target, labels)
