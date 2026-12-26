from flask import Blueprint

from ..utils.exceptions import CodedError
from ..services.doc_chat import MAX_HISTORY, MAX_QUESTION, DocumentChat
from ..services.library import ALL, all_of, library, new_id
from ..services.library_chat import LibraryChat
from ..services.llm import LLMService
from ..utils.client import client_id
from .api_anki import generation_sources, handle_anki_error, ids_of, json_body, require_model, start_job
from .api_common import conversion_jobs

chat_bp = Blueprint('chat', __name__)
chat_bp.register_error_handler(CodedError, handle_anki_error)


def past_turns(turns):
    turns = turns if isinstance(turns, list) else []
    return [
        {'question': turn['question'][:MAX_QUESTION], 'answer': turn['answer']}
        for turn in turns
        if isinstance(turn, dict) and not turn.get('unwritten') and turn.get('status', 'done') == 'done' and isinstance(turn.get('question'), str) and isinstance(turn.get('answer'), str)
    ][-MAX_HISTORY:]


def open_talk(data):
    if not isinstance(data.get('library_id'), str):
        return None
    if data['library_id'] != ALL and not library.owned(data['library_id'], client_id()):
        raise CodedError('err_library_missing', 'This collection no longer exists')
    talk = library.talk(data['talk_id'], client_id()) if isinstance(data.get('talk_id'), str) else {'id': None, 'turns': []}
    if not talk or talk.get('library_id', data['library_id']) != data['library_id']:
        raise CodedError('err_library_missing', 'This conversation no longer exists')
    return talk


@chat_bp.route('/chat/ask', methods=['POST'])
def ask_document():
    data = json_body()
    question = data['question'].strip() if isinstance(data.get('question'), str) else ''
    if not question:
        raise CodedError('err_chat_question', 'Write a question')
    if len(question) > MAX_QUESTION:
        raise CodedError('err_chat_question_long', 'The question is too long', max=MAX_QUESTION)
    talk = open_talk(data)
    if talk and data['library_id'] == ALL:
        return ask_library(talk, question, data.get('replace'))
    file_ids = data.get('file_ids') or (library.file_ids(data['library_id']) if talk else None)
    sources = generation_sources({'file_ids': file_ids, 'chapters': data.get('chapters')})
    require_model()
    replaced = data.get('replace')
    history = past_turns([turn for turn in talk['turns'] if turn['id'] != replaced] if talk else data.get('history'))
    saved = conversion_jobs[sources[0]['id']].setdefault('chat_notes', {})
    chat = DocumentChat()

    def ask(job):
        chat.on_progress = lambda **values: job.update(values)
        return chat.answer(sources, question, history, saved)

    if not talk:
        return start_job('chat', chat, ask, file_ids=ids_of(sources))
    return keep_turn(talk, data['library_id'], question, replaced, chat, ask, ids_of(sources))


def ask_library(talk, question, replaced):
    owner, chat = client_id(), LibraryChat()
    history = past_turns([turn for turn in talk['turns'] if turn['id'] != replaced])

    def ask(job):
        chat.on_progress = lambda **values: job.update(values)
        return chat.answer_all(owner, question, history, LLMService().chosen_status(LLMService.anki_model, max_age=2)[0] == 'ok')

    return keep_turn(talk, all_of(owner), question, replaced, chat, ask)


def keep_turn(talk, library_id, question, replaced, chat, ask, file_ids=()):
    talk_id, turn_id = talk['id'] or library.start_talk(library_id, question), new_id()

    def ask_and_keep(job):
        library.add_turn(talk_id, {'id': turn_id, 'question': question, 'answer': '', 'status': 'pending', 'job': job['job_id']}, replaced)
        try:
            result = ask(job)
            chat.check_cancelled()
        except Exception as error:
            code = getattr(error, 'code', None) or 'err_chat_failed'
            if code == 'err_cancelled':
                ended = {'status': 'stopped', 'answer': job.get('answer', '')}
            else:
                ended = {'status': 'failed', 'error': {'code': code, 'details': getattr(error, 'details', {})}}
            library.end_turn(talk_id, turn_id, ended)
            raise
        library.end_turn(talk_id, turn_id, {**result, 'status': 'done'})
        library.forget_answers()
        return result

    return start_job('chat', chat, ask_and_keep, details={'talk_id': talk_id, 'turn_id': turn_id}, file_ids=file_ids)
