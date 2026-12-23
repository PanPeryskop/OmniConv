import os
from pathlib import Path

from flask import Blueprint, current_app

from ..services import anki_source, speech
from ..services.lecture_note import LectureNote
from ..services.library import library
from ..services.llm import LLMService
from ..utils.client import client_id
from ..utils.exceptions import CodedError, ConversionError
from ..utils.file_handler import generate_file_id
from ..utils.slots import heavy_slots
from .api_anki import MAX_SOURCES, STATUS_ERRORS, handle_anki_error, source_from_file, start_job
from .api_common import conversion_jobs, json_body, known, touch_file

lecture_bp = Blueprint('lecture', __name__)
lecture_bp.register_error_handler(CodedError, handle_anki_error)

LISTENING_SHARE = 60


class LectureWorker:
    def __init__(self, writes=True):
        self.service, self.writer, self.reader = speech.SpeechService(), LectureNote(), None
        self.model = LLMService.anki_model()
        self.status = LLMService().model_status(self.model, max_age=2) if writes else None
        self.share = LISTENING_SHARE if self.status == 'ok' else 100

    def cancel(self):
        for part in (self.service, self.writer, self.reader):
            if part:
                part.cancel()

    def listening(self, job, begin=0, width=1):
        self.service.on_progress = lambda **values: job.update(
            phase=f'live_{values.get("phase", "listening")}', progress=min(99, (begin + width * values.get('progress', 0) / 100) * self.share))

    def keep(self, job, owner, title, sources, marks=None):
        library_id = library.create(owner, title)
        library.set_files(library_id, list(sources), sources.get)
        note_id, problem = None, STATUS_ERRORS.get(self.status)
        if self.status == 'ok':
            self.writer.on_progress = lambda **values: job.update({
                **values, 'phase': 'live_note', **({'progress': self.share + values['progress'] * (99 - self.share) / 100} if 'progress' in values else {})})
            try:
                note = self.writer.write([{**source['anki'], 'name': source['original_filename'], 'id': file_id, 'path': source['input_path']} for file_id, source in sources.items()])
                if marks:
                    note['marks'] = marks()
                note_id = library.add_note(library_id, note['title'], note)
            except CodedError as error:
                problem = error.code
        return {'library_id': library_id, 'note_id': note_id, 'problem': problem, 'model': self.model}


def opened_sources(file_ids):
    wanted = list(dict.fromkeys(file_id for file_id in file_ids if isinstance(file_id, str))) if isinstance(file_ids, list) else []
    if not wanted:
        raise CodedError('err_anki_no_material', 'Add a recording')
    if len(wanted) > MAX_SOURCES:
        raise CodedError('err_anki_too_many_files', 'Too many files', max=MAX_SOURCES)
    sources = {}
    for file_id in wanted:
        made = source_from_file(file_id, None)
        if made['status'] == 'empty':
            raise CodedError('err_anki_empty', 'The file has no text', name=made['filename'])
        if made['status'] == 'needs_speech' and not speech.speech_models.usable():
            raise CodedError('err_speech_model_missing', 'The speech model is not downloaded yet')
        sources[made['file_id']] = conversion_jobs[made['file_id']]
    return sources


def title_of(sources):
    first = next((source for source in sources.values() if source['anki']['kind'] == 'speech'), next(iter(sources.values())))
    return Path(first['original_filename']).stem


@lecture_bp.route('/lecture-notes', methods=['POST'])
def write_lecture_note():
    data, owner = json_body(), client_id()
    language = data.get('language') if known(data.get('language'), speech.LANGUAGES) else 'auto'
    sources, worker, folder = opened_sources(data.get('file_ids')), LectureWorker(), str(current_app.config['UPLOAD_FOLDER'])
    waiting = sorted((source for source in sources.values() if anki_source.status_of(source['anki']) in ('needs_ocr', 'needs_speech')), key=lambda source: source['anki']['kind'] == 'speech')
    app = current_app._get_current_object()

    def listen(source):
        hint = speech.hint_from(segment['text'] for other in sources.values() if other['anki']['kind'] != 'speech' for segment in other['anki']['segments'])
        found = worker.service.transcribe(source['input_path'], language, hint)
        sound = speech.compact_sound(source['input_path'], os.path.join(folder, f'{generate_file_id()}.m4a'), worker.service.stopped)
        source.update(anki=anki_source.apply_speech(source['anki'], found), input_path=sound)

    def look(job, source, begin, width):
        worker.reader = anki_source.ocr_service(lambda value: job.update(phase='lecture_reading', progress=min(99, (begin + width * value / 100) * worker.share)))
        material = anki_source.apply_ocr(source['anki'], source['input_path'], worker.reader, {'ocr_engine': 'rapid'})
        if material:
            source['anki'] = material

    def read(job, source, begin, width):
        if source['anki']['kind'] == 'speech':
            worker.listening(job, begin, width)
            listen(source)
        else:
            look(job, source, begin, width)

    def write(job):
        failed = {}
        for number, source in enumerate(waiting):
            try:
                read(job, source, number / len(waiting), 1 / len(waiting))
            except speech.SpeechCancelled:
                return None
            except (CodedError, ConversionError) as error:
                failed[id(source)] = error
            if job.get('cancel_requested'):
                return None
        ready = {file_id: source for file_id, source in sources.items() if id(source) not in failed}
        if not ready:
            raise next(iter(failed.values()))
        with app.app_context():
            result = {**worker.keep(job, owner, title_of(ready), ready), 'skipped': [source['original_filename'] for source in waiting if id(source) in failed]}
            if job.get('cancel_requested'):
                library.delete(result['library_id'], owner)
                return None
            for file_id in ready:
                touch_file(file_id)
        return result

    return start_job('lecture', worker, write, slots=heavy_slots, file_ids=sources)
