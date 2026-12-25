import io
import os

from flask import Blueprint, request, send_file

from ..services.translation.memory import MAX_CSV, glossaries, read_csv, translation_memory, write_csv
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import clean_filename
from .api_anki import handle_anki_error
from .api_common import api_response, json_body

translate_bp = Blueprint('translate', __name__)
translate_bp.register_error_handler(CodedError, handle_anki_error)


def listed(**extra):
    return api_response(data={'glossaries': glossaries.list(client_id()), 'remembered': translation_memory.count(client_id()), **extra})


@translate_bp.route('/glossaries', methods=['GET'])
def list_glossaries():
    return listed()


@translate_bp.route('/glossaries/<glossary_id>', methods=['GET'])
def get_glossary(glossary_id):
    return api_response(data=glossaries.load(glossary_id, client_id()))


@translate_bp.route('/glossaries', methods=['POST'])
def save_glossary():
    data = json_body()
    return listed(id=glossaries.save(client_id(), data.get('title'), data.get('terms'), data.get('id') if isinstance(data.get('id'), str) else None))


@translate_bp.route('/glossaries/<glossary_id>', methods=['DELETE'])
def delete_glossary(glossary_id):
    if not glossaries.delete(glossary_id, client_id()):
        raise CodedError('err_glossary_gone', 'This glossary no longer exists')
    return listed()


@translate_bp.route('/glossaries/import', methods=['POST'])
def import_glossary():
    file = request.files.get('file')
    if not file or not file.filename:
        raise CodedError('err_no_file', 'Add a file first')
    terms = read_csv(file.stream.read(MAX_CSV + 1))
    return listed(id=glossaries.save(client_id(), os.path.splitext(clean_filename(file.filename))[0], terms))


@translate_bp.route('/glossaries/<glossary_id>/export', methods=['GET'])
def export_glossary(glossary_id):
    found = glossaries.load(glossary_id, client_id())
    return send_file(io.BytesIO(write_csv(found['terms'])), mimetype='text/csv', as_attachment=True, download_name=clean_filename(f'{found["title"]}.csv'))


@translate_bp.route('/translation-memory', methods=['DELETE'])
def clear_memory():
    translation_memory.clear(client_id())
    return listed()
