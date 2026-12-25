from ..utils.file_handler import get_file_extension, get_file_type

OCR_TARGETS = ['ocr-txt', 'ocr-docx', 'ocr-xlsx', 'ocr-pdf', 'ocr-md', 'ocr-html']
SPEECH_TARGETS = ['speech-txt', 'speech-srt', 'speech-docx', 'speech-md', 'speech-vtt']
RECOGNIZERS = ('ocr', 'speech')

INPUTS = {
    'audio': ['mp3', 'wav', 'ogg', 'flac', 'm4a', 'aac', 'ac3', 'alac', 'dts', 'eac3', 'tta', 'wv', 'aiff', 'ape', 'wma', 'opus'],
    'video': ['mp4', 'avi', 'mkv', 'mov', 'wmv', 'flv', 'webm', '3gp', 'mpeg', 'mpg', 'm4v', 'ts', 'mts', 'vob'],
    'image': ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'tiff', 'tif', 'webp', 'ico', 'heic', 'heif'],
    'pdf': ['pdf'],
    'markdown': ['md', 'markdown'],
    'word': ['docx', 'doc'],
    'slides': ['pptx', 'ppt'],
    'ebook': ['epub'],
}

OUTPUTS = {
    'audio': ['mp3', 'wav', 'm4a', 'flac', 'ogg', 'aiff', *SPEECH_TARGETS],
    'video': ['mp4', 'mp3', 'gif', 'webm', 'mkv', 'mov', 'avi', 'wav', 'aac', 'ogg', *SPEECH_TARGETS],
    'image': ['jpg', 'png', 'webp', 'pdf', 'gif', 'bmp', 'tiff', 'ico', *OCR_TARGETS],
    'pdf': ['docx', 'txt', 'xlsx', 'images', 'md', 'html', 'epub', 'csv', 'cbz', *OCR_TARGETS],
    'markdown': ['pdf', 'docx', 'html', 'txt', 'epub'],
    'word': ['pdf', 'txt', 'md', 'html', 'epub'],
    'slides': ['pdf', 'txt', 'docx', 'md', 'html'],
    'ebook': ['pdf', 'txt', 'docx', 'md', 'html'],
}

POPULAR = {
    'audio': ['mp3', 'wav', 'm4a', 'speech-txt'],
    'video': ['mp4', 'mp3', 'gif', 'speech-srt', 'speech-txt'],
    'image': ['jpg', 'png', 'webp', 'pdf'],
    'pdf': ['docx', 'txt', 'xlsx', 'images'],
    'markdown': ['pdf', 'docx', 'html'],
    'word': ['pdf', 'txt', 'epub'],
    'slides': ['pdf', 'txt', 'docx'],
    'ebook': ['pdf', 'txt', 'docx'],
}

DOCUMENT_GROUPS = ('pdf', 'markdown', 'word', 'slides', 'ebook')
ALIASES = {'jpeg': 'jpg', 'tif': 'tiff', 'pdf_ocr': 'ocr-pdf', 'markdown': 'md', 'heif': 'heic', 'mpg': 'mpeg'}


def canonical(fmt):
    value = (fmt or '').lower()
    return ALIASES.get(value, value)


def split_target(fmt):
    kind, _, name = fmt.partition('-')
    return (kind, name) if name and kind in RECOGNIZERS else ('', fmt)


def group_of(filename):
    kind = get_file_type(filename)
    if kind == 'document':
        extension = get_file_extension(filename)
        return next(group for group in DOCUMENT_GROUPS if extension in INPUTS[group])
    return kind


def outputs_for(filename):
    return list(OUTPUTS.get(group_of(filename), []))


def default_output(filename):
    source = canonical(get_file_extension(filename))
    return next((fmt for fmt in outputs_for(filename) if fmt != source), None)


def describe_file(filename):
    group = group_of(filename)
    return {
        'group': group,
        'output_formats': outputs_for(filename),
        'popular_formats': list(POPULAR.get(group, [])),
        'default_format': default_output(filename),
    }


def open_targets(filename):
    from .anki_source import SUPPORTED_FORMATS
    extension = get_file_extension(filename)
    group = next((name for name, formats in INPUTS.items() if extension in formats), None)
    targets = {
        'pdf': extension == 'pdf',
        'convert': group is not None,
        'compress': group in ('video', 'audio', 'image', 'pdf'),
        'anki': extension in SUPPORTED_FORMATS,
        'chat': extension in SUPPORTED_FORMATS,
    }
    return [name for name, usable in targets.items() if usable]


def capabilities():
    return {
        group: {
            'input': sorted(INPUTS[group]),
            'output': list(OUTPUTS[group]),
            'popular': list(POPULAR[group]),
            'default': OUTPUTS[group][0],
        }
        for group in OUTPUTS
    }
