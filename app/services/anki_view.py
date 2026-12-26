import io

import pymupdf
from PIL import Image, ImageChops, ImageDraw

from ..utils.doc_cache import previews
from ..utils.exceptions import CodedError

CONTEXT_CHARS = 700
HIGHLIGHT = (255, 226, 92)
MIN_PIECE = 12
CROP_WIDTH = 1000


def open_document(path):
    try:
        return pymupdf.open(path)
    except Exception as e:
        raise CodedError('err_anki_damaged', 'The file could not be opened') from e


def quote_areas(page, quote):
    quote = ' '.join((quote or '').split())
    words = quote.split(' ')
    half = len(words) // 2
    for pieces in ([quote], [' '.join(words[:half]), ' '.join(words[half:])], [' '.join(words[i:i + 4]) for i in range(0, len(words), 4)]):
        areas = [area for piece in pieces if len(piece) >= MIN_PIECE for area in page.search_for(piece)]
        if areas:
            return areas
    return []


def page_number(kind, page):
    return page - 1 if kind == 'pdf' else 0


def render_page(path, index, width, quote='', crop=None):
    with previews.lock:
        document = previews.get(path, open_document)
        if not 0 <= index < document.page_count:
            raise CodedError('err_file_missing', 'Page not found')
        page = document[index]
        clip = crop_rect(page.rect, crop) if crop else page.rect
        zoom = max(0.05, min(6.0, width / max(1.0, clip.width)))
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
        areas = [area * page.rotation_matrix * pymupdf.Matrix(zoom, zoom) for area in quote_areas(page, quote)] if quote and not crop else []
    image = Image.frombytes('RGB', (pixmap.width, pixmap.height), pixmap.samples)
    if areas:
        layer = Image.new('RGB', image.size, 'white')
        draw = ImageDraw.Draw(layer)
        for area in areas:
            draw.rectangle([area.x0 - 2, area.y0 - 1, area.x1 + 2, area.y1 + 1], fill=HIGHLIGHT)
        image = ImageChops.multiply(image, layer)
    output = io.BytesIO()
    image.save(output, 'PNG' if crop else 'JPEG', **({} if crop else {'quality': 85}))
    return output.getvalue()


def crop_rect(rect, crop):
    x0, y0, x1, y1 = crop
    return pymupdf.Rect(rect.x0 + x0 * rect.width, rect.y0 + y0 * rect.height, rect.x0 + x1 * rect.width, rect.y0 + y1 * rect.height)


def checked_crop(value):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if any(isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 <= number <= 1 for number in value):
        return None
    x0, y0, x1, y1 = value
    return [x0, y0, x1, y1] if x1 - x0 >= 0.01 and y1 - y0 >= 0.01 else None


def excerpt(segments, unit, quote):
    text = next((segment['text'] for segment in segments if segment['unit'] == unit), None)
    if text is None:
        raise CodedError('err_file_missing', 'Page not found')
    at = text.find(quote) if quote else -1
    if at < 0:
        return {'before': text[:CONTEXT_CHARS * 2], 'quote': '', 'after': ''}
    end = at + len(quote)
    return {'before': text[max(0, at - CONTEXT_CHARS):at], 'quote': text[at:end], 'after': text[end:end + CONTEXT_CHARS]}
