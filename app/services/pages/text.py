import base64
import html
import re
from dataclasses import replace

from ..formulas import mathml, parse
from .model import EDGE_KINDS

CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
HEADINGS = ('title', 'heading')
HELD = 0xE000


def shown_whole(block):
    return block.kind in ('formula', 'picture') and bool(block.picture and block.spans)


def clean(text):
    return CONTROL.sub('', text)


def as_printed(span, block=None, number=1):
    text = (span.readings[0].text if span.readings else span.text).strip()
    return f'{block.marker} {text}' if block and not number and block.kind == 'list_item' and block.marker else text


def edges(page, names):
    return [block for block in page.blocks if block.kind in names]


def body(page):
    return [block for block in page.blocks if block.kind not in EDGE_KINDS]


def in_reading_order(page):
    top, bottom = edges(page, ('header',)), edges(page, ('footer', 'page_number'))
    middle = min((block.box[1] for block in body(page) if block.box), default=page.height / 2)
    above = [block for block in bottom if block.box and block.box[3] <= middle]
    return [*top, *above, *body(page), *(block for block in bottom if block not in above)]


def grid(block):
    rows, columns = block.shape
    values = [[''] * columns for _ in range(rows)]
    for cell in block.cells:
        values[cell.row][cell.column] = clean(cell.text)
    return values


def numbered(blocks):
    counts, previous = {}, None
    for block in blocks:
        start = block.kind == 'list_item' and (previous is None or previous.kind != 'list_item' or previous.list_kind != block.list_kind)
        if block.kind == 'list_item':
            digits = re.match(r'\d+', block.marker)
            counts[block.id] = int(digits[0]) if digits else 1 if start else counts.get(previous.id, 0) + 1
        previous = block
        yield block, start, counts.get(block.id, 0)


def as_text(document):
    pages = []
    for page in document.pages:
        parts, listed = [], False
        for block, _, number in numbered(in_reading_order(page)):
            if block.cells:
                text = '\n'.join('\t'.join(' '.join(value.split()) for value in row).rstrip() for row in grid(block))
            else:
                text = clean(block.text).strip()
            if not text:
                continue
            item = block.kind == 'list_item'
            if item:
                text = f'{f"{number}." if block.list_kind == "number" else "•"} {text}'
            if item and listed:
                parts[-1] += f'\n{text}'
            else:
                parts.append(text)
            listed = item
        pages.append('\n\n'.join(parts))
    return pages


def marked(text, numbers=True):
    text = re.sub(r'([\\`*<\[\]])', r'\\\1', clean(text).strip())
    text = re.sub(r'(?m)^(\s*)(#{1,6}\s|[-+>]\s|={3,}|-{3,})', r'\1\\\2', text)
    if numbers:
        text = re.sub(r'(?m)^(\s*\d{1,9})([.)]\s)', r'\1\\\2', text)
    return text.replace('\n', '  \n')


def in_cell(span):
    return f'${span.latex.replace("|", chr(92) + "vert ")}$' if span.latex else re.sub(r'([\\`*<|\[\]])', r'\\\1', clean(span.text))


def with_formulas(block, numbers=True):
    held = [span for span in block.spans if span.latex]
    text = ''.join(chr(HELD + held.index(span)) if span.latex else span.text for span in block.spans)
    text = marked(' '.join(text.split()) if block.kind in (*HEADINGS, 'list_item') else text, numbers)
    for place, span in enumerate(held):
        text = text.replace(chr(HELD + place), f'${span.latex}$')
    return text


def markdown_table(block):
    rows, columns = block.shape
    rows = [[''] * columns for _ in range(rows)]
    for cell in block.cells:
        rows[cell.row][cell.column] = ' '.join(' '.join(''.join(in_cell(span) for span in inner.spans) for inner in cell.blocks).split())
    lines = [f'| {" | ".join(row)} |' for row in rows]
    return '\n'.join([lines[0], f'|{" --- |" * len(rows[0])}', *lines[1:]])


