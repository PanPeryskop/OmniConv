import base64
import html
import io

from ...utils.exceptions import CodedError
from . import pieces

SIZES = (10, 9.5, 9, 8.5, 8, 7.5, 7, 6.5)
COMFORTABLE = 8
COLUMNS = 3
MARGIN = 26
GAP = 12
RESERVE = 0.95
LINE = 1.18
PREVIEW_DPI = 120
LABELS = {
    'en': {'formula': 'Formulas', 'definition': 'Definitions', 'number': 'Numbers', 'files': 'Files', 'page': 'p.'},
    'pl': {'formula': 'Wzory', 'definition': 'Definicje', 'number': 'Liczby', 'files': 'Pliki', 'page': 's.'},
    'de': {'formula': 'Formeln', 'definition': 'Definitionen', 'number': 'Zahlen', 'files': 'Dateien', 'page': 'S.'},
    'es': {'formula': 'Fórmulas', 'definition': 'Definiciones', 'number': 'Números', 'files': 'Archivos', 'page': 'pág.'},
}
CSS = (
    'body {{ font-family: sans-serif; font-size: {size}pt; line-height: {line}; }} p {{ margin: 0 0 {gap}pt 0; }} '
    'h2 {{ font-size: {title}pt; margin: {gap}pt 0 {gap}pt 0; color: #333; }} .place {{ color: #666; font-size: {small}pt; }} img {{ margin: 0; }}'
)


def ordered(items):
    return sorted(items, key=lambda item: (item['place']['file'], item['place']['unit'], item['id']))


def grouped(items):
    return [(kind, ordered(item for item in items if item['kind'] == kind)) for kind in ('formula', 'definition', 'number') if any(item['kind'] == kind for item in items)]


def files_of(items):
    return {name: number for number, name in enumerate(dict.fromkeys(item['place']['file'] for item in ordered(items)), 1)}


