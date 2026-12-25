from ..utils.file_handler import get_file_extension, get_file_type

OCR_TARGETS = ['ocr-txt', 'ocr-docx', 'ocr-xlsx', 'ocr-pdf', 'ocr-md', 'ocr-html']
SPEECH_TARGETS = ['speech-txt', 'speech-srt', 'speech-docx', 'speech-md', 'speech-vtt']
RECOGNIZERS = ('ocr', 'speech')
TRANSLATE = 'translate'

INPUTS = {
    'audio': ['mp3', 'wav', 'ogg', 'flac', 'm4a', 'aac', 'ac3', 'alac', 'dts', 'eac3', 'tta', 'wv', 'aiff', 'ape', 'wma', 'opus'],
    'video': ['mp4', 'avi', 'mkv', 'mov', 'wmv', 'flv', 'webm', '3gp', 'mpeg', 'mpg', 'm4v', 'ts', 'mts', 'vob'],
    'image': ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'tiff', 'tif', 'webp', 'ico', 'heic', 'heif', 'avif', 'psd'],
    'drawing': ['svg'],
    'pdf': ['pdf'],
    'markdown': ['md', 'markdown'],
    'word': ['docx', 'doc'],
    'slides': ['pptx', 'ppt'],
    'ebook': ['epub'],
    'sheet': ['xlsx', 'xls', 'csv', 'tsv', 'ods'],
    'page': ['html', 'htm'],
    'text': ['txt'],
    'open': ['odt', 'rtf', 'odp'],
    'notebook': ['ipynb'],
}

OUTPUTS = {
    'audio': ['mp3', 'wav', 'm4a', 'flac', 'ogg', 'opus', 'aiff', *SPEECH_TARGETS],
    'video': ['mp4', 'mp3', 'gif', 'webm', 'mkv', 'mov', 'avi', 'wav', 'aac', 'ogg', *SPEECH_TARGETS],
    'image': ['jpg', 'png', 'webp', 'pdf', 'gif', 'bmp', 'tiff', 'ico', *OCR_TARGETS],
    'drawing': ['png', 'jpg', 'pdf', 'webp'],
    'pdf': ['docx', 'txt', 'xlsx', 'images', 'md', 'html', 'epub', 'csv', 'cbz', *OCR_TARGETS],
    'markdown': ['pdf', 'docx', 'html', 'txt', 'epub'],
    'word': ['pdf', 'txt', 'md', 'html', 'epub'],
    'slides': ['pdf', 'txt', 'docx', 'md', 'html'],
    'ebook': ['pdf', 'txt', 'docx', 'md', 'html'],
    'sheet': ['pdf', 'xlsx', 'csv', 'md', 'html'],
    'page': ['pdf', 'docx', 'md', 'txt', 'epub'],
    'text': ['pdf', 'docx', 'md', 'html', 'txt', 'epub'],
    'open': ['pdf', 'docx', 'txt', 'md', 'html', 'epub'],
    'notebook': ['pdf', 'html', 'docx', 'md', 'py'],
}

POPULAR = {
    'audio': ['mp3', 'wav', 'm4a', 'speech-txt'],
    'video': ['mp4', 'mp3', 'gif', 'speech-srt', 'speech-txt'],
    'image': ['jpg', 'png', 'webp', 'pdf'],
    'drawing': ['png', 'pdf', 'jpg', 'webp'],
    'pdf': ['docx', 'txt', 'xlsx', 'images'],
    'markdown': ['pdf', 'docx', 'html'],
    'word': ['pdf', 'txt', 'epub'],
    'slides': ['pdf', 'txt', 'docx'],
    'ebook': ['pdf', 'txt', 'docx'],
    'sheet': ['pdf', 'xlsx', 'csv', 'html'],
    'page': ['pdf', 'docx', 'txt', 'epub'],
    'text': ['pdf', 'docx', 'html', 'md'],
    'open': ['pdf', 'docx', 'txt', 'html'],
    'notebook': ['pdf', 'html', 'docx', 'py'],
}

TRANSLATABLE = ('docx', 'doc', 'md', 'markdown', 'html', 'htm', 'epub', 'srt', 'pptx', 'ppt', 'xlsx', 'pdf', 'jpg', 'jpeg', 'png', 'webp', 'tiff', 'tif', 'bmp', 'heic', 'heif')
TRANSLATE_ONLY = {'captions': ['srt']}
DOCUMENT_GROUPS = ('pdf', 'markdown', 'word', 'slides', 'ebook', 'sheet', 'page', 'text', 'open', 'notebook', 'drawing')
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
        return next(group for group, names in {**{name: INPUTS[name] for name in DOCUMENT_GROUPS}, **TRANSLATE_ONLY}.items() if extension in names)
    return kind


def outputs_for(filename):
    return list(OUTPUTS.get(group_of(filename), []))


def with_translation(extensions, formats):
    return [*formats, TRANSLATE] if any(extension in TRANSLATABLE for extension in extensions) else list(formats)


def default_output(filename):
    source = canonical(get_file_extension(filename))
    return next((fmt for fmt in outputs_for(filename) if fmt != source), None)


def describe_file(filename):
    group, own = group_of(filename), [get_file_extension(filename)]
    outputs = with_translation(own, outputs_for(filename))
    return {
        'group': group,
        'output_formats': outputs,
        'popular_formats': with_translation(own, POPULAR.get(group, [])),
        'default_format': default_output(filename) or next(iter(outputs), None),
    }


def open_targets(filename):
    from .anki_source import SUPPORTED_FORMATS
    extension = get_file_extension(filename)
    group = next((name for name, formats in {**INPUTS, **TRANSLATE_ONLY}.items() if extension in formats), None)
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
            'output': with_translation(INPUTS[group], OUTPUTS[group]),
            'popular': with_translation(INPUTS[group], POPULAR[group]),
            'default': OUTPUTS[group][0],
        }
        for group in OUTPUTS
    } | {group: {'input': sorted(names), 'output': [TRANSLATE], 'popular': [TRANSLATE], 'default': TRANSLATE} for group, names in TRANSLATE_ONLY.items()}
