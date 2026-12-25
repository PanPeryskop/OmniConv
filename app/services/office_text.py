import base64
import html
import mimetypes
import posixpath
import re
import zipfile
from urllib.parse import unquote

from ..utils.xml_lock import one_at_a_time
from .markdown_doc import as_png, image_data
from .office import OfficeError, check_size

IMAGE_PLACES = ['p', 'td', 'th', 'a', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']
DATA_IMAGE_RE = re.compile(r'<img\b[^>]*>', re.I)
DATA_SOURCE_RE = re.compile(r'(<img\b[^>]*?\bsrc=")data:image/([\w.+-]+);base64,[^"]*', re.I)
CODE_RE = re.compile(r'(<(?:pre|code)\b.*?</(?:pre|code)>)', re.S | re.I)
TAG_TEXT_RE = re.compile(r'&lt;(?=[a-zA-Z/!?])')
WEB_IMAGES = ('png', 'jpeg', 'jpg', 'gif', 'webp')
UNREADABLE = 'omniconv-unreadable'
CONTAINER = 'META-INF/container.xml'
LOCKS = ('META-INF/rights.xml', 'META-INF/license.lcpl', 'META-INF/sinf.xml')
MAX_IMAGE = 8 * 1024 * 1024
MAX_PAGE = 20 * 1024 * 1024
MAX_BOOK = 80 * 1024 * 1024


def damaged(error):
    return OfficeError(str(error) or 'The file could not be opened', code='err_office_damaged')


def docx_html(path):
    import mammoth
    with open(path, 'rb') as handle:
        try:
            return mammoth.convert_to_html(handle, external_file_access=False).value
        except Exception as error:
            raise damaged(error) from error


@one_at_a_time
def open_slides(path):
    from pptx import Presentation
    try:
        return Presentation(path)
    except Exception as error:
        raise damaged(error) from error


def placed(shapes):
    return sorted(shapes, key=lambda shape: ((shape.top or 0) // 200000, shape.left or 0))


def flat_shapes(shapes):
    for shape in placed(shapes):
        if getattr(shape, 'shapes', None) is not None:
            yield from flat_shapes(shape.shapes)
        else:
            yield shape


def table_rows(table):
    return [[' '.join(cell.text.split()) for cell in row.cells] for row in table.rows]


def chart_rows(chart):
    plot = chart.plots[0]
    names = [str(series.name or '') for series in plot.series]
    columns = [list(series.values) for series in plot.series]
    rows = [['', *names]]
    for index, category in enumerate(plot.categories):
        rows.append([str(category), *('' if index >= len(column) or column[index] is None else f'{column[index]:g}' for column in columns)])
    return rows


def picture_part(shape):
    try:
        picture = shape.image
        data = picture.blob
    except (AttributeError, KeyError, ValueError):
        return []
    if len(data) > MAX_IMAGE:
        return []
    return [('image', f'data:{picture.content_type};base64,{base64.b64encode(data).decode()}')]


def shape_parts(shape, pictures=False):
    if pictures and hasattr(shape, 'image'):
        return picture_part(shape)
    if getattr(shape, 'has_table', False) and shape.has_table:
        return [('table', table_rows(shape.table))]
    if getattr(shape, 'has_chart', False) and shape.has_chart:
        try:
            return [('table', chart_rows(shape.chart))]
        except Exception:
            return []
    if not shape.has_text_frame:
        return []
    return [('text', (paragraph.level, ''.join(run.text for run in paragraph.runs).replace('\x0b', ' ').strip())) for paragraph in shape.text_frame.paragraphs if paragraph.text.strip()]


@one_at_a_time
def read_slides(path, pictures=False):
    slides = []
    for number, slide in enumerate(open_slides(path).slides, 1):
        title = slide.shapes.title
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        body = [part for shape in flat_shapes(slide.shapes) if title is None or shape.shape_id != title.shape_id for part in shape_parts(shape, pictures)]
        slides.append({
            'number': number, 'title': ' '.join(title.text_frame.text.split()) if title is not None and title.has_text_frame else '',
            'body': body, 'notes': notes.text.strip() if notes else '', 'hidden': slide._element.get('show') == '0',
        })
    return slides


def slide_text(slide, notes=True):
    lines = [slide['title']]
    for kind, value in slide['body']:
        lines += [' | '.join(cell for cell in row if cell) for row in value] if kind == 'table' else [f'{"  " * value[0]}{value[1]}']
    if notes and slide['notes']:
        lines += ['', slide['notes']]
    return '\n'.join(line for line in lines if line is not None).strip()


def table_html(rows):
    body = ''.join('<tr>' + ''.join(f'<{"td" if index else "th"}>{html.escape(cell)}</{"td" if index else "th"}>' for cell in row) + '</tr>' for index, row in enumerate(rows))
    return f'<table>{body}</table>'


def list_html(items):
    result, depth = '', -1
    for level, text in items:
        level = min(level, depth + 1)
        if level > depth:
            result += '<ul>'
        else:
            result += '</li>' + '</ul></li>' * (depth - level)
        depth = level
        result += f'<li>{html.escape(text)}'
    return result + '</li></ul>' * (depth + 1)


@one_at_a_time
def slides_html(path):
    parts = []
    for slide in read_slides(path, pictures=True):
        parts.append(f'<h2>{html.escape(slide["title"] or str(slide["number"]))}</h2>')
        items = []
        for kind, value in [*slide['body'], ('end', None)]:
            if kind == 'text':
                items.append(value)
                continue
            if items:
                parts.append(list_html(items))
                items = []
            if kind == 'table':
                parts.append(table_html(value))
            elif kind == 'image':
                parts.append(f'<p><img src="{value}" alt=""></p>')
        if slide['notes']:
            parts.append(''.join(f'<blockquote><p>{html.escape(line)}</p></blockquote>' for line in slide['notes'].splitlines() if line.strip()))
    return '\n'.join(parts)


def open_book(path):
    try:
        book = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as error:
        raise damaged(error) from error
    if any(name in book.namelist() for name in LOCKS):
        book.close()
        raise OfficeError('The book is locked by its publisher', code='err_book_locked')
    try:
        check_size(book, MAX_PAGE, MAX_BOOK)
    except OfficeError:
        book.close()
        raise
    return book


def read_part(book, name):
    if book.getinfo(name).file_size > MAX_PAGE:
        raise OfficeError('The book has a page that is too large', code='err_document_too_large')
    return book.read(name)


@one_at_a_time
def book_parts(book):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    root = etree.fromstring(read_part(book, CONTAINER), parser)
    package = root.find('.//{*}rootfile').get('full-path')
    tree = etree.fromstring(read_part(book, package), parser)
    folder = posixpath.dirname(package)
    files = {item.get('id'): posixpath.normpath(posixpath.join(folder, unquote(item.get('href') or ''))) for item in tree.iterfind('.//{*}manifest/{*}item')}
    title = tree.find('.//{http://purl.org/dc/elements/1.1/}title')
    order = [files[ref.get('idref')] for ref in tree.iterfind('.//{*}spine/{*}itemref') if ref.get('idref') in files and ref.get('linear') != 'no']
    return (' '.join(title.text.split()) if title is not None and title.text else ''), order


def embedded_image(book, page, source):
    name = posixpath.normpath(posixpath.join(posixpath.dirname(page), unquote(source or '')))
    try:
        if book.getinfo(name).file_size > MAX_IMAGE:
            return None
        data = book.read(name)
    except KeyError:
        return None
    return f'data:{mimetypes.guess_type(name)[0] or "image/jpeg"};base64,{base64.b64encode(data).decode()}'


def book_html(path, images=True):
    import warnings

    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
    with warnings.catch_warnings(), open_book(path) as book:
        warnings.simplefilter('ignore', XMLParsedAsHTMLWarning)
        try:
            title, order = book_parts(book)
            parts = []
            for page in order:
                if page not in book.namelist():
                    continue
                soup = BeautifulSoup(read_part(book, page), 'lxml')
                for tag in soup(['script', 'style', 'svg', 'nav']):
                    tag.decompose()
                for image in soup('img'):
                    address = embedded_image(book, page, image.get('src')) if images else None
                    if address:
                        image.attrs = {'src': address, 'alt': image.get('alt', '')}
                    else:
                        image.decompose()
                body = soup.body or soup
                for tag in body.find_all(True):
                    if tag.name != 'img':
                        tag.attrs = {key: value for key, value in tag.attrs.items() if key in ('href', 'colspan', 'rowspan', 'start') and not str(value).lower().startswith('javascript')}
                parts.append(body.decode_contents().strip())
        except OfficeError:
            raise
        except Exception as error:
            raise damaged(error) from error
    return title, '\n'.join(part for part in parts if part)


def readable_images(body):
    skipped = 0

    def converted(match):
        nonlocal skipped
        if match[2].lower() in WEB_IMAGES:
            return match[0]
        try:
            return f'{match[1]}data:image/png;base64,{base64.b64encode(as_png(image_data(match[0][len(match[1]):]))).decode()}'
        except (OSError, ValueError, SyntaxError):
            skipped += 1
            return f'{match[1]}{UNREADABLE}'

    body = DATA_SOURCE_RE.sub(converted, body)
    return re.sub(rf'<img\b[^>]*{UNREADABLE}[^>]*>', '', body), skipped


def without_images(body):
    return DATA_IMAGE_RE.sub('', body)


def guarded(body):
    parts = CODE_RE.split(body)
    return ''.join(part if index % 2 else TAG_TEXT_RE.sub(r'\\&lt;', part) for index, part in enumerate(parts))


def as_markdown(body, images=False):
    from markdownify import markdownify
    text = markdownify(
        body if images else without_images(body), heading_style='ATX', bullets='-', table_infer_header=True, escape_misc=False,
        keep_inline_images_in=IMAGE_PLACES,
    )
    return re.sub(r'\n{3,}', '\n\n', text).strip() + '\n'
