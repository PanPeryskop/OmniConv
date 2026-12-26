import os
import re
import time
from pathlib import Path

from ...utils.exceptions import CodedError
from ...utils.file_handler import get_file_extension
from ...utils.language import guess_language
from .. import handwriting, read_aloud, scan_photo, unbend
from ..formats import INPUTS, OUTPUTS, group_of, outputs_for, split_target
from ..repair import ARCHIVES, REPAIRABLE
from ..repair.limits import MAX_FILM_SECONDS, MAX_SECONDS
from ..sound_models import voice_models
from ..speech import SpeechError
from ..worker import WorkerFailed, WorkerStopped, run_worker
from .core import Item, Step, StepsStopped, choice, register, switch

WORKER = Path(__file__).parents[2] / 'workers' / 'sound.py'
REPAIR_WORKER = WORKER.with_name('repair.py')
IMAGES = tuple(INPUTS['image'])
MEDIA = tuple(INPUTS['audio'] + INPUTS['video'])
READABLE = ('pdf', 'docx', 'doc', 'pptx', 'ppt', 'epub', 'txt', 'md', 'markdown')
FORMATS = tuple(dict.fromkeys(name for group in ('pdf', 'word', 'slides', 'ebook', 'markdown', 'sheet', 'page', 'text', 'open', 'notebook', 'drawing', 'image', 'audio', 'video') for name in OUTPUTS[group] if not split_target(name)[0]))
CONVERTIBLE = tuple(dict.fromkeys(name for names in INPUTS.values() for name in names))
LEVELS = {'balanced': 0.5, 'strong': 0.25}


def finished(result):
    if not result:
        raise StepsStopped()
    return result


def convert(item, options, context):
    return [item] if item.extension == options['format'] else convert_with(item, options['format'], {}, context)


def convert_with(item, target, settings, context):
    from .. import AudioConverter, DocumentConverter, ImageConverter, VideoConverter
    if target not in outputs_for(item.name):
        raise CodedError('err_steps_format', 'This file cannot be changed into this format', name=item.name, format=target.upper())
    group = group_of(item.name)
    converter = {'audio': AudioConverter, 'video': VideoConverter, 'image': ImageConverter}.get(group, DocumentConverter)(lambda percent: context.report(percent / 100))
    context.hold(converter)
    made = context.product(item, 'zip' if target == 'images' else target)
    path = finished(converter.convert(item.path, made.path, target, {'language': context.language, **settings, 'title': item.stem}))
    context.notes += converter.notes
    return [Item(path, f'{made.stem}.{get_file_extension(path)}', item.base)]


def convert_fully(item, options, context):
    from ..ocr.run import recognize
    from ..speech_convert import SpeechConverter
    recognizer, target = split_target(options['format'])
    if not recognizer:
        return convert_with(item, target, options['settings'], context)
    if recognizer == 'ocr':
        return [recognize(item, target, options['settings'], context)]
    converter = context.hold(SpeechConverter(lambda percent: context.report(percent / 100)))
    made = context.product(item, target)
    finished(converter.convert(item.path, made.path, target, {**options['settings'], 'title': item.stem}))
    context.notes += converter.notes
    return [made]


def compress(item, options, context):
    megabytes = max(0.05, os.path.getsize(item.path) / 1024 / 1024 * LEVELS[options['level']])
    return compress_with(item, megabytes, {'mode': options['level']} if item.extension == 'pdf' else {'image_format': 'auto'}, context)


def compress_fully(item, options, context):
    return compress_with(item, float(options['settings'].get('megabytes') or 10), options['settings'], context)


def compress_with(item, megabytes, settings, context):
    from .. import AudioCompressor, ImageCompressor, PdfCompressor, VideoCompressor
    from ...routes.api_compress import get_output_ext
    group = group_of(item.name)
    kind = 'pdf' if group == 'pdf' else group
    compressor = {'video': VideoCompressor, 'audio': AudioCompressor, 'image': ImageCompressor, 'pdf': PdfCompressor}[kind](lambda percent: context.report(percent / 100))
    context.hold(compressor)
    made = context.product(item, get_output_ext(kind, f'.{item.extension}').lstrip('.'), 'smaller')
    path = finished(compressor.compress(item.path, made.path, megabytes, settings))
    extension = path.rsplit('.', 1)[-1]
    return [Item(path, f'{made.stem}.{extension}', item.base)]


