import re

import pymupdf

from .measure import Found


def described(drawing):
    from docx.oxml.ns import qn
    return ''.join(about.get('descr') or '' for about in drawing.iter(qn('wp:docPr')) if (about.get('name') or '').startswith('Formula'))


def words_of(paragraph):
    from docx.oxml.ns import qn
    signs = {qn('w:tab'): '\t', qn('w:br'): '\n', qn('w:cr'): '\n', qn('w:noBreakHyphen'): '-'}
    return ''.join((part.text or '') if part.tag == qn('w:t') else described(part) if part.tag == qn('w:drawing') else signs.get(part.tag, '') for run in paragraph.iter(qn('w:r')) if run.getparent().tag in (qn('w:p'), qn('w:hyperlink')) for part in run)


def paragraph_blocks(paragraph):
    from docx.oxml.ns import qn
    name = paragraph.style.name if paragraph.style is not None else ''
    blocks = [Found('picture') for drawing in paragraph._p.iter(qn('w:drawing')) if not described(drawing)]
    text = words_of(paragraph._p) + ''.join(part.text or '' for field in paragraph._p.iter(qn('w:fldSimple')) for part in field.iter(qn('w:t')))
    if text.strip():
        heading = re.fullmatch(r'Heading (\d)', name)
        kind = 'heading' if heading or name == 'Title' else 'list_item' if name.startswith('List') else 'paragraph'
        blocks.append(Found(kind, text, int(heading[1]) if heading else 1 if name == 'Title' else 0))
    return blocks


def table_block(table):
    cells = []
    for row, line in enumerate(table._tbl.tr_lst):
        column = line.grid_before
        for cell in line.tc_lst:
            if cell.vMerge != 'continue':
                cells.append((row, column, cell.bottom - cell.top, cell.grid_span, cell_text(cell)))
            column += cell.grid_span
    return Found('table', cells=cells)


def cell_text(cell):
    from docx.oxml.ns import qn
    return '\n'.join(words_of(paragraph) for paragraph in cell.iter(qn('w:p')))


def container(parent):
    from docx.table import Table
    blocks = []
    for item in parent.iter_inner_content():
        blocks += [table_block(item)] if isinstance(item, Table) else paragraph_blocks(item)
    return blocks


def read_docx(path):
    from docx import Document
    document = Document(path)
    top, bottom = [], []
    for section in document.sections:
        for parts, holder in ((top, section.header), (bottom, section.footer)):
            if not holder.is_linked_to_previous:
                parts += container(holder)
    return top + container(document) + bottom


def read_pdf(path):
    with pymupdf.open(path) as document:
        return [Found('paragraph', block[4]) for page in document for block in page.get_text('blocks', sort=False) if block[6] == 0]


def read_text(path):
    with open(path, encoding='utf-8') as handle:
        return [Found('paragraph', part) for part in handle.read().split('\n\n') if part.strip()]


READERS = {'docx': read_docx, 'pdf': read_pdf, 'txt': read_text}
