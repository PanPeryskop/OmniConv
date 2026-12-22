from flask import Blueprint

from ..services import study
from ..services.anki_decks import decks
from ..services.library import library, new_id
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from .api_anki import generation_sources, handle_anki_error, owned_source, public_source, require_model, start_job
from .api_common import api_response, conversion_jobs, json_body, text_field
from .api_library import owned_child, owned_library

study_bp = Blueprint('study', __name__)
study_bp.register_error_handler(CodedError, handle_anki_error)


def library_sources(library_id, file_ids=None):
    known = library.file_ids(library_id)
    wanted = [file_id for file_id in file_ids if file_id in known] if isinstance(file_ids, list) else known
    return generation_sources({'file_ids': wanted})


def shown(found):
    return {**found, 'body': study.hidden(found['body'])} if found['kind'] == 'test' else found


def owned_study(study_id, kind=None):
    found = owned_child('study', study_id)
    if kind and found['kind'] != kind:
        raise CodedError('err_library_missing', 'This item no longer exists')
    return found


def run(library_id, kind, title, work, study_id=None):
    require_model()
    writer = study.StudyWriter()

    def make(job):
        writer.on_progress = lambda **values: job.update(values)
        body = work(writer)
        writer.check_cancelled()
        saved = library.save_study(library_id, kind, title(body), body, study_id)
        return saved and {'study_id': saved}

    return start_job('study', writer, make)


def file_title(sources):
    return sources[0]['name'].rsplit('.', 1)[0] if len(sources) == 1 else ''


@study_bp.route('/library/<library_id>/tests', methods=['POST'])
def make_test(library_id):
    collection, data = owned_library(library_id), json_body()
    count, style = data.get('count', 10), data.get('style', 'mixed')
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= study.MAX_QUESTIONS or style not in study.STYLES:
        raise CodedError('err_anki_options', 'Unknown options')
    sources = library_sources(library_id, data.get('file_ids'))
    past = library.latest_study(library_id, 'past') if data.get('like_past') is True else None
    samples = [question['text'] for test in past['body']['tests'] for question in test['questions']] if past else ()
    return run(library_id, 'test', lambda _body: file_title(sources) or collection['title'], lambda writer: writer.test(sources, count, style, samples))


@study_bp.route('/library/<library_id>/explanations', methods=['POST'])
def explain_topic(library_id):
    owned_library(library_id)
    data = json_body()
    topic, text = text_field(data, 'topic', study.MAX_TOPIC), text_field(data, 'text', study.MAX_EXPLAINED)
    if not topic or len(text) < 20:
        raise CodedError('err_study_short', 'Name the topic and write at least a sentence about it')
    sources = library_sources(library_id)
    return run(library_id, 'explain', lambda _body: topic, lambda writer: writer.explain(sources, topic, text))


@study_bp.route('/library/<library_id>/past', methods=['POST'])
def add_past_tests(library_id):
    owned_library(library_id)
    tests, sources = generation_sources({'file_ids': json_body().get('file_ids')}), library_sources(library_id)
    known = library.latest_study(library_id, 'past')
    return run(library_id, 'past', lambda _body: '', lambda writer: writer.past(tests, known and known['body'], sources), known and known['id'])


@study_bp.route('/library/<library_id>/past/<test_id>', methods=['DELETE'])
def remove_past_test(library_id, test_id):
    owned_library(library_id)
    known = library.latest_study(library_id, 'past')
    if not known:
        raise CodedError('err_library_missing', 'This item no longer exists')
    tests = [test for test in known['body']['tests'] if test['id'] != test_id]
    if not tests:
        library.delete_study(known['id'])
        return api_response(data=None)
    places = {topic['name']: topic['places'] for topic in known['body']['topics']}
    library.change_study(known['id'], lambda _body: {'tests': tests, 'topics': study.StudyWriter.past_topics(tests, places)})
    return api_response(data=owned_study(known['id']))


@study_bp.route('/library/<library_id>/map', methods=['POST'])
def draw_map(library_id):
    owned_library(library_id)
    sources, known = library_sources(library_id), library.latest_study(library_id, 'map')
    return run(library_id, 'map', lambda _body: '', lambda writer: writer.map(sources), known and known['id'])


@study_bp.route('/library/studies/<study_id>', methods=['GET'])
def open_study(study_id):
    return api_response(data=shown(owned_study(study_id)))


@study_bp.route('/library/studies/<study_id>', methods=['DELETE'])
def delete_study(study_id):
    owned_study(study_id)
    library.delete_study(study_id)
    return api_response(data={'deleted': True})


def given_answers(body, data):
    given = data.get('answers') if isinstance(data.get('answers'), dict) else {}
    return {question['id']: given[question['id']][:study.MAX_ANSWER] for question in body['questions'] if isinstance(given.get(question['id']), str)}


@study_bp.route('/library/studies/<study_id>/answers', methods=['PUT'])
def keep_answers(study_id):
    found, data = owned_study(study_id, 'test'), json_body()
    if not found['body'].get('result'):
        library.change_study(study_id, lambda body: body if body.get('result') else {**body, 'answers': given_answers(body, data)})
    return api_response(data={'saved': True})


@study_bp.route('/library/studies/<study_id>/check', methods=['POST'])
def check_test(study_id):
    found, data = owned_study(study_id, 'test'), json_body()
    answers = given_answers(found['body'], data)
    library.change_study(study_id, lambda body: {**body, 'answers': answers})
    if any(question['kind'] == 'open' and answers.get(question['id'], '').strip() for question in found['body']['questions']):
        require_model()
    writer = study.StudyWriter()

    def check(job):
        writer.on_progress = lambda **values: job.update(values)
        body = writer.check(found['body'], answers)
        writer.check_cancelled()
        return library.change_study(study_id, lambda _body: body) and {'study_id': study_id}

    return start_job('study', writer, check)


@study_bp.route('/library/studies/<study_id>/again', methods=['POST'])
def try_again(study_id):
    found = owned_study(study_id, 'test')
    body = {key: value for key, value in found['body'].items() if key != 'result'}
    fresh = library.save_study(found['library_id'], 'test', found['title'], {**body, 'answers': {}})
    return api_response(data={'study_id': fresh})


@study_bp.route('/library/studies/<study_id>/cards', methods=['POST'])
def make_cards(study_id):
    found = owned_study(study_id, 'test')
    cards = study.weak_cards(found['body']) if found['body'].get('result') else []
    if not cards:
        raise CodedError('err_study_no_cards', 'There is nothing to make cards from')
    sources = []
    for file_id in dict.fromkeys(card['source']['file_id'] for card in cards if card['source'].get('file_id')):
        try:
            owned_source(file_id)
            sources.append(public_source(file_id))
        except CodedError:
            continue
    deck_id = new_id()
    state = {'cards': cards, 'sources': sources, 'view': 'review', 'deck': found['title']}
    if not decks.save(deck_id, client_id(), found['title'], state, conversion_jobs.owned):
        raise CodedError('err_anki_deck_save', 'The deck could not be saved')
    return api_response(data={'deck_id': deck_id, 'count': len(cards)})
