import os
from datetime import datetime

from flask import Blueprint, Response, current_app, request

from ..services import anki_source, speech
from ..services.lecture_note import checked_marks
from ..services.live_lecture import live_lectures, wav_head
from ..services.meeting_note import checked_turns, with_labels
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.slots import heavy_slots
from .api_anki import handle_anki_error, keep_source, safe_name, start_job
from .api_common import api_response, conversion_jobs, json_body, known, text_field
from .api_lecture import LectureWorker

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
    lecture_id = live_lectures.start(client_id(), language if known(language, speech.LANGUAGES) else 'auto')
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
    about, spoken = 'meeting' if data.get('about') == 'meeting' else 'lecture', data.get('ui_language')
    length = live_lectures.seconds(lecture_id)
    mine = checked_turns(data.get('mine'), length)
    worker = LectureWorker(data.get('note') is not False, about, spoken)
    file_id = keep_source(path, name, anki_source.build_material('speech', {'seconds': round(live_lectures.seconds(lecture_id))}))['file_id']
    app = current_app._get_current_object()

    def finish(job):
        worker.listening(job)
        try:
            live_lectures.save_sound(lecture_id, path, worker.service.stopped)
            try:
                found = worker.service.transcribe(path, lecture['language'])
            except speech.SpeechError:
                if not draft:
                    raise
                found = {'language': None if lecture['language'] == 'auto' else lecture['language'], 'cues': draft}
        except speech.SpeechCancelled:
            return None
        with app.app_context():
            source = conversion_jobs[file_id]
            source['anki'] = anki_source.apply_speech({**source['anki'], 'marks': lecture['marks'], 'about': about}, with_labels(found, getattr(worker.service, 'segments', None), mine, length, spoken))
            result = worker.keep(job, owner, title, {file_id: source})
        live_lectures.drop(lecture_id)
        return {'file_id': file_id, **result}

    return start_job('live', worker, finish, slots=heavy_slots)
