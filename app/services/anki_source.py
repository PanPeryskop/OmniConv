import logging
import os
import re
import tempfile
from pathlib import Path

from ..utils.xml_lock import one_at_a_time
from . import anki_bold, markdown_doc, office, office_text, pdf_chapters
from .formats import INPUTS
from .ocr import IMAGE_EXTENSIONS, OCRService

IMAGE_FORMATS = tuple(sorted(ext.lstrip('.') for ext in IMAGE_EXTENSIONS))
SUPPORTED_FORMATS = ('pdf', 'docx', 'pptx', 'epub', 'txt', 'md', 'markdown', 'doc', 'ppt') + IMAGE_FORMATS
PAGED_KINDS = ('pdf', 'pptx')
KIND_OF = {'markdown': 'md', **office.MODERN}
MEDIA_FORMATS = tuple(INPUTS['audio'] + INPUTS['video'])
SUPPORTED_FORMATS += MEDIA_FORMATS
OCR_KINDS = ('pdf', 'image')
SPARSE_PAGE_CHARS = 20
SCAN_COVER = 0.5
GRAPHIC_COVER = 0.06
MIN_SHAPE = 4
MIN_SHAPES = 8
PART_CHARS = 1500
MAX_HEADING = 90
MIN_TOPIC_UNITS = 6
HEADING_RE = re.compile(
    r'^\s*(?:(?:rozdział|część|temat|lekcja|wykład|dział|chapter|part|section|unit|lesson|lecture|kapitel|teil|abschnitt)\b.{0,80}'
    r'|\d{1,2}(?:\.\d{1,2}){0,3}[.)]?\s+[^\W\d_].{2,80})$',
    re.I,
)

logger = logging.getLogger(__name__)


class AnkiError(Exception):
    def __init__(self, code, message='', **details):
        super().__init__(message or code)
        self.code = code
        self.details = details


def source_kind(filename):
    ext = Path(filename or '').suffix.lower().lstrip('.')
    if ext in IMAGE_FORMATS:
        return 'image'
    if ext in MEDIA_FORMATS:
        return 'speech'
    if ext in SUPPORTED_FORMATS:
        return KIND_OF.get(ext, ext)
    raise AnkiError('err_anki_format', f'Unsupported format: {ext or filename}', name=filename or '', format=ext.upper() or '?')


def clean_text(text):
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '')
    text = re.sub(r'[ \t ]+\n', '\n', text)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def letters(text):
    return sum(char.isalnum() for char in text)


def as_segments(pages):
    return [{'page': page, 'text': text} for page, text in pages if letters(text)]


