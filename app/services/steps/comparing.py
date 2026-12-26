from .. import pdf_compare
from ..comparing.files import COMPARABLE, prepare
from ..comparing.report import file_name, make
from ..reviews import register as register_review
from .core import Item, Step, register

KIND = 'compare'
READING = 0.85


def compare(items, _options, context):
    sides, names = [], ('left', 'right')
    for number, (item, name) in enumerate(zip(items, names, strict=True)):
        with context.part(number * READING / 2, READING / 2):
            sides.append(prepare(item, name, context))
        context.note('note_compare_settled', sides[-1].changes, file=item.name)
        context.note('note_compare_scan', len(sides[-1].read), file=item.name)
        context.note('note_compare_empty', sides[-1].empty, file=item.name)
    if any(side.read for side in sides):
        context.note('note_compare_pictures', 1)
    with context.part(READING, 0.1):
        result = pdf_compare.compare(sides[0].view, sides[1].view, context.report, context.check, [side.read for side in sides])
    files = {}
    for item, side, name in zip(items, sides, names, strict=True):
        result[name].update(name=item.name)
        files[name] = (side.view, f'{item.stem}.pdf')
    result['notes'] = [note for note in context.notes if note['count'] and note['code'].startswith('note_compare_')]
    context.review(KIND, f'{items[0].name} ↔ {items[1].name}', [], files, result, result['notes'])
    made = file_name(result, context.language, 'docx')
    path = make(result, {name: {'path': path} for name, (path, _name) in files.items()}, context.language, context.target(made))
    return [Item(path, made, items[1].base)]


def apply(review, folder):
    name = file_name(review.data, review.language, 'docx')
    return make(review.data, review.files, review.language, f'{folder}/{name}'), name


register_review(KIND, apply)
register(Step('compare_files', 'file', COMPARABLE, compare, '', together=True, hidden=True, gives=lambda _extension, _options: 'docx'))
