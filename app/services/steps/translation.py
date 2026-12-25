import os

from .. import office
from ..formats import TRANSLATABLE
from ..translation import files, review
from ..translation.engine import TARGETS, TONES
from ..translation.memory import glossaries
from ..translation.run import run
from .core import Step, choice, register, switch, text


def modern(item, context):
    if item.extension not in files.OLD:
        return item.path

    def convert(path):
        made = office.modern_copy(item.path, os.path.dirname(path), context.stopped)
        os.replace(made, path)
    return context.unit(['modern'], convert, file=f'source.{files.OLD[item.extension]}')


def translate(item, options, context):
    terms = glossaries.terms(options['glossary'], context.owner) if options['glossary'] else ()
    with context.part(0, 0.05):
        path = modern(item, context)
    options = {**options, 'title': item.stem}
    content = files.extract(path, options)
    extension = files.OLD.get(item.extension, item.extension)
    with context.part(0.05, 0.9):
        languages, style, groups = run(content.segments, options, context, context.owner if options['remember'] else None, terms, extension in files.SUBTITLES)
    unsure = 0
    for group in groups:
        unsure += bool(group.reasons)
        for segment in group.segments:
            segment.marked = bool(group.reasons)
    made = context.product(item, extension, 'translated')
    notes = files.apply(path, content.segments, made.path, options)
    for code, count in [*content.notes, *(notes or ())]:
        context.note(code, count)
    if options['form'] != 'same' and extension not in files.BILINGUAL:
        context.note('note_translate_form')
    if unsure:
        context.note('note_translate_check', unsure)
    review.keep(context, item, path, content.segments, groups, languages, style, options)
    return [made]


register(
    Step('translate', 'document', TRANSLATABLE, translate, 'Translates a whole document into another language and keeps its look, pictures, tables and links. Gives a file of the same type.', {
        'target': choice(*TARGETS, kind='language', default='en'), 'language': choice('auto', *TARGETS, kind='language'), 'form': choice('same', 'below', 'beside'),
        'tone': choice(*TONES), 'numbers': choice('target', 'source'), 'changes': choice('accept', 'reject'), 'comments': switch(True),
        'glossary': text(kind='glossary'), 'remember': switch(True),
    }, needs=lambda _options: ('translate',), gives=lambda extension, _options: files.OLD.get(extension, extension)),
)
