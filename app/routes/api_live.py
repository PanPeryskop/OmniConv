import os
from datetime import datetime

from flask import Blueprint, Response, current_app, request

from ..services import anki_source, speech
from ..services.lecture_note import LectureNote
from ..services.library import library
from ..services.live_lecture import checked_marks, live_lectures, marked_moments, wav_head
from ..services.llm import LLMService
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.slots import heavy_slots
from .api_anki import STATUS_ERRORS, handle_anki_error, keep_source, safe_name, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field

live_bp = Blueprint('live', __name__)
live_bp.register_error_handler(CodedError, handle_anki_error)

MAX_TITLE = 120
SHORTEST = 2
PIECE = 1024 * 1024


def lecture_title(lecture):
    return datetime.fromtimestamp(lecture['created_at']).strftime('%Y-%m-%d %H.%M')


def owned_lecture(lecture_id):
    found = live_lectures.owned(lecture_id, client_id())
    if not found:
        raise CodedError('err_live_missing', 'This recording no longer exists')
    return found


@live_bp.route('/live', methods=['GET'])
def list_live():
    return api_response(data={'items': live_lectures.list(client_id())})


@live_bp.route('/live', methods=['POST'])
def start_live():
    if not speech.speech_models.usable():
        raise CodedError('err_speech_model_missing', 'The speech model is not downloaded yet')
    language = json_body().get('language')
    lecture_id = live_lectures.start(client_id(), language if language in speech.LANGUAGES else 'auto')
    live_lectures.listener(owned_lecture(lecture_id))
    return api_response(data={'id': lecture_id})


@live_bp.route('/live/<lecture_id>', methods=['GET'])
def live_state(lecture_id):
    lecture = owned_lecture(lecture_id)
    listener = live_lectures.listeners.get(lecture_id)
    heard = listener.snapshot(max(0, request.args.get('since', 0, type=int))) if listener else {'cues': [], 'draft': '', 'state': 'off'}
    return api_response(data={**heard, 'seconds': live_lectures.seconds(lecture_id), 'marks': lecture['marks']})


@live_bp.route('/live/<lecture_id>/sound', methods=['POST'])
def add_sound(lecture_id):
    return api_response(data={'have': live_lectures.add_sound(owned_lecture(lecture_id), max(0, request.args.get('at', 0, type=int)), request.get_data())})


@live_bp.route('/live/<lecture_id>/sound', methods=['GET'])
def take_sound(lecture_id):
    lecture = owned_lecture(lecture_id)
    path = live_lectures.sound(lecture_id)
    size = os.path.getsize(path) // 2 * 2
    head = wav_head(size)

    def pieces():
        yield head
        left = size
        with open(path, 'rb') as handle:
            while left and (piece := handle.read(min(left, PIECE))):
                left -= len(piece)
                yield piece

    name = f'{lecture_title(lecture)}.wav'
    return Response(pieces(), mimetype='audio/wav', headers={'Content-Length': len(head) + size, 'Content-Disposition': f'attachment; filename="{name}"'})


@live_bp.route('/live/<lecture_id>/marks', methods=['PUT'])
def set_marks(lecture_id):
    owned_lecture(lecture_id)
    marks = checked_marks(json_body().get('marks'), live_lectures.seconds(lecture_id))
    live_lectures.set_marks(lecture_id, marks)
    return api_response(data={'marks': marks})


@live_bp.route('/live/<lecture_id>', methods=['DELETE'])
def delete_live(lecture_id):
    owned_lecture(lecture_id)
    live_lectures.drop(lecture_id)
    return api_response(data={'deleted': True})


@live_bp.route('/live/<lecture_id>/finish', methods=['POST'])
def finish_live(lecture_id):
    with live_lectures.ending:
        lecture, running = owned_lecture(lecture_id), live_lectures.finishing.get(lecture_id)
        if running and (conversion_jobs.get(running) or {}).get('status') == 'processing':
            return api_response(data={'job_id': running, 'status': 'processing'})
        response = begin_end(lecture_id, lecture, json_body(), client_id())
        live_lectures.finishing[lecture_id] = response.get_json()['data']['job_id']
        return response


def begin_end(lecture_id, lecture, data, owner):
    if live_lectures.seconds(lecture_id) < SHORTEST:
        raise CodedError('err_live_short', 'The recording is too short')
    title = safe_name(text_field(data, 'title', MAX_TITLE)) or lecture_title(lecture)
    name = f'{title}.m4a'
    path = os.path.join(str(current_app.config['UPLOAD_FOLDER']), f'{generate_file_id()}.m4a')
    draft = live_lectures.stop(lecture_id)
    service, writer = speech.SpeechService(), LectureNote()
    file_id = keep_source(path, name, anki_source.build_material('speech', {'seconds': round(live_lectures.seconds(lecture_id))}))['file_id']
    model = LLMService.anki_model()
    status = LLMService().model_status(model, max_age=2) if data.get('note') is not False else None
    can_write = status == 'ok'
    app = current_app._get_current_object()

    class Worker:
        @staticmethod
        def cancel():
            service.cancel()
            writer.cancel()

    def finish(job):
        share = 60 if can_write else 100
        service.on_progress = lambda **values: job.update(phase=f'live_{values.get("phase", "listening")}', progress=min(99, values.get('progress', 0) * share / 100))
        try:
            live_lectures.save_sound(lecture_id, path, service.stopped)
            try:
                found = service.transcribe(path, lecture['language'])
            except speech.SpeechError:
                if not draft:
                    raise
                found = {'language': None if lecture['language'] == 'auto' else lecture['language'], 'cues': draft}
        except speech.SpeechCancelled:
            return None
        with app.app_context():
            return keep(job, found)

    def keep(job, found):
        source = conversion_jobs[file_id]
        source['anki'] = anki_source.apply_speech(source['anki'], found)
        library_id = library.create(owner, title)
        library.set_files(library_id, [file_id], lambda _file_id: source)
        note_id, problem = None, STATUS_ERRORS.get(status)
        if can_write:
            writer.on_progress = lambda **values: job.update({**values, 'phase': 'live_note', **({'progress': 60 + values['progress'] * 0.39} if 'progress' in values else {})})
            try:
                note = writer.write([{**source['anki'], 'name': name, 'id': file_id, 'path': source['input_path']}])
                note['marks'] = marked_moments(lecture['marks'], source['anki'], found['cues'], name, file_id)
                note_id = library.add_note(library_id, note['title'], note)
            except CodedError as error:
                problem = error.code
        live_lectures.drop(lecture_id)
        return {'file_id': file_id, 'library_id': library_id, 'note_id': note_id, 'problem': problem, 'model': model}

    return start_job('live', Worker(), finish, slots=heavy_slots)
