import re

from flask import jsonify, render_template, request

PATH_PREFIX = re.compile(r'(?:[A-Za-z]:[\\/]+|(?<![\w:/.])/)(?:[^\\/:*?"<>|\r\n\']+[\\/]+)+')


def public_message(error) -> str:
    return PATH_PREFIX.sub('', str(error))[:500]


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
