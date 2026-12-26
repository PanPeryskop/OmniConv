import errno
import re
import sqlite3

from flask import jsonify, render_template, request

PATH_PREFIX = re.compile(r'(?:[A-Za-z]:[\\/]+|(?<![\w:/.])/)(?:[^\\/:*?"<>|\r\n\']+[\\/]+)+')


def public_message(error) -> str:
    return PATH_PREFIX.sub('', str(error))[:500]


GENERAL_CODES = {
    'err_sound_failed', 'err_speech_failed', 'err_ocr_failed', 'err_compress_failed', 'err_conversion_failed', 'err_steps_failed',
    'err_pdf_failed', 'err_pdf_edit',
}
DISK_FULL_NUMBERS = (errno.ENOSPC, errno.EDQUOT)
DISK_FULL_WINDOWS = (39, 112)
NO_MEMORY_WINDOWS = (8, 14, 1455)
REASONS_IN_TEXT = (
    ('err_disk_full', re.compile(r'no space left on device|not enough space on the disk|not enough free disk space|database or disk is full', re.I)),
    ('err_graphics_memory', re.compile(r'(?:cuda|gpu|nvenc|OpenEncodeSession).{0,80}out of memory|out of memory.{0,80}(?:cuda|gpu)', re.I | re.S)),
    ('err_memory', re.compile(r'\bMemoryError\b|out of memory|cannot allocate memory|unable to allocate|insufficient memory|\bbad(?: |_)alloc|malloc .{0,40}failed', re.I)),
)


def shortage_code(error):
    if isinstance(error, OSError):
        if error.errno in DISK_FULL_NUMBERS or getattr(error, 'winerror', None) in DISK_FULL_WINDOWS:
            return 'err_disk_full'
        if error.errno == errno.ENOMEM or getattr(error, 'winerror', None) in NO_MEMORY_WINDOWS:
            return 'err_memory'
    if isinstance(error, sqlite3.Error) and getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_FULL:
        return 'err_disk_full'
    if isinstance(error, MemoryError):
        return 'err_memory'
    return next((code for code, pattern in REASONS_IN_TEXT if pattern.search(str(error))), None)


def says_more(code):
    return isinstance(code, str) and code not in GENERAL_CODES


def error_code_of(error, fallback):
    own = getattr(error, 'code', None)
    if says_more(own):
        return own
    seen, cause = set(), error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        found = shortage_code(cause)
        if found:
            return found
        if says_more(getattr(cause, 'code', None)):
            return cause.code
        cause = cause.__cause__ or (None if cause.__suppress_context__ else cause.__context__)
    return own if isinstance(own, str) else fallback


class CodedError(Exception):
    def __init__(self, code, message='', **details):
        super().__init__(message or code)
        self.code = code
        self.details = details


class ConversionError(Exception):
    code = None

    def __init__(self, message: str, status_code: int = 400, code: str = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        if code:
            self.code = code


class UnsupportedFormatError(ConversionError):
    def __init__(self, format_type: str, supported: list = None):
        message = f"Unsupported format: {format_type}"
        if supported:
            message += f". Supported formats: {', '.join(supported)}"
        super().__init__(message, 400)


class FileTooLargeError(ConversionError):
    def __init__(self, max_size_mb: int):
        message = f"File exceeds maximum size limit of {max_size_mb}MB"
        super().__init__(message, 413)


class FileNotFoundError(ConversionError):
    def __init__(self, file_id: str):
        message = f"File not found: {file_id}"
        super().__init__(message, 404)


class PasswordRequiredError(ConversionError):
    code = 'err_pdf_password'

    def __init__(self):
        message = "Password required for encrypted PDF"
        super().__init__(message, 401)


class InvalidPasswordError(ConversionError):
    code = 'err_pdf_wrong_password'

    def __init__(self):
        message = "Invalid password for encrypted PDF"
        super().__init__(message, 401)


class OCRError(ConversionError):
    def __init__(self, detail: str = None, code: str = 'err_ocr_failed'):
        message = "OCR processing failed"
        if detail:
            message += f": {detail}"
        super().__init__(message, 500)
        self.code = code


class ConversionJobNotFoundError(ConversionError):
    def __init__(self, job_id: str):
        message = f"Conversion job not found: {job_id}"
        super().__init__(message, 404)


def register_error_handlers(app):
    @app.errorhandler(ConversionError)
    def handle_conversion_error(error):
        response = {
            'success': False,
            'error': {
                'type': error.__class__.__name__,
                'code': error.code,
                'message': public_message(error.message)
            },
            'data': None
        }
        return jsonify(response), error.status_code

    @app.errorhandler(413)
    def handle_file_too_large(error):
        response = {
            'success': False,
            'error': {
                'type': 'FileTooLargeError',
                'message': 'File exceeds maximum upload size'
            },
            'data': None
        }
        return jsonify(response), 413

    @app.errorhandler(404)
    def handle_not_found(error):
        wants_page = request.method == 'GET' and request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html'
        if wants_page and not request.path.startswith(('/api/', '/static/')):
            return render_template('404.html'), 404
        response = {
            'success': False,
            'error': {
                'type': 'NotFoundError',
                'message': 'Resource not found'
            },
            'data': None
        }
        return jsonify(response), 404

    @app.errorhandler(500)
    def handle_internal_error(error):
        response = {
            'success': False,
            'error': {
                'type': 'InternalError',
                'message': 'An internal error occurred. Please try again.'
            },
            'data': None
        }
        return jsonify(response), 500
