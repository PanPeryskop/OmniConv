import base64
import html
import mimetypes
import posixpath
import re
import zipfile
from datetime import datetime, timedelta

from lxml import etree

from ...utils.xml_lock import one_at_a_time
from ..office_links import ADDRESS_RE, NETWORK_WORD, UnsafeDocument
from ..sheets.model import Book, Cell, Sheet, trimmed

XLINK = '{http://www.w3.org/1999/xlink}href'
TEXT, TABLE, OFFICE = (f'{{urn:oasis:names:tc:opendocument:xmlns:{name}:1.0}}' for name in ('text', 'table', 'office'))
LINKS = ('a',)
REMOVED = {'scripts', 'event-listeners', 'dde-source', 'dde-connection-decls', 'dde-links', 'cell-range-source', 'database-ranges', 'forms', 'applet', 'plugin', 'floating-frame', 'section-source', 'object-ole'}
SKIPPED = {'tracked-changes', 'annotation', 'annotation-end', 'sequence-decls', 'variable-decls', 'user-field-decls', 'forms', 'soft-page-break', 'desc', 'title', 'settings', 'date-time-decl', 'footer-decl', 'header-decl', 'handout-master'}
LOCKED = b'encryption-data'
MAX_IMAGE = 8 * 1024 * 1024
MAX_REPEAT, MAX_CELLS = 1000, 3_000_000
NEXT_LIST = re.compile(r'</ul>\s*<ul>')
CLOCK = re.compile(r'P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?')


def local(tag):
    return etree.QName(tag).localname if isinstance(tag, str) else ''


def tree(data):
    if b'<!ENTITY' in data or b'<!\0E\0N' in data:
        raise UnsafeDocument('The file defines its own entities')
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))


def check_lock(package):
    if 'META-INF/manifest.xml' in package.namelist() and LOCKED in package.read('META-INF/manifest.xml'):
        raise PermissionError('The file is password protected')


@one_at_a_time
def clean_open(source, target):
    try:
        with zipfile.ZipFile(source) as package, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as copy:
            check_lock(package)
            for item in package.infolist():
                name = item.filename.lower()
                if name.startswith(('basic/', 'scripts/', 'dialogs/')) or name.endswith('/'):
                    continue
                data = package.read(item)
                if name == 'mimetype':
                    copy.writestr(item.filename, data, zipfile.ZIP_STORED)
                elif name.endswith('.xml'):
                    copy.writestr(item.filename, quiet(data))
                else:
                    copy.writestr(item.filename, data)
    except etree.XMLSyntaxError as error:
        raise UnsafeDocument('The file has a damaged part') from error


def quiet(data):
    root = tree(data)
    for item in list(root.iter(etree.Element)):
        if local(item.tag) in REMOVED and item.getparent() is not None:
            above, before = item.getparent(), item.getprevious()
            if item.tail:
                if before is not None:
                    before.tail = (before.tail or '') + item.tail
                else:
                    above.text = (above.text or '') + item.tail
            above.remove(item)
            continue
        address = item.get(XLINK)
        if address and local(item.tag) not in LINKS and (ADDRESS_RE.match(address) or address.startswith(('/', '..'))):
            del item.attrib[XLINK]
        formula = item.get(f'{TABLE}formula')
        if formula and NETWORK_WORD.search(formula):
            del item.attrib[f'{TABLE}formula']
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8')


