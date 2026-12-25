import os
import tempfile
from dataclasses import dataclass, field

from .. import office
from ..formats import INPUTS, TRANSLATABLE
from ..ocr.models import page_models
from ..pages.scans import gather
from ..translation import files, pdf_file, reading, review, word_source
from ..translation.engine import TARGETS, TONES
from ..translation.memory import glossaries
from ..translation.run import run, shorten
from .core import Step, choice, register, switch, text

PICTURES = tuple(name for name in INPUTS['image'] if name in TRANSLATABLE)
SEEN = (*PICTURES, 'pdf')
READING = 0.4
SAVED = ('jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp')


@dataclass
class Source:
    path: str
    extension: str
    places: dict = field(default_factory=dict)
    view: str = None
    notes: list = field(default_factory=list)


def modern(item, context):
    if item.extension not in files.OLD:
        return item.path

    def convert(path):
        made = office.modern_copy(item.path, os.path.dirname(path), context.stopped)
        os.replace(made, path)
    return context.unit(['modern'], convert, file=f'source.{files.OLD[item.extension]}')


def result_of(extension, options):
    if extension in SEEN:
        chosen = (options or {}).get('output', 'auto')
        if chosen == 'picture' and extension != 'pdf':
            return extension if extension in SAVED else 'png'
        return chosen if chosen in ('docx', 'pdf') else 'pdf' if extension == 'pdf' else 'docx'
    return files.OLD.get(extension, extension)


def read_document(item, options, context, only_scans):
    with reading.readable(item.path) as path:
        scanned = reading.without_text(path)
        numbers = [(index, index in scanned) for index in range(reading.page_count(path)) if index in scanned or not only_scans]
        if not numbers:
            return None
        made = reading.read_pages(path, numbers, context, language=options['language'])
        return gather(path, made, tempfile.mkdtemp(dir=context.folder))


def as_word(item, options, context):
    document, store, view, turned = read_document(item, options, context, False)
    unread = word_source.unread(document)
    target = context.target('source.docx')
    places = word_source.write(document, store, target)
    notes = [('note_translate_unread', unread), ('note_translate_turned', turned), ('note_translate_plain_layout', int(not page_models.ready()))]
    return Source(target, 'docx', places, view, [note for note in notes if note[1]])


def as_pdf(item, options, context):
    found = read_document(item, options, context, True)
    if not found:
        return Source(item.path, 'pdf', view=item.path)
    document, _store, view, _turned = found
    target, unread = context.target('source.pdf'), word_source.unread(document)
    places = word_source.noted(document)
    reading.searchable(document, view, target)
    return Source(target, 'pdf', places, view, [('note_translate_unread_kept', unread)] if unread else [])


def prepared(item, options, context):
    if item.extension in SEEN:
        with context.part(0, READING):
            return (as_word if result_of(item.extension, options) == 'docx' else as_pdf)(item, options, context)
    with context.part(0, 0.05):
        return Source(modern(item, context), files.OLD.get(item.extension, item.extension))


def translate(item, options, context):
    terms = glossaries.terms(options['glossary'], context.owner) if options['glossary'] else ()
    source = prepared(item, options, context)
    begin = READING if source.places else 0.05
    result = result_of(item.extension, options)
    options = {**options, 'title': item.stem, **({'picture': f'.{result}'} if item.extension in PICTURES and result not in ('docx', 'pdf') else {})}
    if options['form'] == 'pages' and source.extension == 'docx':
        options['form'] = 'beside'
    content = files.extract(source.path, options)
    word_source.attach(content.segments, source.places)
    with context.part(begin, 0.95 - begin):
        languages, style, groups = run(content.segments, options, context, context.owner if options['remember'] else None, terms, source.extension in files.SUBTITLES)
        if source.extension == 'pdf':
            shorten(groups, pdf_file.tight(source.path, content.segments, options), languages, options, context, terms)
    unsure = 0
    for group in groups:
        group.reasons += [name for segment in group.segments for name in segment.reasons if name not in group.reasons]
        unsure += bool(group.reasons)
        for segment in group.segments:
            segment.marked = bool(group.reasons)
    made = context.product(item, result, 'translated')
    notes = files.apply(source.path, content.segments, made.path, options)
    for code, count in [*source.notes, *content.notes, *(notes or ())]:
        context.note(code, count)
    if options['form'] != 'same' and (source.extension not in files.BILINGUAL or 'picture' in options):
        context.note('note_translate_form')
    if unsure:
        context.note('note_translate_check_list' if 'picture' in options else 'note_translate_check', unsure)
    review.keep(context, item, source.path, content.segments, groups, languages, style, options, source.view)
    return [made]


register(
    Step('translate', 'document', TRANSLATABLE, translate, 'Translates a whole document into another language and keeps its look, pictures, tables and links. Gives a file of the same type. A photo becomes an editable Word file. A PDF or a photo can become Word or PDF.', {
        'target': choice(*TARGETS, kind='language', default='en'), 'language': choice('auto', *TARGETS, kind='language'), 'output': choice('auto', 'docx', 'pdf', 'picture'), 'form': choice('same', 'below', 'beside', 'pages'),
        'tone': choice(*TONES), 'numbers': choice('target', 'source'), 'changes': choice('accept', 'reject'), 'comments': switch(True),
        'glossary': text(kind='glossary'), 'remember': switch(True),
    }, needs=lambda _options: ('translate',), gives=result_of),
)
