import base64
import binascii
import html
import io
import re
import uuid
from html.parser import HTMLParser

from markdown_it import MarkdownIt

from ..utils.language import guess_language
from ..utils.xml_lock import one_at_a_time

FORMULA = re.compile(r'\\\(.+?\\\)|\\\[.+?\\\]|\$\$.+?\$\$|\$(?=[^\s$])[^$\n]*?[^\s$\\]\$(?!\d)|\$[^\s$]\$(?!\d)', re.S)
CSS = (
    'body { font-family: sans-serif; font-size: 11pt; line-height: 1.45; }'
    'h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }'
    'pre, code { font-family: monospace; font-size: 9.5pt; background-color: #f2f2f2; }'
    'table { border-collapse: collapse; } th, td { border: 1px solid #999; padding: 3px 6px; }'
    'blockquote { color: #555; margin-left: 12pt; }'
)
PAGE_CSS = CSS + 'body { max-width: 820px; margin: 40px auto; padding: 0 20px; } pre { padding: 12px; overflow-x: auto; } img { max-width: 100%; }'
IMAGE_WIDTH = 6 * 914400
CELL_IMAGE_WIDTH = 2 * 914400
BLOCKS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'pre', 'tr', 'blockquote', 'ul', 'ol', 'table', 'hr', 'div'}


IMAGE_SOURCE = re.compile(r'<img[^>]*? src="([^"]*)"')
EMBEDDED_IMAGE = re.compile(r'(data:image/(?:gif|png|jpeg|webp);base64,)([A-Za-z0-9+/=]{200,})', re.I)


def read_markdown(path: str) -> str:
    with open(path, 'rb') as handle:
        data = handle.read()
    for encoding in ('utf-8-sig', 'cp1250'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', 'replace')


def _formula(state, silent):
    found = FORMULA.match(state.src, state.pos, state.posMax) if state.src[state.pos] in '\\$' else None
    if not found:
        return False
    if not silent:
        state.pending += found[0]
    state.pos = found.end()
    return True


PARSER = MarkdownIt('commonmark').enable(['table', 'strikethrough'])
PARSER.inline.ruler.before('escape', 'formula', _formula)


def image_data(source: str) -> bytes:
    head, _, body = (source or '').partition(',')
    if not head.lower().startswith('data:image/') or not head.lower().endswith(';base64'):
        return b''
    try:
        return base64.b64decode(html.unescape(body), validate=False)
    except (binascii.Error, ValueError):
        return b''


def missing_images(body: str, online: bool = False) -> int:
    sources = [html.unescape(source) for source in IMAGE_SOURCE.findall(body)]
    return sum(not image_data(source) and not (online and source.startswith(('http://', 'https://'))) for source in sources)


def as_png(data: bytes) -> bytes:
    from .image import MAX_PIXELS, eight_bit, open_picture
    with open_picture(io.BytesIO(data)) as picture:
        if picture.width * picture.height > MAX_PIXELS:
            raise ValueError('The image is too large')
        target = io.BytesIO()
        eight_bit(picture).save(target, 'PNG')
        return target.getvalue()


def render(text: str) -> str:
    pictures, mark = [], f'picture{uuid.uuid4().hex}n'

    def shortened(match):
        pictures.append(match[2])
        return f'{match[1]}{mark}{len(pictures) - 1}e'

    body = PARSER.render(EMBEDDED_IMAGE.sub(shortened, text))
    return re.sub(rf'{mark}(\d+)e', lambda match: pictures[int(match[1])], body) if pictures else body


def html_page(text: str, title: str) -> str:
    return page_of(render(text), title)


def page_of(body: str, title: str) -> str:
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
        f'<style>{PAGE_CSS}</style></head><body>{body}</body></html>'
    )


