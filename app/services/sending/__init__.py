import os

from ...utils.exceptions import CodedError
from .core import CHECKED, MAX_FILE, OFFICE, Clock, checked_choices

__all__ = ['CHECKED', 'checked_choices', 'clean', 'examine', 'texts_of']


def extension_of(path):
    return os.path.splitext(path)[1].lstrip('.').lower()


def look(path, password=None, report=lambda share: None):
    kind = extension_of(path)
    if kind not in CHECKED:
        raise CodedError('err_check_type', 'This kind of file cannot be checked')
    if os.path.getsize(path) > MAX_FILE:
        raise CodedError('err_check_too_large', 'The file is too large to check')
    if kind == 'pdf':
        from .pdf_look import look_pdf
        return look_pdf(path, password, Clock(), report)
    if kind in OFFICE:
        from .office_clean import look_office
        return *look_office(path), {}
    from .picture_clean import look_picture
    return look_picture(path)[0], [], {}


def examine(path, password=None, report=lambda share: None):
    from .about import numbers_in
    found, texts, details = look(path, password, report)
    kind = extension_of(path)
    return {
        'family': kind if kind == 'pdf' or kind in OFFICE else 'picture', 'kinds': found.listed(), 'warnings': found.warnings, 'unchecked': found.unchecked,
        'numbers': numbers_in(texts, kind == 'pdf'), 'size': os.path.getsize(path), 'has_text': any(text.strip() for text in texts), **details,
    }


def texts_of(path, password=None):
    return look(path, password)[1]


def clean(path, target, chosen, password=None, report=lambda share: None):
    kind = extension_of(path)
    if kind == 'pdf':
        from .pdf_clean import clean_pdf
        result = clean_pdf(path, target, chosen, password, Clock(), report)
    elif kind in OFFICE:
        from .office_clean import clean_office
        result = clean_office(path, target, chosen)
    else:
        from .picture_clean import clean_picture
        result = clean_picture(path, target, chosen)
    after = result.pop('after')
    quotes = [item['quote'] for name in result['left'] for item in after.kinds[name]['items'] if item['quote']]
    return {**result, 'example': quotes[0] if quotes else '', 'size': os.path.getsize(target)}
