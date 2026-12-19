from flask import Blueprint

from ..services.anki_source import AnkiError
from ..services.doc_chat import MAX_HISTORY, MAX_QUESTION, DocumentChat
from .api_anki import generation_sources, handle_anki_error, json_body, require_model, start_job
from .api_common import conversion_jobs

chat_bp = Blueprint('chat', __name__)
chat_bp.register_error_handler(AnkiError, handle_anki_error)


def past_turns(data):
    turns = data.get('history') if isinstance(data.get('history'), list) else []
    return [
        {'question': turn['question'][:MAX_QUESTION], 'answer': turn['answer']}
        for turn in turns[-MAX_HISTORY:]
        if isinstance(turn, dict) and isinstance(turn.get('question'), str) and isinstance(turn.get('answer'), str)
    ]


@chat_bp.route('/chat/ask', methods=['POST'])
def ask_document():
    data = json_body()
    question = data['question'].strip() if isinstance(data.get('question'), str) else ''
    if not question:
        raise AnkiError('err_chat_question', 'Write a question')
    if len(question) > MAX_QUESTION:
        raise AnkiError('err_chat_question_long', 'The question is too long', max=MAX_QUESTION)
    sources = generation_sources({'file_ids': data.get('file_ids'), 'chapters': data.get('chapters')})
    require_model()
    history = past_turns(data)
    saved = conversion_jobs[sources[0]['id']].setdefault('chat_notes', {})
    chat = DocumentChat()

    def ask(job):
        chat.on_progress = lambda **values: job.update(values)
        return chat.answer(sources, question, history, saved)

    return start_job('chat', chat, ask)