class _TextWriter(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.preformatted = 0

    def _separate(self, text):
        if self.parts and not self.preformatted:
            self.parts[-1] = self.parts[-1].rstrip(' ')
        self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag == 'li':
            self._separate('\n- ')
        elif tag == 'p' and self.parts and self.parts[-1] == '\n- ':
            return
        elif tag == 'br':
            self._separate('\n')
        elif tag in ('td', 'th'):
            self._separate('\t')
        elif tag in BLOCKS:
            self._separate('\n')
        self.preformatted += tag == 'pre'

    def handle_endtag(self, tag):
        if tag in BLOCKS - {'li', 'tr'}:
            self._separate('\n')
        self.preformatted -= tag == 'pre'

    def handle_data(self, data):
        if not self.preformatted:
            data = re.sub(r'\s+', ' ', data)
            if not self.parts or self.parts[-1].endswith((' ', '\n', '\t')):
                data = data.lstrip(' ')
        if data:
            self.parts.append(data)


class _OutlineReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.headings = []
        self.lines = []
        self.bold = 0

    def handle_starttag(self, tag, attrs):
        if tag in BLOCKS:
            self.lines.append([])
        if re.fullmatch(r'h[1-6]', tag):
            self.headings.append([int(tag[1]), ''])
        self.bold += tag in ('strong', 'b')

    def handle_endtag(self, tag):
        if re.fullmatch(r'h[1-6]', tag) and self.headings:
            self.headings[-1].append('done')
        self.bold -= tag in ('strong', 'b')

    def handle_data(self, data):
        if self.headings and len(self.headings[-1]) == 2:
            self.headings[-1][1] += data
        if self.lines:
            self.lines[-1].append((data, self.bold > 0))


def outline(text: str) -> dict:
    body = render(text)
    reader = _OutlineReader()
    reader.feed(body)
    headings = [(level, ' '.join(title.split())) for level, title, *_ in reader.headings if title.strip()]
    return {'text': as_text(body), 'headings': headings, 'lines': [line for line in reader.lines if any(text.strip() for text, _ in line)]}


def write_epub(text: str, output_path: str, title: str) -> None:
    from ebooklib import epub
    parts = [part for part in re.split(r'(?=<h[12][ >])', render(text)) if part.strip()] or ['<p></p>']
    book = epub.EpubBook()
    book.set_identifier(f'omniconv-{uuid.uuid4()}')
    book.set_title(title)
    book.set_language(guess_language(plain_text(text)))
    chapters = []
    pictures = {}

    def stored(match):
        data = image_data(match[1])
        if not data:
            return match[0]
        if data not in pictures:
            kind = re.match(r'data:image/([\w+.-]+)', match[1])[1].lower()
            name = f"images/{len(pictures) + 1}.{ {'jpeg': 'jpg', 'svg+xml': 'svg'}.get(kind, kind)}"
            pictures[data] = name
            book.add_item(epub.EpubItem(uid=f'image_{len(pictures)}', file_name=name, media_type=f'image/{kind}', content=data))
        return f'src="{pictures[data]}"'

    parts = [re.sub(r'src="(data:image/[^"]+)"', stored, part) for part in parts]
    for number, part in enumerate(parts, 1):
        heading = re.match(r'<h[12][^>]*>(.*?)</h[12]>', part, re.S)
        name = html.unescape(re.sub(r'<[^>]+>', '', heading[1])).strip() if heading else ''
        chapter = epub.EpubHtml(title=name or title, file_name=f'part_{number}.xhtml')
        chapter.content = part
        book.add_item(chapter)
        chapters.append(chapter)
    book.toc = tuple(chapters)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = (['nav'] if len(chapters) > 1 else []) + chapters
    epub.write_epub(output_path, book, {})


def plain_text(text: str) -> str:
    return as_text(render(text))


def as_text(body: str) -> str:
    writer = _TextWriter()
    writer.feed(body)
    lines = [line.rstrip().removeprefix('\t') for line in ''.join(writer.parts).splitlines()]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip() + '\n'


class _DocxWriter(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.document = document
        self.paragraph = None
        self.lists = []
        self.styles = {'bold': 0, 'italic': 0, 'code': 0}
        self.preformatted = 0
        self.quoted = 0
        self.rows = None
        self.link = None
        self.item_started = False
        self.cell_images = {}
        self.skipped_images = 0

    def _start(self, style=None):
        self.paragraph = self.document.add_paragraph(style=style)

    def _start_list(self, tag, start):
        depth = min(3, len(self.lists) + 1)
        style = ('List Number' if tag == 'ol' else 'List Bullet') + (f' {depth}' if depth > 1 else '')
        self.lists.append((style, self._numbering(style, int(start) if str(start).isdigit() else 1) if tag == 'ol' else None))

    def _numbering(self, style, start):
        from docx.oxml.ns import qn
        numbering = self.document.part.numbering_part.element
        properties = self.document.styles[style].element.pPr
        base = numbering.num_having_numId(properties.numPr.numId.val).abstractNumId.val
        number = numbering.add_num(base)
        number.add_lvlOverride(ilvl=0).add_startOverride(start)
        return number.get(qn('w:numId'))

    def _start_item(self):
        style, number = self.lists[-1] if self.lists else ('List Bullet', None)
        self._start(style)
        self.item_started = True
        if number is not None:
            properties = self.paragraph._p.get_or_add_pPr().get_or_add_numPr()
            properties.get_or_add_ilvl().val = 0
            properties.get_or_add_numId().val = int(number)

    def _image(self, source):
        data = image_data(source)
        if not data:
            self.skipped_images += 1
        elif self.rows is not None:
            if self.rows and self.rows[-1]:
                self.cell_images.setdefault((id(self.rows[-1]), len(self.rows[-1]) - 1), []).append(data)
        else:
            if self.paragraph is None:
                self._start()
            self._place(self.paragraph, data, IMAGE_WIDTH)

    def _place(self, paragraph, data, width):
        from docx.image.exceptions import UnrecognizedImageError
        for content in (lambda: data, lambda: as_png(data)):
            try:
                picture = paragraph.add_run().add_picture(io.BytesIO(content()))
            except (UnrecognizedImageError, OSError, ValueError, ZeroDivisionError):
                continue
            if picture.width > width:
                picture.height, picture.width = round(picture.height * width / picture.width), width
            return
        self.skipped_images += 1

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r'h[1-6]', tag):
            self.paragraph = self.document.add_heading(level=int(tag[1]))
        elif tag in ('ul', 'ol'):
            self._start_list(tag, dict(attrs).get('start') or 1)
        elif tag == 'li':
            self._start_item()
        elif tag == 'p' and self.lists and self.rows is None:
            if self.item_started:
                self.item_started = False
            else:
                self._start('List Continue' + (f' {min(3, len(self.lists))}' if len(self.lists) > 1 else ''))
        elif tag == 'p' and not self.lists and self.rows is None:
            self._start('Quote' if self.quoted else None)
        elif tag == 'pre':
            self._start()
            self.preformatted += 1
        elif tag == 'blockquote':
            self.quoted += 1
        elif tag == 'table':
            self.rows = []
        elif tag == 'tr' and self.rows is not None:
            self.rows.append([])
        elif tag in ('td', 'th') and self.rows:
            self.rows[-1].append('')
        elif tag == 'br' and self.rows is not None:
            self.handle_data('\n')
        elif tag == 'br' and self.paragraph is not None:
            self.paragraph.add_run().add_break()
        elif tag == 'a':
            self.link = dict(attrs).get('href')
        elif tag == 'img':
            self._image(dict(attrs).get('src'))
        self._style(tag, 1)

    def _style(self, tag, change):
        key = {'strong': 'bold', 'b': 'bold', 'em': 'italic', 'i': 'italic', 'code': 'code'}.get(tag)
        if key:
            self.styles[key] += change

    def handle_endtag(self, tag):
        self._style(tag, -1)
        if tag in ('ul', 'ol') and self.lists:
            self.lists.pop()
        elif tag == 'pre':
            self.preformatted -= 1
        elif tag == 'blockquote':
            self.quoted -= 1
        elif tag == 'a':
            if self.link and self.link.startswith(('http://', 'https://')):
                if self.rows is not None:
                    self.handle_data(f' ({self.link})')
                elif self.paragraph is not None:
                    self._write(f' ({self.link})')
            self.link = None
        elif tag == 'table' and self.rows is not None:
            self._write_table()

    def _write_table(self):
        rows = [row for row in self.rows if row]
        self.rows = None
        self.paragraph = None
        if not rows:
            return
        table = self.document.add_table(rows=len(rows), cols=max(len(row) for row in rows), style='Table Grid')
        for cells, row in zip(table.rows, rows):
            for column, (cell, value) in enumerate(zip(cells.cells, row)):
                cell.text = value.strip()
                for data in self.cell_images.pop((id(row), column), []):
                    self._place(cell.paragraphs[0], data, CELL_IMAGE_WIDTH)

    def _write(self, text):
        run = self.paragraph.add_run(text)
        run.bold = self.styles['bold'] > 0 or None
        run.italic = self.styles['italic'] > 0 or None
        if self.styles['code'] or self.preformatted:
            run.font.name = 'Consolas'

    def handle_data(self, data):
        if self.rows is not None:
            if self.rows and self.rows[-1]:
                self.rows[-1][-1] += data
            return
        if not self.preformatted:
            if not data.strip() and '\n' in data:
                return
            data = re.sub(r'\s+', ' ', data)
        if self.paragraph is None:
            if not data.strip():
                return
            self._start()
        self._write(data.rstrip('\n') if self.preformatted else data)


@one_at_a_time
def write_docx(text: str, output_path: str) -> int:
    from docx import Document
    document = Document()
    writer = _DocxWriter(document)
    writer.feed(render(text))
    document.save(output_path)
    return writer.skipped_images
