import json
import os
from functools import partial

from ...utils.exceptions import CodedError
from .. import anki_export, lecture_note, markdown_doc
from ..anki_cards import CardGenerator
from ..anki_source import SUPPORTED_FORMATS
from ..meeting_note import MeetingNote
from .core import Step, StepsStopped, choice, register
from .documents import read_material

LENGTHS = ('auto', '10', '20', '40', '80')


def with_model(work):
    try:
        return work()
    except CodedError as error:
        if error.code == 'err_cancelled':
            raise StepsStopped() from error
        raise


def sources_of(items, context, width):
    sources = []
    with context.part(0, width):
        for number, item in enumerate(items):
            with context.part(number / len(items), 1 / len(items)):
                sources.append({**read_material(item, context), 'name': item.name, 'path': item.path})
    return sources


def write_note(items, options, context):
    sources = sources_of(items, context, 0.3)
    maker = partial(MeetingNote, language=context.language) if options['about'] == 'meeting' else lecture_note.LectureNote
    writer = context.hold(maker(lambda **values: context.report(0.3 + 0.65 * values.get('progress', 0) / 100) if 'progress' in values else None))
    note = with_model(lambda: writer.write(sources))
    made = context.product(items[0], options['format'], 'note')
    body = lecture_note.as_markdown(note, context.language)
    if options['format'] == 'docx':
        markdown_doc.write_docx(body, made.path)
        return [made]
    draft = made.path if options['format'] == 'md' else f'{made.path}.md'
    with open(draft, 'w', encoding='utf-8') as handle:
        handle.write(body)
    if draft != made.path:
        from ..document import DocumentConverter
        DocumentConverter().convert(draft, made.path, 'pdf', {'title': note['title']})
        os.remove(draft)
    return [made]


def write_cards(items, options, context):
    sources = sources_of(items, context, 0.2)
    count = int(options['count']) if options['count'].isdigit() else None

    def report(**values):
        if values.get('cards_wanted'):
            context.report(0.2 + 0.75 * values['cards_ready'] / values['cards_wanted'])
        elif values.get('parts_total'):
            context.report(0.2 + 0.7 * values.get('parts_seen', 0) / values['parts_total'])

    generator = context.hold(CardGenerator(report))
    found = with_model(lambda: generator.generate(sources, options['type'], 'auto', count))
    made = context.product(items[0], 'apkg', 'cards')
    cards = anki_export.checked_cards(json.loads(json.dumps(found['cards'])))
    anki_export.write_apkg(made.path, anki_export.deck_title(items[0].base), cards, context.language)
    context.note('note_cards_made', len(cards))
    return [made]


register(
    Step('note', 'study', SUPPORTED_FORMATS, write_note, 'Writes a clear note from the material. "about" lecture: summary, sections, key terms; "about" meeting: decisions, tasks with people and time limits, open questions. Keeps the material for the next steps.', {'format': choice('docx', 'pdf', 'md'), 'about': choice('lecture', 'meeting')}, together=True, aside=True,
         needs=lambda _options: ('model',), gives=lambda _extension, options: options['format']),
    Step('cards', 'study', SUPPORTED_FORMATS, write_cards, 'Makes flashcards for Anki (apkg file) from the material. Keeps the material for the next steps.', {'count': choice(*LENGTHS), 'type': choice('basic', 'cloze')}, together=True, aside=True,
         needs=lambda _options: ('model',), gives=lambda _extension, _options: 'apkg'),
)