def clock(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    return f'{hours}:{rest // 60:02}:{rest % 60:02}' if hours else f'{rest // 60}:{rest % 60:02}'


def place_mark(place, files, labels):
    where = clock(place['time']) if place.get('time') is not None else f'{labels["page"]} {place["page"]}' if place.get('page') else ''
    return f'[{files[place["file"]]}{f", {where}" if where else ""}]'


def split_term(item):
    text = item.get('short') or item['text']
    term = item['term'] if text.startswith(item['term']) else ''
    return term, text[len(term):]


def item_html(item, files, labels, size):
    label = f'<b>{html.escape(item["label"], quote=False)}:</b> ' if item['label'] else ''
    if 'picture' in item:
        picture = item['picture']
        scale = min(size, column_width() / picture['width'])
        body = f'<img src="{item["id"]}.png" width="{picture["width"] * scale:.1f}" height="{picture["height"] * scale:.1f}">'
        return f'<p>{label}{body} <span class="place">{html.escape(place_mark(item["place"], files, labels))}</span></p>'
    if 'pieces' in item:
        body = pieces.as_html(item['pieces'])
    else:
        term, rest = split_term(item)
        body = f'{f"<b>{html.escape(term, quote=False)}</b>" if term else ""}{html.escape(rest, quote=False)}'
    return f'<p>{label}{body} <span class="place">{html.escape(place_mark(item["place"], files, labels))}</span></p>'


def column_width():
    import pymupdf
    return (pymupdf.paper_rect('a4').width - 2 * MARGIN - (COLUMNS - 1) * GAP) / COLUMNS


def columns():
    import pymupdf
    page, width = pymupdf.paper_rect('a4'), column_width()
    height = (page.height - 2 * MARGIN) * RESERVE
    return page, [pymupdf.Rect(MARGIN + number * (width + GAP), MARGIN, MARGIN + number * (width + GAP) + width, MARGIN + height) for number in range(COLUMNS)]


def picture_data(item):
    return base64.b64decode(item['picture']['data'].partition(',')[2])


def story_of(items, size, labels):
    import pymupdf
    files, archive = files_of(items), pymupdf.Archive()
    for item in items:
        if 'picture' in item:
            archive.add(picture_data(item), f'{item["id"]}.png')
    body = ''.join(f'<h2>{labels[kind]}</h2>{"".join(item_html(item, files, labels, size) for item in chosen)}' for kind, chosen in grouped(items))
    body += f'<p class="place"><b>{labels["files"]}:</b> {html.escape("; ".join(f"{number} {name}" for name, number in files.items()), quote=False)}</p>'
    css = CSS.format(size=size, line=LINE, gap=round(size * 0.22, 2), title=round(size * 1.15, 2), small=round(size * 0.82, 2))
    return pymupdf.Story(html=body, user_css=css, archive=archive)


def used_share(items, size, labels):
    story, (_page, boxes) = story_of(items, size, labels), columns()
    for number, box in enumerate(boxes):
        more, filled = story.place(box)
        story.draw(None)
        if not more:
            return (number + (filled[3] - box.y0) / box.height) / len(boxes)
    return None


def layout(items, labels, sizes=SIZES):
    if not items:
        return {'fits': True, 'size': sizes[0], 'fill': 0, 'remove': 0}
    low, high, best = 0, len(sizes) - 1, None
    while low <= high:
        middle = (low + high) // 2
        share = used_share(items, sizes[middle], labels)
        if share is None:
            low = middle + 1
        else:
            best, high = (sizes[middle], share), middle - 1
    if best:
        return {'fits': True, 'size': best[0], 'fill': round(best[1], 3), 'remove': 0}
    return {'fits': False, 'size': sizes[-1], 'fill': 1, 'remove': len(items) - most_fitting(items, sizes[-1], labels)}


def most_fitting(items, size, labels):
    ranked, low, high = sorted(items, key=lambda item: item['rank']), 0, len(items)
    while low < high:
        middle = (low + high + 1) // 2
        if used_share(ranked[:middle], size, labels) is None:
            high = middle - 1
        else:
            low = middle
    return low


def first_choice(items, labels, with_model):
    worth = [item for item in items if item.get('weight', 0) > 1] if with_model else items
    ranked = sorted(worth or items, key=lambda item: item['rank'])
    return [item['id'] for item in ranked[:most_fitting(ranked, COMFORTABLE, labels)]]


def pdf_bytes(items, size, labels):
    import pymupdf
    story, (page, boxes), target = story_of(items, size, labels), columns(), io.BytesIO()
    writer = pymupdf.DocumentWriter(target)
    device, more = writer.begin_page(page), 1
    for box in boxes:
        if more:
            more, _filled = story.place(box)
            story.draw(device)
    writer.end_page()
    writer.close()
    return target.getvalue()


def preview(items, size, labels):
    import pymupdf
    with pymupdf.open('pdf', pdf_bytes(items, size, labels)) as doc:
        return f'data:image/png;base64,{base64.b64encode(doc[0].get_pixmap(dpi=PREVIEW_DPI, alpha=False).tobytes("png")).decode()}'


def checked_layout(items, labels):
    found = layout(items, labels)
    if not items:
        raise CodedError('err_gather_empty', 'Choose at least one item')
    if not found['fits']:
        raise CodedError('err_gather_full', 'The items do not fit on one page', count=found['remove'])
    return found


def write_pdf(items, path, labels):
    found = checked_layout(items, labels)
    with open(path, 'wb') as handle:
        handle.write(pdf_bytes(items, found['size'], labels))


def word_text(paragraph, text, size, bold=False, level='', color=None):
    from docx.shared import Pt, RGBColor
    run = paragraph.add_run(''.join(char for char in text if char >= ' '))
    run.font.size, run.font.bold = Pt(size), bold
    if level:
        setattr(run.font, {'sup': 'superscript', 'sub': 'subscript'}[level], True)
    if color:
        run.font.color.rgb = RGBColor(*color)


def word_item(document, item, files, labels, size):
    from docx.shared import Pt
    paragraph = document.add_paragraph()
    if item['label']:
        word_text(paragraph, f'{item["label"]}: ', size, bold=True)
    if 'picture' in item:
        scale = min(size, column_width() / item['picture']['width'])
        paragraph.paragraph_format.line_spacing = 1.0
        paragraph.add_run().add_picture(io.BytesIO(picture_data(item)), width=Pt(item['picture']['width'] * scale))
    elif 'pieces' in item:
        for text, level in item['pieces']:
            word_text(paragraph, text, size, level=level)
    else:
        term, rest = split_term(item)
        word_text(paragraph, term, size, bold=True)
        word_text(paragraph, rest, size)
    word_text(paragraph, f' {place_mark(item["place"], files, labels)}', size * 0.82, color=(0x66, 0x66, 0x66))


def write_docx(items, path, labels):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    import pymupdf
    size, files, document = checked_layout(items, labels)['size'], files_of(items), Document()
    page, section, style = pymupdf.paper_rect('a4'), document.sections[0], document.styles['Normal']
    section.page_width, section.page_height = Pt(page.width), Pt(page.height)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Pt(MARGIN)
    section.header_distance = section.footer_distance = Pt(0)
    found = section._sectPr.find(qn('w:cols'))
    cols = found if found is not None else OxmlElement('w:cols')
    if found is None:
        section._sectPr.append(cols)
    cols.set(qn('w:num'), str(COLUMNS))
    cols.set(qn('w:space'), str(GAP * 20))
    style.font.name, style.font.size = 'Arial', Pt(size)
    style.paragraph_format.space_after, style.paragraph_format.space_before = Pt(size * 0.22), Pt(0)
    style.paragraph_format.line_spacing = Pt(round(size * LINE, 1))
    for kind, chosen in grouped(items):
        word_text(document.add_paragraph(), labels[kind], size * 1.15, bold=True)
        for item in chosen:
            word_item(document, item, files, labels, size)
    word_text(document.add_paragraph(), f'{labels["files"]}: {"; ".join(f"{number} {name}" for name, number in files.items())}', size * 0.82, color=(0x66, 0x66, 0x66))
    document.save(path)
