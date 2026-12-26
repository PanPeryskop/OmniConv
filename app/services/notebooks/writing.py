import ast
import functools
import html
import re

from .. import markdown_doc, office_text
from ..web import page_copy
from ...utils.exceptions import CodedError
from .reader import picture_address

CSS = (
    'body { font-family: "Segoe UI", system-ui, sans-serif; font-size: 14px; line-height: 1.5; max-width: 900px; margin: 24px auto; padding: 0 16px; color: #1b1b1f; }'
    'h1 { font-size: 26px; } h2 { font-size: 21px; } h3 { font-size: 17px; } h1, h2, h3 { break-after: avoid; }'
    'pre { font-family: Consolas, "Cascadia Mono", Menlo, monospace; font-size: 12.5px; line-height: 1.45; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }'
    '.code { background: #f6f7f9; border: 1px solid #dfe2e8; border-radius: 6px; padding: 10px 12px; margin: 14px 0 6px; }'
    '.number { color: #6b7280; font: 11px Consolas, monospace; margin-bottom: 4px; } .output { margin: 6px 0 14px 12px; } .error { background: #fdf0f0; padding: 8px 10px; border-radius: 6px; }'
    'table { border-collapse: collapse; font-size: 12.5px; } th, td { border: 1px solid #d9dce3; padding: 3px 8px; text-align: right; } .text th, .text td { text-align: left; } th { background: #f1f3f7; }'
    '.output { overflow-x: auto; } img { max-width: 100%; } .raw { color: #555; }'
    '@media print { body { margin: 0; padding: 0; max-width: none; } .output { overflow: visible; margin-left: 0; } .output table { zoom: var(--fit, 1); } }'
)
ENVIRONMENT = re.compile(r'^(\\begin\{([a-zA-Z]+\*?)\}.*?\\end\{\2\})', re.M | re.S)
FENCED = re.compile(r'(^(?:```|~~~).*?^(?:```|~~~)[ \t]*$|\$\$.*?\$\$|`[^`\n]+`)', re.M | re.S)
ATTACHMENT = re.compile(r'attachment:([^)\s"\'>]+)')
MAGIC = re.compile(r'^(\s*)([%!?].*|.*\?{1,2}\s*)$')
IGNORED = 'formulas-off'
WRITTEN = re.compile(r'(<section class="text">.*?</section>|<div class="(?:formula|text)">.*?</div>)', re.S)
CODE = re.compile(r'(<(?:pre|code)\b.*?</(?:pre|code)>)', re.S)
WIDE = 9
PYTHON = ('python', 'ipython', 'python3', 'python2')


def has_formulas(notebook):
    texts = [FENCED.sub(lambda found: found[0] if found[0].startswith('$$') else '', cell.source) for cell in notebook.cells if cell.kind == 'markdown']
    texts += [output.data['text/latex'] for cell in notebook.cells for output in cell.outputs if output.data.get('text/latex') and not shown_better(output.data)]
    return any(markdown_doc.FORMULA.search(text) or ENVIRONMENT.search(text) for text in texts)


def has_wide_table(notebook):
    return any(row.count('<th') + row.count('<td') > WIDE for cell in notebook.cells for output in cell.outputs for row in str(output.data.get('text/html') or '').split('</tr>'))


def with_marks(whole):
    def marked(found):
        text = found[0]
        return f'\\({text[1:-1]}\\)' if text.startswith('$') and not text.startswith('$$') else text
    return WRITTEN.sub(lambda part: ''.join(piece if index % 2 else markdown_doc.FORMULA.sub(marked, piece) for index, piece in enumerate(CODE.split(part[0]))), whole)


def shown_better(data):
    return bool(picture_address(data) or data.get('text/html'))


def with_pictures(cell):
    def address(found):
        kind = cell.attachments.get(found[1])
        return f'data:{kind[0]};base64,{re.sub(chr(10), "", kind[1])}' if kind else found[0]
    return ATTACHMENT.sub(address, cell.source)


def with_equations(text):
    parts = FENCED.split(text)
    return ''.join(part if index % 2 else ENVIRONMENT.sub(r'$$\1$$', part) for index, part in enumerate(parts))


def coloured(source, lexer):
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_by_name
        from pygments.util import ClassNotFound
    except ImportError:
        return html.escape(source, quote=False), ''
    try:
        found = get_lexer_by_name({'ipython3': 'python', 'ipython': 'python'}.get(lexer, lexer), stripnl=False)
    except ClassNotFound:
        return html.escape(source, quote=False), ''
    formatter = HtmlFormatter(nowrap=True)
    return highlight(source, found, formatter).rstrip('\n'), formatter.get_style_defs('.code') + ' .code .err { border: 0; color: inherit; }'


