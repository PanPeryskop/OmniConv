import re
from pathlib import Path

from .ocr import IMAGE_EXTENSIONS, OCRService

IMAGE_FORMATS = tuple(sorted(ext.lstrip('.') for ext in IMAGE_EXTENSIONS))
SUPPORTED_FORMATS = ('pdf', 'docx', 'txt') + IMAGE_FORMATS
OCR_KINDS = ('pdf', 'image')
SPARSE_PAGE_CHARS = 20
SCAN_COVER = 0.5


class AnkiError(Exception):
    def __init__(self, code, message='', **details):
        super().__init__(message or code)
        self.code = code
        self.details = details


def source_kind(filename):
    ext = Path(filename or '').suffix.lower().lstrip('.')
    if ext in IMAGE_FORMATS:
        return 'image'
    if ext in SUPPORTED_FORMATS:
        return ext
    raise AnkiError('err_anki_format', f'Unsupported format: {ext or filename}', name=filename or '', format=ext.upper() or '?')


def clean_text(text):
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '')
    text = re.sub(r'[ \t ]+\n', '\n', text)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def letters(text):
    return sum(char.isalnum() for char in text)


def as_segments(pages):
    return [{'page': page, 'text': text} for page, text in pages if letters(text)]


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


def read_pdf(path):
    import fitz
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The PDF could not be opened') from e
    with doc:
        if doc.needs_pass:
            raise AnkiError('err_pdf_password', 'PDF is password protected')
        pages, missing = [], []
        for page in doc:
            text = clean_text(page.get_text(flags=fitz.TEXTFLAGS_TEXT | fitz.TEXT_DEHYPHENATE))
            pages.append((page.number + 1, text))
            if page_needs_ocr(page, text):
                missing.append(page.number + 1)
        return as_segments(pages), missing, doc.page_count


def read_docx(path):
    from docx import Document
    from docx.table import Table
    try:
        blocks = []
        for block in Document(path).iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    cells = list(dict.fromkeys(cell.text.strip() for cell in row.cells))
                    blocks.append(' | '.join(cell for cell in cells if cell))
            else:
                blocks.append(block.text)
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The DOCX could not be opened') from e
    return as_segments([(None, clean_text('\n'.join(blocks)))]), [], None


def read_txt(path):
    data = Path(path).read_bytes()
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = data.decode('utf-16', 'replace')
    elif b'\x00' in data:
        raise AnkiError('err_anki_damaged', 'This is not a text file')
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('cp1250', 'replace')
    return as_segments([(None, clean_text(text))]), [], None


def read_image(path):
    from PIL import Image
    try:
        with Image.open(path) as image:
            image.verify()
    except Exception as e:
        raise AnkiError('err_anki_damaged', 'The image could not be opened') from e
    return [], [None], None


READERS = {'pdf': read_pdf, 'docx': read_docx, 'txt': read_txt, 'image': read_image}


def extract(path, kind):
    segments, missing, pages = READERS[kind](path)
    return {'kind': kind, 'segments': segments, 'missing': missing, 'pages': pages}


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
    return {**material, 'segments': segments, 'missing': []}


def ocr_service(progress):
    return OCRService(progress)


def status_of(material):
    if material['segments']:
        return 'partial' if material['missing'] else 'ready'
    return 'needs_ocr' if material['kind'] in OCR_KINDS else 'empty'


def describe(material):
    return {
        'kind': material['kind'],
        'pages': material['pages'],
        'chars': sum(len(segment['text']) for segment in material['segments']),
        'missing_pages': len(material['missing']),
        'status': status_of(material),
    }
