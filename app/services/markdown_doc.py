import html
import re
from html.parser import HTMLParser

import markdown

EXTENSIONS = ['tables', 'fenced_code', 'sane_lists']
CSS = (
    'body { font-family: sans-serif; font-size: 11pt; line-height: 1.45; }'
    'h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }'
    'pre, code { font-family: monospace; font-size: 9.5pt; background-color: #f2f2f2; }'
    'table { border-collapse: collapse; } th, td { border: 1px solid #999; padding: 3px 6px; }'
    'blockquote { color: #555; margin-left: 12pt; }'
)
PAGE_CSS = CSS + 'body { max-width: 820px; margin: 40px auto; padding: 0 20px; } pre { padding: 12px; overflow-x: auto; } img { max-width: 100%; }'
BLOCKS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'pre', 'tr', 'blockquote', 'ul', 'ol', 'table', 'hr', 'div'}


def read_markdown(path: str) -> str:
    with open(path, 'rb') as handle:
        data = handle.read()
    for encoding in ('utf-8-sig', 'cp1250'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', 'replace')


def render(text: str) -> str:
    return markdown.markdown(text, extensions=EXTENSIONS)


def html_page(text: str, title: str) -> str:
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
        f'<style>{PAGE_CSS}</style></head><body>{render(text)}</body></html>'
    )


class _TextWriter(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.preformatted = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'li':
            self.parts.append('\n- ')
        elif tag == 'br':
            self.parts.append('\n')
        elif tag in ('td', 'th'):
            self.parts.append('\t')
        elif tag in BLOCKS:
            self.parts.append('\n')
        self.preformatted += tag == 'pre'

    def handle_endtag(self, tag):
        if tag in BLOCKS - {'li', 'tr'}:
            self.parts.append('\n')
        self.preformatted -= tag == 'pre'

    def handle_data(self, data):
        self.parts.append(data if self.preformatted else re.sub(r'\s+', ' ', data) if data.strip() else '')


def plain_text(text: str) -> str:
    writer = _TextWriter()
    writer.feed(render(text))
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

    def _start(self, style=None):
        self.paragraph = self.document.add_paragraph(style=style)

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r'h[1-6]', tag):
            self.paragraph = self.document.add_heading(level=int(tag[1]))
        elif tag in ('ul', 'ol'):
            self.lists.append('List Number' if tag == 'ol' else 'List Bullet')
        elif tag == 'li':
            depth = min(3, len(self.lists))
            self._start((self.lists[-1] if self.lists else 'List Bullet') + (f' {depth}' if depth > 1 else ''))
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
        elif tag == 'br' and self.paragraph is not None:
            self.paragraph.add_run().add_break()
        elif tag == 'a':
            self.link = dict(attrs).get('href')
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
            if self.link and self.link.startswith(('http://', 'https://')) and self.paragraph is not None:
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
            for cell, value in zip(cells.cells, row):
                cell.text = value.strip()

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


def write_docx(text: str, output_path: str) -> None:
    from docx import Document
    document = Document()
    _DocxWriter(document).feed(render(text))
    document.save(output_path)