def pdf_lines(page, flags):
    import fitz
    for block in page.get_text('dict', flags=flags & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', ()):
            yield [(span['text'], bool(span['flags'] & fitz.TEXT_FONT_BOLD)) for span in line['spans']]


def add_bold(material):
    bold = material.pop('bold', {})
    for segment in material['segments']:
        segment['bold'] = bold.get(segment['page'], [])
    return material


def is_heading(line, titles):
    line = line.strip()
    return bool(line) and len(line) <= MAX_HEADING and (line in titles or bool(HEADING_RE.match(line)))


def split_parts(text, titles):
    parts, current, size = [], [], 0
    for line in text.split('\n'):
        if current and (size >= PART_CHARS or (is_heading(line, titles) and letters(''.join(current)))):
            parts.append('\n'.join(current))
            current, size = [], 0
        while len(line) > PART_CHARS:
            cut = line.rfind(' ', PART_CHARS // 2, PART_CHARS)
            cut = cut if cut > 0 else PART_CHARS
            parts.append('\n'.join(current + [line[:cut]]))
            current, size, line = [], 0, line[cut:].lstrip()
        current.append(line)
        size += len(line) + 1
    parts.append('\n'.join(current))
    return [part.strip() for part in parts if letters(part)]


def add_units(material):
    titles = {heading['title'] for heading in material['headings']}
    segments = []
    for segment in material['segments']:
        if segment['page'] or 'time' in segment:
            segments.append({key: segment[key] for key in ('page', 'text', 'time') if key in segment})
        else:
            segments += [{'page': None, 'text': part} for part in split_parts(segment['text'], titles)]
    for number, segment in enumerate(segments, 1):
        segment['unit'] = segment['page'] or number
    return {**material, 'segments': segments, 'paged': material['kind'] in PAGED_KINDS}


def text_chapters(material):
    segments = material['segments']
    tops = {heading['title'] for heading in material['headings'] if heading['top']}
    starts = []
    for segment in segments:
        line = segment['text'].split('\n', 1)[0].strip()
        if line in tops or (not tops and is_heading(line, ()) and pdf_chapters.KEYWORD_RE.match(line)):
            starts.append((segment['unit'] - 1, line))
    return pdf_chapters.ranges(starts, material['pages'] or len(segments)) if starts else []


def detect_chapters(material, path):
    if material['kind'] == 'pdf':
        try:
            found = pdf_chapters.detect(path)
        except Exception:
            return []
        ranges = found['chapters'] if found['source'] != 'none' else []
    elif material['kind'] == 'pptx':
        return []
    else:
        ranges = text_chapters(material)
    return chapter_list(ranges)


def chapter_list(ranges):
    if len(ranges) < 2:
        return []
    return [{'title': item['title'], 'start': item['start'] + 1, 'end': item['end'] + 1} for item in ranges]


def unit_count(material):
    return material['pages'] or len(material['segments'])


def can_split(material):
    units, chapters = len(material['segments']), len(material['chapters'])
    return units >= MIN_TOPIC_UNITS and not material.get('topics') and (not chapters or chapters * 2 > units)


def set_chapters(material, starts):
    if not material['pages'] or not isinstance(starts, list):
        return material
    chapters = chapter_list(pdf_chapters.groups_from_starts(starts, material['pages']))
    return {**material, 'chapters': chapters} if chapters else material


def page_needs_ocr(page, text):
    count = letters(text)
    if count >= SPARSE_PAGE_CHARS:
        return False
    if not count:
        return bool(page.get_bboxlog())
    import fitz
    area = page.rect.get_area()
    cover = sum((fitz.Rect(info['bbox']) & page.rect).get_area() for info in page.get_image_info())
    return bool(area) and cover >= area * SCAN_COVER


def has_graphics(page):
    import fitz
    area = page.rect.get_area()
    if not area:
        return False
    kinds = {}
    for kind, box in page.get_bboxlog():
        kinds.setdefault('image' if 'image' in kind else 'path' if 'path' in kind else 'other', []).append(fitz.Rect(box) & page.rect)
    if sum(box.get_area() for box in kinds.get('image', [])) >= area * GRAPHIC_COVER:
        return True
    shapes = [box for box in kinds.get('path', []) if not box.is_empty and box.width > MIN_SHAPE and box.height > MIN_SHAPE and box.get_area() < area * SCAN_COVER]
    return len(shapes) >= MIN_SHAPES


def read_pdf(path):
    import fitz
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The PDF could not be opened') from e
    with doc:
        if doc.needs_pass:
            raise AnkiError('err_pdf_password', 'PDF is password protected')
        pages, missing, visual, bold = [], [], [], {}
        flags = (fitz.TEXTFLAGS_TEXT | fitz.TEXT_DEHYPHENATE) & ~fitz.TEXT_PRESERVE_LIGATURES
        headings = [{'page': page, 'title': clean_text(title), 'top': depth == 1} for depth, title, page in doc.get_toc(simple=True)]
        for page in doc:
            text = clean_text(page.get_text(flags=flags))
            pages.append((page.number + 1, text))
            bold[page.number + 1] = anki_bold.phrases(pdf_lines(page, flags))
            if page_needs_ocr(page, text):
                missing.append(page.number + 1)
            elif has_graphics(page):
                visual.append(page.number + 1)
        return {'segments': as_segments(pages), 'missing': missing, 'visual': visual, 'bold': bold, 'pages': doc.page_count, 'headings': headings}


@one_at_a_time
def read_docx(path):
    from docx import Document
    from docx.table import Table
    try:
        blocks, headings, bold = [], [], []
        for block in Document(path).iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    cells = list(dict.fromkeys(cell.text.strip() for cell in row.cells))
                    blocks.append(' | '.join(cell for cell in cells if cell))
            else:
                blocks.append(block.text)
                bold += anki_bold.phrases([[(run.text, bool(run.bold)) for run in block.runs]])
                style = getattr(block.style, 'name', None) or ''
                if block.text.strip() and style.startswith('Heading'):
                    headings.append({'page': None, 'title': block.text.strip(), 'top': style == 'Heading 1'})
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The DOCX could not be opened') from e
    return {'segments': as_segments([(None, clean_text('\n'.join(blocks)))]), 'headings': headings, 'bold': {None: bold}}


def read_text(path):
    data = Path(path).read_bytes()
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16', 'replace')
    if b'\x00' in data:
        raise AnkiError('err_anki_damaged', 'This is not a text file')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1250', 'replace')


def read_txt(path):
    return {'segments': as_segments([(None, clean_text(read_text(path)))])}


def read_slides(path):
    slides = office_text.read_slides(path)
    return {
        'segments': as_segments([(slide['number'], clean_text(office_text.slide_text(slide))) for slide in slides]), 'pages': len(slides),
        'headings': [{'page': slide['number'], 'title': slide['title'], 'top': True} for slide in slides if slide['title']],
    }


def read_book(path):
    return outline_material(office_text.as_markdown(office_text.book_html(path, images=False)[1]))


def read_markdown(path):
    return outline_material(read_text(path))


def outline_material(text):
    found = markdown_doc.outline(text)
    levels = [level for level, _ in found['headings']]
    top = next((level for level in sorted(set(levels)) if levels.count(level) > 1), 0)
    return {
        'segments': as_segments([(None, clean_text(found['text']))]),
        'headings': [{'page': None, 'title': title, 'top': level == top} for level, title in found['headings']],
        'bold': {None: anki_bold.phrases(found['lines'])},
    }


def read_image(path):
    from .image import open_picture
    try:
        with open_picture(path) as image:
            image.verify()
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The image could not be opened') from e
    return {'missing': [None]}


def read_media(path):
    from .ffmpeg import FFmpegError, probe
    try:
        info = probe(path)
    except FFmpegError as e:
        raise AnkiError('err_anki_damaged', 'The recording could not be opened') from e
    if not info['audio']:
        raise AnkiError('err_speech_no_audio', 'This file has no sound')
    return {'seconds': round(info['duration'])}


def apply_speech(material, found):
    from .speech import paragraphs
    segments = [{'page': None, 'text': clean_text(block['text']), 'time': round(block['start'])} for block in paragraphs(found['cues'])]
    spoken = add_bold(add_units({**material, 'segments': segments, 'bold': {}, 'language': found['language'], 'cues': found['cues']}))
    return {**spoken, 'chapters': []}


READERS = {
    'speech': read_media,
    'pdf': read_pdf, 'docx': read_docx, 'pptx': read_slides, 'epub': read_book, 'txt': read_txt, 'md': read_markdown, 'image': read_image,
}


def build_material(kind, found, path=None):
    material = add_bold(add_units({'kind': kind, 'segments': [], 'missing': [], 'visual': [], 'pages': None, 'headings': [], **found}))
    return {**material, 'chapters': detect_chapters(material, path)}


def extract(path, kind):
    return build_material(kind, READERS[kind](path), path)


def with_notes(material, slides):
    if len(slides) != material['pages']:
        return material
    notes = {slide['number']: clean_text(slide['notes']) for slide in slides if letters(slide['notes'])}
    texts = {segment['page']: segment for segment in material['segments']}
    segments = []
    for page in range(1, material['pages'] + 1):
        segment = texts.get(page) or {'page': page, 'text': '', 'unit': page, 'bold': []}
        text = '\n\n'.join(part for part in (segment['text'], notes.get(page)) if part)
        if text:
            segments.append({**segment, 'text': text})
    return {**material, 'segments': segments, 'missing': [page for page in material['missing'] if page not in notes]}


def slides_as_pages(path, pdf):
    slides = office_text.read_slides(path) if office.extension(path) == 'pptx' else []
    try:
        office.to_pdf(path, pdf)
        material = with_notes(extract(pdf, 'pdf'), slides)
    except Exception as error:
        logger.warning('Slides are read without pictures: %s', error)
        if os.path.exists(pdf):
            os.remove(pdf)
        return None
    if not slides or len(material['chapters']) * 2 > material['pages']:
        material = {**material, 'chapters': []}
    return material


def open_source(path, kind):
    try:
        if kind in ('pptx', 'docx'):
            office.check_package(path)
        if kind == 'pptx' and office.engine_for(office.extension(path)):
            pdf = f'{path}.pdf'
            material = slides_as_pages(path, pdf)
            if material:
                return pdf, material
        if office.extension(path) in office.MODERN:
            with tempfile.TemporaryDirectory(prefix='omniconv_office_') as folder:
                return path, extract(office.modern_copy(path, folder), kind)
        return path, extract(path, kind)
    except office.OfficeError as error:
        raise AnkiError(error.code, str(error)) from error


def from_text(text):
    return build_material('txt', {'segments': as_segments([(None, clean_text(text))])})


def apply_ocr(material, path, service, options):
    wanted = [page - 1 for page in material['missing'] if page] or None
    found = service.recognize_pages(path, options, wanted)
    if service.is_cancelled:
        return None
    numbered = material['kind'] == 'pdf'
    recognized = as_segments([(index + 1 if numbered else None, clean_text(text)) for index, text in found])
    done = {segment['page'] for segment in recognized}
    segments = [segment for segment in material['segments'] if segment['page'] not in done] + recognized
    if not segments:
        raise AnkiError('err_ocr_no_text', 'No text was recognized')
    segments.sort(key=lambda segment: segment['page'] or 0)
    updated = add_units({**material, 'segments': segments, 'missing': []})
    return {**updated, 'chapters': material['chapters'] or chapter_list(text_chapters(updated))}


def ocr_service(progress):
    return OCRService(progress)


def status_of(material):
    if material['segments']:
        return 'partial' if material['missing'] else 'ready'
    return {'speech': 'needs_speech'}.get(material['kind'], 'needs_ocr' if material['kind'] in OCR_KINDS else 'empty')


def describe_chapters(material):
    return [{
        **chapter, 'paged': material['paged'],
        'chars': sum(len(segment['text']) for segment in material['segments'] if chapter['start'] <= segment['unit'] <= chapter['end']),
    } for chapter in material['chapters']]


def describe(material):
    return {
        'chapters': describe_chapters(material),
        'topics': bool(material.get('topics')),
        'can_split': can_split(material),
        'kind': material['kind'],
        'pages': material['pages'],
        'chars': sum(len(segment['text']) for segment in material['segments']),
        'missing_pages': len(material['missing']),
        'visual_pages': material['visual'],
        'status': status_of(material),
        **({'seconds': material['seconds']} if material.get('seconds') else {}),
    }
