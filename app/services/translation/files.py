from ...utils.exceptions import CodedError
from ...utils.file_handler import get_file_extension
from . import docx_file, epub_file, html_file, markdown_file, pdf_file, pptx_file, srt_file, xlsx_file

HANDLERS = {
    'docx': docx_file, 'md': markdown_file, 'markdown': markdown_file, 'html': html_file, 'htm': html_file, 'epub': epub_file, 'srt': srt_file,
    'pptx': pptx_file, 'xlsx': xlsx_file, 'pdf': pdf_file,
}
OLD = {'doc': 'docx', 'ppt': 'pptx'}
SUBTITLES = ('srt',)
BILINGUAL = ('docx', 'pdf')


def handler(path):
    found = HANDLERS.get(get_file_extension(str(path)))
    if not found:
        raise CodedError('err_steps_format', 'This file cannot be translated', name='', format='')
    return found


def extract(path, options=None):
    return handler(path).extract(path, options)


def apply(path, segments, target, options=None):
    return handler(path).apply(path, segments, target, options)