def merge(items, options, context):
    from ..pdf_tools import PdfTools
    if len(items) < 2:
        return items
    if options['order'] == 'name':
        items = sorted(items, key=lambda item: [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', item.name.casefold())])
    tools = context.hold(PdfTools(lambda percent: context.report(percent / 100)))
    made = context.product(items[0], 'pdf', 'merged')
    return [Item(tools.run('merge', [item.path for item in items], os.path.splitext(made.path)[0], {'names': [item.name for item in items]}), made.name, items[0].base)]


def as_pdf(pictures, target):
    import pymupdf
    with pymupdf.open() as doc:
        for path in pictures:
            with pymupdf.open(path) as image:
                width, height = image[0].rect.width, image[0].rect.height
            upright = height >= width
            sheet = pymupdf.paper_rect('a4' if upright else 'a4-l')
            ratio = height / width
            if abs(ratio - sheet.height / sheet.width) > 0.06:
                sheet = pymupdf.Rect(0, 0, sheet.width, sheet.width * ratio)
            doc.new_page(width=sheet.width, height=sheet.height).insert_image(sheet, filename=path)
        doc.save(target, garbage=3, deflate=True)


def readable_pdf(source, target, context):
    from ..ocr import OCRService
    service = context.hold(OCRService(lambda percent: context.report(percent / 100)))
    finished(service.convert(source, target, 'pdf', {}))


def scan(items, options, context):
    from ..ocr import OCRService
    pictures, whole = [], 0
    unbender = unbend.PageUnbender(OCRService(), context.target('bent.png')) if options['unbend'] else None
    for number, item in enumerate(items):
        context.check()
        picture, found = scan_photo.scan(item.path, options['look'], unbender)
        path = context.target(f'page_{number}.{"png" if options["look"] == "bw" else "jpg"}')
        scan_photo.save(picture, path, options['look'])
        pictures.append(path)
        whole += not found
        context.report((0.5 if options['ocr'] else 0.95) * (number + 1) / len(items))
    context.note('note_scan_whole', whole)
    groups = [(items[0], pictures)] if options['join'] else [(item, [path]) for item, path in zip(items, pictures)]
    results = []
    for number, (item, group) in enumerate(groups):
        made = context.product(item, 'pdf', 'scan')
        if options['ocr']:
            draft = f'{made.path}.pdf'
            as_pdf(group, draft)
            with context.part(0.5 + 0.5 * number / len(groups), 0.5 / len(groups)):
                readable_pdf(draft, made.path, context)
            os.remove(draft)
        else:
            as_pdf(group, made.path)
        results.append(made)
    return results


def searchable(item, _options, context):
    made = context.product(item, 'pdf', '' if item.extension != 'pdf' else 'scan')
    readable_pdf(item.path, made.path, context)
    return [made]


def write_notes(items, options, context):
    pages = handwriting.read_pages(items, context)
    made = context.product(items[0], options['format'], 'handwriting')
    text = handwriting.write(pages, made.path, items[0].stem)
    context.note('note_handwriting_unsure', text.count(handwriting.UNSURE))
    return [made]


def read_material(item, context):
    from .. import anki_source, speech
    material = anki_source.open_source(item.path, anki_source.source_kind(item.name))[1]
    status = anki_source.status_of(material)
    if status == 'needs_speech':
        service = context.hold(speech.SpeechService(lambda **values: context.report(values.get('progress', 0) / 100)))
        try:
            return anki_source.apply_speech(material, service.transcribe(item.path))
        except speech.SpeechCancelled as error:
            raise StepsStopped() from error
    if status in ('needs_ocr', 'partial'):
        service = context.hold(anki_source.ocr_service(lambda percent: context.report(percent / 100)))
        return finished(anki_source.apply_ocr(material, item.path, service, {}))
    if status == 'empty':
        raise CodedError('err_anki_empty', 'The file has no text', name=item.name)
    return material


def listen(item, options, context):
    with context.part(0, 0.1):
        material = read_material(item, context)
    language = options['language']
    if language == 'auto':
        language = guess_language(' '.join(segment['text'] for segment in material['segments']), context.language)
    made = context.product(item, options['format'], 'listen')
    folder = Path(voice_models.file('voice.bin')).parent
    with context.part(0.1, 0.9):
        try:
            read_aloud.read_aloud(material, item.stem, made.path, options, context, WORKER, folder, language)
        except SpeechError as error:
            raise CodedError('err_listen_failed', str(error)) from error
    return [made]


def repair(item, _options, context):
    films = [other for other in context.company if other is not item and other.extension in MEDIA] if item.extension in MEDIA else []
    until = time.monotonic() + (MAX_FILM_SECONDS if item.extension in MEDIA else MAX_SECONDS)
    target = context.target(f'repaired.{item.extension}')
    task = {'source': os.path.abspath(item.path), 'target': os.path.abspath(target), 'extension': item.extension, 'title': item.base, 'samples': [os.path.abspath(other.path) for other in films]}
    try:
        result = run_worker(REPAIR_WORKER, task, lambda: context.stopped() or time.monotonic() > until, lambda event: context.report(event['share']) if event.get('event') == 'progress' else None)
    except WorkerStopped as error:
        context.check()
        raise CodedError('err_repair_slow', 'The repair took too long') from error
    except WorkerFailed as error:
        raise CodedError('err_repair_nothing', 'Nothing could be recovered') from error
    if 'code' in result:
        raise CodedError(result['code'], **result['details'])
    from ..repair.film import has_index
    if not result['changed'] and any(not has_index(other.path) for other in films):
        context.note('note_film_sample', file=item.name)
        return []
    for note in result['notes']:
        context.note(note['code'], note['count'], file=item.name, **{key: value for key, value in note.items() if key not in ('code', 'count')})
    made = context.product(item, result['extension'], 'repaired')
    os.replace(target, made.path)
    return [made]


def split_pile(items, _options, context):
    from ..pile.run import split_pile as split
    return split(items, context)


def same_or(extension):
    return lambda _given, _options: extension


def compressed_type(extension, _options):
    from ...routes.api_compress import get_output_ext
    kind = group_of(f'x.{extension}')
    return get_output_ext(kind, f'.{extension}').lstrip('.')


register(
    Step('scan', 'document', IMAGES, scan, 'Turns photos of paper pages into one clean PDF like from a scanner: finds the page, straightens it, removes shadows, makes the text searchable.', {'look': choice('color', 'gray', 'bw'), 'unbend': switch(False), 'ocr': switch(True), 'join': switch(True)}, together=True,
         needs=lambda options: ('unbend',) if options['unbend'] else (), gives=same_or('pdf')),
    Step('searchable', 'document', ('pdf', *IMAGES), searchable, 'Recognizes printed text (OCR) in a scan or image and gives a PDF whose text can be searched and copied.', gives=same_or('pdf')),
    Step('handwriting', 'document', ('pdf', *IMAGES), write_notes, 'Rewrites handwritten notes from photos or a scan as typed text with formulas.', {'format': choice('docx', 'md', 'pdf')}, together=True,
         needs=lambda _options: ('sight',), gives=lambda _extension, options: options['format']),
    Step('listen', 'document', READABLE, listen, 'Reads a document aloud and gives an audio file with chapters.', {
        'voice': choice('woman', 'man'), 'speed': choice('slow', 'normal', 'fast', default='normal'), 'language': choice('auto', *read_aloud.LANGUAGES, kind='language'),
        'format': choice('mp3', 'm4b'),
    }, needs=lambda _options: ('voice',), gives=lambda _extension, options: options['format']),
    Step('compress', 'file', tuple(INPUTS['pdf'] + INPUTS['image'] + INPUTS['video'] + INPUTS['audio']), compress, 'Makes a file smaller.', {'level': choice('balanced', 'strong')}, gives=compressed_type),
    Step('repair', 'file', REPAIRABLE, repair, 'Repairs a damaged file: saves as much as possible from a file, film or recording that does not open. The original stays unchanged.', gives=lambda extension, _options: 'zip' if extension in ARCHIVES else extension),
    Step('convert', 'file', CONVERTIBLE, convert, 'Changes the file format (Word is docx, Excel is xlsx).', {'format': choice(*FORMATS, kind='format', default='pdf')},
         gives=lambda extension, options: extension if extension == options['format'] else ('zip' if options['format'] == 'images' else options['format']) if options['format'] in outputs_for(f'x.{extension}') else None),
    Step('merge', 'file', ('pdf',), merge, 'Joins several PDF files into one, in the given order or by name.', {'order': choice('given', 'name')}, together=True, gives=same_or('pdf')),
    Step('convert_fully', 'file', CONVERTIBLE, convert_fully, '', {'format': {'type': 'choice', 'values': list(dict.fromkeys(name for names in OUTPUTS.values() for name in names)), 'default': 'pdf'}, 'settings': {'type': 'settings'}},
         gives=lambda _extension, options: 'zip' if options['format'] == 'images' else split_target(options['format'])[1], hidden=True),
    Step('compress_fully', 'file', CONVERTIBLE, compress_fully, '', {'settings': {'type': 'settings'}}, gives=compressed_type, hidden=True),
    Step('split_pile', 'document', ('pdf', *IMAGES), split_pile, together=True, gives=same_or('pdf'), hidden=True),
)