class OpenReader:
    def __init__(self, package):
        self.package = package
        self.content = tree(package.read('content.xml'))
        self.styles, self.bullets = {}, {}
        for name in ('styles.xml', 'content.xml'):
            if name in package.namelist():
                self.read_styles(self.content if name == 'content.xml' else tree(package.read(name)))

    def read_styles(self, root):
        for style in root.iterfind('.//{*}style'):
            marks = set(self.styles.get(self.attribute(style, 'parent-style-name'), ()))
            for found in style.iterfind('{*}text-properties'):
                values = {local(key): value for key, value in found.attrib.items()}
                marks |= {'strong'} if values.get('font-weight') in ('bold', '700', '800', '900') else set()
                marks |= {'em'} if values.get('font-style') in ('italic', 'oblique') else set()
                marks |= {'u'} if values.get('text-underline-style', 'none') != 'none' else set()
                position = values.get('text-position', '')
                marks |= {'sup'} if position.startswith('super') else {'sub'} if position.startswith('sub') else set()
            self.styles[self.attribute(style, 'name')] = tuple(sorted(marks))
        for style in root.iterfind('.//{*}list-style'):
            self.bullets[self.attribute(style, 'name')] = style.find('{*}list-level-style-number') is None

    @staticmethod
    def attribute(item, name, default=None):
        return next((value for key, value in item.attrib.items() if local(key) == name), default)

    def inline(self, item):
        parts = [html.escape(item.text or '', quote=False)]
        for child in item:
            parts.append(self.piece(child))
            parts.append(html.escape(child.tail or '', quote=False))
        return ''.join(parts)

    def piece(self, child):
        name = local(child.tag)
        if not name or name in SKIPPED:
            return ''
        if name == 's':
            return ' ' * min(200, int(self.attribute(child, 'c', '1')))
        if name in ('tab', 'line-break'):
            return ' ' if name == 'tab' else '<br>'
        if name == 'image':
            return self.picture(child)
        if name == 'frame':
            image = next((found for found in child if local(found.tag) == 'image'), None)
            return self.picture(image) if image is not None else ' '.join(self.inline(item) for item in child.iterfind('.//{*}p'))
        if name == 'note':
            body = child.find('{*}note-body')
            return f' ({" ".join(self.inline(item) for item in body)})' if body is not None else ''
        text = self.inline(child)
        if name == 'a' and re.match(r'(?:https?://|mailto:)', child.get(XLINK) or '', re.I):
            return f'<a href="{html.escape(child.get(XLINK))}">{text}</a>'
        return self.marked(text, self.styles.get(self.attribute(child, 'style-name'), ())) if name == 'span' else text

    @staticmethod
    def marked(text, marks):
        if not text.strip() or not marks or '<img' in text:
            return text
        lead, tail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        return lead + ''.join(f'<{mark}>' for mark in marks) + text.strip() + ''.join(f'</{mark}>' for mark in reversed(marks)) + tail

    def picture(self, image):
        name = posixpath.normpath(image.get(XLINK) or '')
        if name not in self.package.namelist() or self.package.getinfo(name).file_size > MAX_IMAGE:
            return ''
        kind = mimetypes.guess_type(name)[0] or 'image/png'
        return f'<img src="data:{kind};base64,{base64.b64encode(self.package.read(name)).decode()}" alt="">'

    def blocks(self, parent):
        return NEXT_LIST.sub('', '\n'.join(filter(None, (self.block(item) for item in parent))))

    def block(self, item):
        name = local(item.tag)
        if not name or name in SKIPPED:
            return ''
        if name == 'h':
            level = min(6, max(1, int(self.attribute(item, 'outline-level', '1'))))
            text = re.sub(r'</?strong>', '', self.inline(item)).strip()
            return f'<h{level}>{text}</h{level}>' if text else ''
        if name == 'p':
            text = self.marked(self.inline(item), self.styles.get(self.attribute(item, 'style-name'), ())).strip()
            return f'<p>{text}</p>' if text else ''
        if name == 'list':
            tag = 'ul' if self.bullets.get(self.attribute(item, 'style-name'), True) else 'ol'
            return f'<{tag}>' + ''.join(f'<li>{re.sub("^<p>(.*?)</p>", lambda found: found[1], self.blocks(line), flags=re.S)}</li>' for line in item if local(line.tag) in ('list-item', 'list-header')) + f'</{tag}>'
        if name == 'table':
            return self.table(item)
        if name == 'image':
            return f'<p>{self.picture(item)}</p>'
        if name == 'frame':
            kinds = [local(child.tag) for child in item]
            if 'table' in kinds:
                return self.table(item[kinds.index('table')])
            return self.blocks([item[kinds.index('image')]] if 'image' in kinds else item)
        if name == 'notes':
            return ''.join(f'<blockquote><p>{text}</p></blockquote>' for text in (self.inline(line).strip() for line in item.iterfind('.//{*}p')) if text)
        if name == 'page':
            return self.slide(item)
        return self.blocks(item)

    def slide(self, item):
        frames = list(item)
        heading = next((frame for frame in frames if self.attribute(frame, 'class') == 'title'), None)
        title = ' '.join(self.inline(line) for line in heading.iterfind('.//{*}p')) if heading is not None else ''
        rest = [frame for frame in frames if frame is not heading]
        return f'<h2>{title.strip() or html.escape(self.attribute(item, "name", ""))}</h2>\n{self.blocks(rest)}'

    def table(self, item):
        rows = []
        for row in item.iter(f'{TABLE}table-row'):
            if next(found for found in row.iterancestors() if local(found.tag) == 'table') is not item:
                continue
            cells = [
                f'<td{self.spans(cell)}>{self.blocks(cell).removeprefix("<p>").removesuffix("</p>") if len(cell) == 1 else self.blocks(cell)}</td>'
                for cell in row if local(cell.tag) == 'table-cell' for _ in range(min(100, int(self.attribute(cell, 'number-columns-repeated', '1'))))
            ]
            rows.append(f'<tr>{"".join(cells)}</tr>')
        return f'<table>{"".join(rows)}</table>'

    def spans(self, cell):
        return ''.join(f' {name}="{self.attribute(cell, key)}"' for name, key in (('colspan', 'number-columns-spanned'), ('rowspan', 'number-rows-spanned')) if (self.attribute(cell, key) or '1').isdigit() and self.attribute(cell, key, '1') != '1')

    def body(self):
        return self.blocks(self.content.find(f'{OFFICE}body'))