def as_markdown(document):
    pages = []
    for page in document.pages:
        parts, listed = [], False
        for block, _, number in numbered(in_reading_order(page)):
            if block.cells:
                text = markdown_table(block)
            elif not block.text.strip():
                continue
            elif block.kind in HEADINGS:
                text = f'{"#" * max(1, min(6, block.level))} {with_formulas(block, numbers=False)}'
            elif block.kind == 'list_item':
                text = f'{f"{number}." if block.list_kind == "number" else "-"} {with_formulas(block)}'
            else:
                text = f'$${block.latex}$$' if block.latex else with_formulas(block)
                if is_bold(block):
                    text = '  \n'.join(f'**{line.strip()}**' for line in text.split('  \n'))
            item = block.kind == 'list_item'
            if item and listed:
                parts[-1] += f'\n{text}'
            else:
                parts.append(text)
            listed = item
        pages.append('\n\n'.join(parts))
    return pages


def shown_formula(latex, display=False):
    return mathml(parse(latex), display)


def html_spans(block, store):
    parts, plain = [], ''
    spans = [replace(span) for span in block.spans]
    if spans:
        spans[0].text, spans[-1].text = spans[0].text.lstrip(), spans[-1].text.rstrip()
    for span in spans:
        shown = shown_formula(span.latex) if span.latex else picture_tag(span.picture, store, span.text, height_of(span)) if span.picture else ''
        if shown:
            parts += [html_part(plain), shown]
            plain = ''
        else:
            plain += span.text
    return ''.join([*parts, html_part(plain)])


def height_of(span):
    return f' style="height:{(span.box[3] - span.box[1]) * 4 / 3:.0f}px;vertical-align:middle"' if span.box else ''


def html_part(text):
    return html.escape(clean(text)).replace('\n', '<br>')


def html_text(text):
    return html.escape(clean(text).strip()).replace('\n', '<br>')


def is_bold(block):
    return any(span.text.strip() for span in block.spans) and all(span.bold for span in block.spans if span.text.strip())


def html_table(block, store):
    rows = []
    for row in block.rows():
        cells = []
        for cell in row:
            name = 'th' if cell.header else 'td'
            spans = ''.join(f' {key}="{value}"' for key, value in (('rowspan', cell.row_span), ('colspan', cell.column_span)) if value > 1)
            align = next((inner.align for inner in cell.blocks if inner.align in ('center', 'right')), '')
            text = '<br>'.join(html_spans(inner, store) for inner in cell.blocks)
            cells.append(f'<{name}{spans}{f" style={chr(34)}text-align:{align}{chr(34)}" if align else ""}>{text}</{name}>')
        rows.append(f'<tr>{"".join(cells)}</tr>')
    return f'<table>{"".join(rows)}</table>'


def picture_tag(name, store, text='', style=''):
    data = store.picture(name) if name else b''
    kind = 'png' if name.endswith('.png') else 'jpeg'
    return f'<img alt="{html.escape(clean(text).strip())}" src="data:image/{kind};base64,{base64.b64encode(data).decode()}"{style}>' if data else ''


def html_picture(block, store):
    if block.kind != 'formula' or not block.spans:
        return picture_tag(block.picture, store, block.text)
    return f'<p style="text-align:center">{shown_formula(block.latex, True) if block.latex else picture_tag(block.picture, store, block.text, height_of(block)) or html_text(block.text)}</p>'


def as_html(document, store):
    pages = []
    for page in document.pages:
        parts, opened = [], ''
        for block, start, number in numbered(in_reading_order(page)):
            tag = ('ol' if block.list_kind == 'number' else 'ul') if block.kind == 'list_item' else ''
            if opened and (start or not tag):
                parts.append(f'</{opened}>')
                opened = ''
            if tag and not opened:
                parts.append(f'<ol start="{number}">' if tag == 'ol' and number != 1 else f'<{tag}>')
                opened = tag
            parts.append(html_picture(block, store))
            if shown_whole(block):
                continue
            if block.cells:
                parts.append(html_table(block, store))
            elif block.text.strip():
                name = 'li' if tag else f'h{max(1, min(6, block.level))}' if block.kind in HEADINGS else 'p'
                align = f' style="text-align:{block.align}"' if block.align in ('center', 'right') else ''
                small = block.kind in ('caption', 'footnote', *EDGE_KINDS)
                shown = f'<b>{html_spans(block, store)}</b>' if is_bold(block) and name in ('p', 'li') else html_spans(block, store)
                parts.append(f'<{name}{align}>{"<small>" if small else ""}{shown}{"</small>" if small else ""}</{name}>')
        if opened:
            parts.append(f'</{opened}>')
        pages.append(''.join(parts))
    return pages