@functools.lru_cache(maxsize=32)
def visible(fragment):
    soup = page_copy.quieted(page_copy.parsed(fragment))
    for tag in soup('style'):
        tag.decompose()
    return bool(soup.get_text().strip()) or bool(soup.find(['img', 'svg']))


def output_html(output):
    data = output.data
    if output.kind in ('stream', 'error'):
        return f'<pre class="{output.kind}">{html.escape(data["text/plain"].rstrip(), quote=False)}</pre>' if data['text/plain'].strip() else ''
    address = picture_address(data)
    if address:
        return f'<img src="{address}" alt="">'
    if data.get('text/html') and visible(data['text/html']):
        return f'<div class="{IGNORED}">{data["text/html"]}</div>'
    if data.get('text/markdown'):
        return f'<div class="text">{markdown_doc.render(with_equations(data["text/markdown"]))}</div>'
    if data.get('text/latex'):
        return f'<div class="formula">{html.escape(data["text/latex"], quote=False)}</div>'
    return f'<pre>{html.escape(plain_text_of(data), quote=False)}</pre>' if plain_text_of(data) else ''


def plain_text_of(data):
    return str(data.get('text/plain') or '').rstrip()


def lost(output):
    data = output.data
    return output.kind == 'result' and not picture_address(data) and any(key.startswith('application/') and key != 'application/json' for key in data) and not (data.get('text/html') and visible(data['text/html']))


def page(notebook, title):
    parts, style = [], ''
    for cell in notebook.cells:
        if not cell.source.strip() and not cell.outputs:
            continue
        if cell.kind == 'markdown':
            parts.append(f'<section class="text">{markdown_doc.render(with_equations(with_pictures(cell)))}</section>')
            continue
        if cell.kind == 'raw':
            parts.append(f'<pre class="raw">{html.escape(cell.source, quote=False)}</pre>')
            continue
        code, style = coloured(cell.source.rstrip(), notebook.lexer) if cell.source.strip() else ('', style)
        number = f'<div class="number">[{cell.number}]</div>' if cell.number is not None else ''
        parts.append(f'<div class="code {IGNORED}">{number}<pre>{code}</pre></div>' if code else '')
        parts += [f'<div class="output">{made}</div>' for made in map(output_html, cell.outputs) if made]
    return f'<!DOCTYPE html><html><head><title>{html.escape(title)}</title><style>{CSS}{style}</style></head><body>{"".join(parts)}</body></html>'


def fence(text, language=''):
    marks = '`' * max(3, *(len(run) + 1 for run in re.findall('`+', text) or ['']))
    return f'{marks}{language}\n{text.rstrip()}\n{marks}'


def output_markdown(output):
    data = output.data
    address = picture_address(data)
    if address:
        return f'![]({address})'
    if output.kind == 'result' and data.get('text/html') and visible(data['text/html']):
        soup = page_copy.quieted(page_copy.parsed(data['text/html']))
        return office_text.as_markdown(office_text.guarded(page_copy.plain_body(soup)), images=True).strip()
    if data.get('text/markdown') or data.get('text/latex'):
        return (data.get('text/markdown') or data['text/latex']).strip()
    return fence(plain_text_of(data), 'text') if plain_text_of(data) else ''


def as_markdown(notebook):
    parts = []
    for cell in notebook.cells:
        if cell.kind == 'markdown':
            parts.append(with_pictures(cell).strip())
        elif cell.kind == 'raw':
            parts.append(fence(cell.source) if cell.source.strip() else '')
        else:
            parts.append(fence(cell.source, notebook.language) if cell.source.strip() else '')
            parts += map(output_markdown, cell.outputs)
    return '\n\n'.join(filter(None, parts)) + '\n'


def commented(text):
    return '\n'.join(f'# {line}'.rstrip() for line in text.strip('\n').split('\n'))


def runnable(source):
    if source.lstrip().startswith('%%'):
        return commented(source)
    try:
        compile(source, 'cell', 'exec', flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        return source.rstrip()
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return '\n'.join(MAGIC.sub(r'\1# \2', line) for line in source.rstrip().split('\n'))


def as_python(notebook):
    if notebook.language not in PYTHON:
        raise CodedError('err_notebook_language', 'The notebook is not written in Python', language=notebook.language.capitalize())
    parts = []
    for cell in notebook.cells:
        if not cell.source.strip():
            continue
        parts.append(f'# %%\n{runnable(cell.source)}' if cell.kind == 'code' else f'# %% [{cell.kind}]\n{commented(cell.source)}')
    if not any(part.startswith('# %%\n') for part in parts):
        raise CodedError('err_document_empty', 'The notebook has no code')
    return '\n\n'.join(parts) + '\n'