@one_at_a_time
def open_html(path):
    with zipfile.ZipFile(path) as package:
        check_lock(package)
        return OpenReader(package).body()


def cell_text(cell):
    return '\n'.join(''.join(paragraph.itertext()) for paragraph in cell.iterfind(f'{TEXT}p'))


def cell_of(cell):
    kind, value, text = cell.get(f'{OFFICE}value-type'), cell.get(f'{OFFICE}value'), cell_text(cell)
    if not kind:
        return Cell(text) if text else None
    if kind in ('float', 'percentage', 'currency') and value:
        number = float(value)
        return Cell(int(number) if number.is_integer() and abs(number) < 1e15 else number, '0.##%' if kind == 'percentage' else 'General', text=text or None if kind == 'float' else text or value)
    if kind == 'date' and cell.get(f'{OFFICE}date-value'):
        given = cell.get(f'{OFFICE}date-value')
        try:
            return Cell(datetime.fromisoformat(given), 'yyyy-mm-dd hh:mm' if 'T' in given else 'yyyy-mm-dd', text=text or given)
        except ValueError:
            return Cell(text or given)
    if kind == 'time':
        found = CLOCK.fullmatch(cell.get(f'{OFFICE}time-value') or '')
        if found:
            days, hours, minutes, seconds = (float(part or 0) for part in found.groups())
            return Cell(timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds), '[h]:mm:ss', text=text or None)
    if kind == 'boolean':
        return Cell(cell.get(f'{OFFICE}boolean-value') == 'true')
    return Cell(text) if text else None


def repeated(item, name):
    return max(1, int(item.get(f'{TABLE}{name}') or 1))


@one_at_a_time
def read_open_sheets(path):
    with zipfile.ZipFile(path) as package:
        check_lock(package)
        root = tree(package.read('content.xml'))
    hidden = {style.get(next(key for key in style.attrib if local(key) == 'name')) for style in root.iterfind('.//{*}automatic-styles/{*}style') for found in style.iterfind('{*}table-properties') if any(local(key) == 'display' and value == 'false' for key, value in found.attrib.items())}
    sheets, left_out, count, missing = [], 0, 0, 0
    for table in root.iterfind(f'{OFFICE}body/{OFFICE}spreadsheet/{TABLE}table'):
        if table.get(f'{TABLE}style-name') in hidden:
            left_out += 1
            continue
        rows, merged = [], []
        for row in table.iter(f'{TABLE}table-row'):
            cells = []
            for cell in row:
                if local(cell.tag) not in ('table-cell', 'covered-table-cell'):
                    continue
                value, times = cell_of(cell), repeated(cell, 'number-columns-repeated')
                missing += bool(cell.get(f'{TABLE}formula') and value is None)
                wide, tall = repeated(cell, 'number-columns-spanned'), repeated(cell, 'number-rows-spanned')
                if value is not None and (wide > 1 or tall > 1):
                    merged.append((len(rows), len(cells), len(rows) + min(tall, MAX_REPEAT) - 1, len(cells) + min(wide, MAX_REPEAT) - 1))
                cells += [value] * min(times, MAX_REPEAT if value is not None else 16384)
            filled = any(cell is not None for cell in cells)
            copies = repeated(row, 'number-rows-repeated')
            cells = trimmed([cells])[0] if filled else []
            rows += [cells] * min(copies, MAX_REPEAT if filled else 10000)
            count += len(cells) * copies
            if count > MAX_CELLS:
                raise UnsafeDocument('The table is too large')
        rows = trimmed(rows)
        merged = [(top, left, min(bottom, len(rows) - 1), right) for top, left, bottom, right in merged if top < len(rows)]
        sheets.append(Sheet(table.get(f'{TABLE}name') or 'Sheet', rows, merged=merged))
    book = Book(sheets)
    book.note('note_sheets_hidden', left_out)
    book.note('note_formulas_empty', missing)
    return book
