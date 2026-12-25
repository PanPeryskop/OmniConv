from ...utils.exceptions import CodedError
from ...utils.file_handler import get_file_extension
from . import docx_file

HANDLERS = {'docx': docx_file}
OLD = {'doc': 'docx'}
SUBTITLES = ('srt',)
BILINGUAL = ('docx',)


def handler(path):
    found = HANDLERS.get(get_file_extension(str(path)))
    if not found:
        raise CodedError('err_steps_format', 'This file cannot be translated', name='', format='')
    return found


def extract(path, options=None):
    return handler(path).extract(path, options)


def apply(path, segments, target, options=None):
    handler(path).apply(path, segments, target, options)
