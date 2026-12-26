from pathlib import Path

from ...utils.exceptions import CodedError
from . import proof
from .core import Found
from .excel_file import clear_excel, look_excel
from .office_common import (
    clear_chart_books, clear_cropped, clear_details, clear_media, clear_paths, look_chart_books, look_cropped, look_details, look_media, look_paths,
)
from .office_file import OfficeFile
from .slides_file import clear_slides, look_slides
from .slides_file import slides as slides_of
from .word_file import clear_word, look_word

LOOK = {'docx': look_word, 'xlsx': look_excel, 'pptx': look_slides}
CLEAR = {'docx': clear_word, 'xlsx': clear_excel, 'pptx': clear_slides}
NOTHING = {'count': 0}


def kind_of(path):
    return Path(path).suffix.lower().lstrip('.')


def places(book, kind):
    if kind != 'pptx':
        return lambda _name: {}
    numbers = {}
    for number, _node, part in slides_of(book):
        numbers[part] = number
        for _key, _type, target, _outside, _rel in book.relations(part):
            if '/slidelayouts/' not in target.lower():
                numbers.setdefault(target, number)
    return lambda name: {'slide': numbers.get(name)}


def look_office(path):
    kind, found = kind_of(path), Found()
    with OfficeFile(path) as book:
        if book.signed():
            found.warn('warn_signed')
        place = places(book, kind)
        look_details(book, found)
        texts = LOOK[kind](book, found)
        look_paths(book, found)
        look_media(book, found, place)
        look_cropped(book, found, place)
        look_chart_books(book, found, place)
    return found, texts


def clean_office(path, target, chosen):
    kind = kind_of(path)
    before, _texts = look_office(path)
    chosen = {name: way for name, way in chosen.items() if name in before.kinds}
    with OfficeFile(path) as book:
        reached = book.reached()
        CLEAR[kind](book, chosen)
        clear_details(book, chosen)
        if 'embedded' in chosen:
            clear_chart_books(book)
        if 'cropped' in chosen:
            clear_cropped(book)
        if 'paths' in chosen:
            clear_paths(book)
        clear_media(book, chosen)
        book.save(target, reached)
    try:
        after, texts = look_office(target)
    except CodedError as error:
        raise CodedError('err_check_copy', 'The cleaned copy could not be read again') from error
    phrases = [phrase for name in chosen for phrase in before.phrases.get(name, ())]
    kept = {phrase for name, known in after.phrases.items() if name not in chosen for phrase in known}
    visible = proof.flat(' '.join(texts))
    still = proof.in_zip(target, phrases) if phrases else []
    return {
        'removed': {name: before.kinds[name]['count'] - after.kinds.get(name, NOTHING)['count'] for name in chosen},
        'left': {name: after.kinds[name]['count'] for name in chosen if name in after.kinds},
        'still': [phrase for phrase in still if phrase not in visible and not any(phrase in other for other in kept)],
        'visible': [phrase for phrase in phrases if phrase in visible], 'changed_pages': [], 'after': after,
    }
