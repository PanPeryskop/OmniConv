import base64
import json
import re
from typing import NamedTuple

from ...utils.exceptions import CodedError

MAX_FILE = 200 * 1024 * 1024
ANSI = re.compile(r'\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07]*\x07|[@-_])')
OLD_NAMES = {'png': 'image/png', 'jpeg': 'image/jpeg', 'svg': 'image/svg+xml', 'html': 'text/html', 'latex': 'text/latex', 'text': 'text/plain'}
PICTURES = ('image/png', 'image/jpeg', 'image/gif', 'image/webp')


class Output(NamedTuple):
    kind: str
    data: dict


class NotebookCell(NamedTuple):
    kind: str
    source: str
    number: int
    outputs: list
    attachments: dict


class Notebook(NamedTuple):
    language: str
    lexer: str
    title: str
    cells: list


def joined(value):
    return ''.join(map(str, value)) if isinstance(value, list) else str(value if value is not None else '')


def plain(text):
    lines = []
    for line in ANSI.sub('', text).replace('\r\n', '\n').split('\n'):
        lines.append(line.rstrip('\r').rsplit('\r', 1)[-1])
    return '\n'.join(lines)


def output_of(item):
    kind = item.get('output_type')
    if kind == 'stream':
        return Output('stream', {'text/plain': plain(joined(item.get('text')))})
    if kind in ('error', 'pyerr'):
        return Output('error', {'text/plain': plain('\n'.join(map(str, item.get('traceback') or [])) or f'{item.get("ename")}: {item.get("evalue")}')})
    data = item.get('data') if isinstance(item.get('data'), dict) else {OLD_NAMES[key]: value for key, value in item.items() if key in OLD_NAMES}
    return Output('result', {key: value if key.endswith('json') else joined(value) for key, value in data.items()})


def cell_of(item):
    kind = item.get('cell_type')
    source = joined(item.get('source', item.get('input')))
    if kind == 'heading':
        return NotebookCell('markdown', f'{"#" * int(item.get("level") or 1)} {source}', None, [], {})
    attachments = {name: next(((key, joined(data)) for key, data in kinds.items() if key in PICTURES), None) for name, kinds in (item.get('attachments') or {}).items() if isinstance(kinds, dict)}
    number = item.get('execution_count', item.get('prompt_number'))
    outputs = [output_of(output) for output in item.get('outputs') or [] if isinstance(output, dict)]
    return NotebookCell(kind if kind in ('code', 'markdown') else 'raw', source, number if isinstance(number, int) else None, outputs, attachments)


def read_notebook(path):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise CodedError('err_document_too_large', 'The notebook is too large')
    try:
        given = json.loads(data.decode('utf-8-sig'))
        cells = given.get('cells')
        if cells is None:
            cells = [cell for sheet in given['worksheets'] for cell in sheet['cells']]
        meta = given.get('metadata') or {}
        language = meta.get('language_info') or {}
        name = str(language.get('name') or (meta.get('kernelspec') or {}).get('language') or 'python').lower()
        lexer = language.get('pygments_lexer')
        found = [cell_of(cell) for cell in cells if isinstance(cell, dict)]
        return Notebook(name, lexer if isinstance(lexer, str) else name, str(meta.get('title') or ''), found)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise CodedError('err_notebook_damaged', 'The notebook is damaged') from error


def picture_address(data):
    kind = next((key for key in PICTURES if data.get(key)), None)
    if kind:
        return f'data:{kind};base64,{re.sub(r"[^A-Za-z0-9+/=]", "", data[kind])}'
    if data.get('image/svg+xml'):
        return f'data:image/svg+xml;base64,{base64.b64encode(data["image/svg+xml"].encode()).decode()}'
    return ''
