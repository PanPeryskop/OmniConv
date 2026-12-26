import io
import re
from collections import Counter
from statistics import median

from ...utils.xml_lock import one_at_a_time
from ..formulas import omml, parse
from .text import HEADINGS, body, clean, edges, numbered, shown_whole

BODY_SIZE = 11
SMALLEST_MARGIN, LARGEST_MARGIN = 36, 90
EMU = 12700
LONGEST_PAGE = 1584
PAGE_SHAPE = 842 / 595
ALIGNS = {'center': 'CENTER', 'right': 'RIGHT', 'justify': 'JUSTIFY'}
NUMBER = re.compile(r'\d+')


def typical_size(document):
    sizes = [block.size for page in document.pages for block in body(page) if block.size and block.kind in ('paragraph', 'list_item')]
    return round(median(sizes) * 2) / 2 if sizes else BODY_SIZE


def paper(page):
    width, height = min(page.width, LONGEST_PAGE), page.height
    return width, height if height <= LONGEST_PAGE else min(LONGEST_PAGE, width * PAGE_SHAPE)


def margins(page):
    boxes = [block.box for block in body(page) if block.box and block.kind != 'picture'] or [block.box for block in page.blocks if block.box]
    if not boxes:
        return (72,) * 4
    sides = (min(box[0] for box in boxes), min(box[1] for box in boxes), page.width - max(box[2] for box in boxes), page.height - max(box[3] for box in boxes))
    return tuple(max(SMALLEST_MARGIN, min(LARGEST_MARGIN, side)) for side in sides)


def edge_text(page, names):
    return '\n'.join(clean(block.text).strip() for block in edges(page, names) if block.text.strip())


def repeated(document, names):
    found = Counter(NUMBER.sub('0', edge_text(page, names)) for page in document.pages)
    pattern, count = found.most_common(1)[0]
    return pattern if pattern and (count > 1 or len(document.pages) == 1) else None


class DocxWriter:
    def __init__(self, document, store, flowing=()):
        from docx import Document
        self.source = document
        self.flowing = flowing
        self.store = store
        self.made = Document()
        self.size = typical_size(document)
        self.number = None
        self.width = self.height = 0

    def write(self, path):
        from docx.shared import Pt
        self.set_page(self.source.pages[0])
        self.set_styles()
        top, bottom = repeated(self.source, ('header',)), repeated(self.source, ('footer', 'page_number'))
        section = self.made.sections[0]
        self.edge(section.header, ('header',), top)
        self.edge(section.footer, ('footer', 'page_number'), bottom)
        for number, page in enumerate(self.source.pages):
            kept = {name for names, pattern in ((('header',), top), (('footer', 'page_number'), bottom)) for name in names if pattern and NUMBER.sub('0', edge_text(page, names)) == pattern}
            blocks = [block for block in page.blocks if block.kind not in kept]
            before = len(self.made.element.body) - 1
            for block, start, order in numbered(blocks):
                self.block(block, start, order)
            if number and page.number not in self.flowing and len(self.made.element.body) - 1 > before:
                self.break_before(before)
        if not len(self.made.paragraphs):
            self.made.add_paragraph()
        self.made.styles['Normal'].font.size = Pt(self.size)
        self.made.save(path)

    def set_page(self, page):
        from docx.enum.section import WD_ORIENT
        from docx.shared import Pt
        section = self.made.sections[0]
        width, height = paper(page)
        section.page_width, section.page_height = Pt(width), Pt(height)
        section.orientation = WD_ORIENT.LANDSCAPE if width > height else WD_ORIENT.PORTRAIT
        left, top, right, bottom = margins(page)
        section.left_margin, section.top_margin, section.right_margin, section.bottom_margin = (Pt(round(side, 1)) for side in (left, top, right, bottom))
        section.header_distance = section.footer_distance = Pt(min(28, top / 2, bottom / 2))
        self.width, self.height = width - left - right, height - top - bottom

    def set_styles(self):
        from docx.shared import Pt, RGBColor
        sizes = {}
        for _, block in self.source.blocks():
            if block.kind in HEADINGS and block.size:
                sizes.setdefault(self.level(block), []).append(block.size)
        for level, values in sizes.items():
            style = self.made.styles[f'Heading {level}']
            style.font.size = Pt(round(max(median(values), self.size) * 2) / 2)
            style.font.color.rgb = RGBColor(0, 0, 0)
        normal = self.made.styles['Normal'].paragraph_format
        normal.space_after, normal.line_spacing = Pt(6), 1.0

    @staticmethod
    def level(block):
        return max(1, min(6, block.level or 1))

    def edge(self, holder, names, pattern):
        page = next((page for page in self.source.pages if pattern and NUMBER.sub('0', edge_text(page, names)) == pattern), None)
        if page is None:
            return
        for index, block in enumerate(edges(page, names)):
            paragraph = holder.paragraphs[0] if not index else holder.add_paragraph()
            text = clean(block.text).strip()
            if self.counts_pages(names, page, text):
                self.field(paragraph, 'PAGE', text)
                self.start_number(int(text))
            else:
                paragraph.add_run(text)
            self.align(paragraph, block)
            self.shrink(paragraph, block)

    def counts_pages(self, names, page, text):
        if len(self.source.pages) < 2 or 'page_number' not in names or not text.isdecimal() or len(text) > 4:
            return False
        first = int(text) - self.source.pages.index(page)
        return first >= 0 and all(edge_text(other, names).split('\n')[-1] == str(first + index) for index, other in enumerate(self.source.pages))

    def start_number(self, value):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        found = OxmlElement('w:pgNumType')
        found.set(qn('w:start'), str(value))
        properties = self.made.sections[0]._sectPr
        properties.find(qn('w:cols')).addprevious(found)

    @staticmethod
    def field(paragraph, name, shown):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        field = OxmlElement('w:fldSimple')
        field.set(qn('w:instr'), name)
        paragraph._p.append(field)
        run = OxmlElement('w:r')
        text = OxmlElement('w:t')
        text.text = shown
        run.append(text)
        field.append(run)

    def break_before(self, position):
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        first = self.made.element.body[position]
        if first.tag == qn('w:p'):
            Paragraph(first, self.made).paragraph_format.page_break_before = True
            return
        extra = self.made.add_paragraph()
        extra.paragraph_format.page_break_before = True
        extra.paragraph_format.space_after = 0
        first.addprevious(extra._p)

    def align(self, paragraph, block):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        if block.align in ALIGNS:
            paragraph.alignment = getattr(WD_ALIGN_PARAGRAPH, ALIGNS[block.align])

    def shrink(self, paragraph, block):
        from docx.shared import Pt
        if block.size and abs(block.size - self.size) > self.size * 0.2:
            for run in [*paragraph.runs, *(run for link in paragraph.hyperlinks for run in link.runs)]:
                run.font.size = Pt(round(block.size * 2) / 2)

    def spans(self, paragraph, block, bold=None):
        from docx.enum.text import WD_COLOR_INDEX
        from docx.shared import RGBColor
        for index, span in enumerate(block.spans):
            text = clean(span.text)
            text = text.lstrip() if not index else text
            text = text.rstrip() if index == len(block.spans) - 1 else text
            if span.latex:
                paragraph._p.append(omml(parse(span.latex)))
                continue
            if span.picture and self.small_picture(paragraph, span):
                continue
            run = self.linked(paragraph, span.link, text) if span.link else paragraph.add_run(text)
            run.bold, run.italic, run.underline = span.bold or bold, span.italic or None, span.underline or None
            if span.doubt:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            if span.script in ('super', 'sub'):
                setattr(run.font, 'superscript' if span.script == 'super' else 'subscript', True)
            if span.color:
                run.font.color.rgb = RGBColor.from_string(span.color.lstrip('#').upper())

    @staticmethod
    def describe(shape, text, kind):
        about = shape._inline.docPr
        about.set('descr', clean(text))
        about.set('name', f'{kind.capitalize()} {about.get("id")}')

    def small_picture(self, paragraph, span):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt
        data = self.store.picture(span.picture)
        if not data:
            return False
        run = paragraph.add_run()
        shape = run.add_picture(io.BytesIO(data), width=Pt(max(4, min(self.width, span.box[2] - span.box[0]))))
        lowered = OxmlElement('w:position')
        lowered.set(qn('w:val'), str(-max(0, round(shape.height.pt - BODY_SIZE))))
        run._r.get_or_add_rPr().append(lowered)
        self.describe(shape, span.text, 'formula')
        return True

    @staticmethod
    def linked(paragraph, address, text):
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        run, link = paragraph.add_run(text), OxmlElement('w:hyperlink')
        link.set(qn('r:id'), paragraph.part.relate_to(address, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        run._r.addprevious(link)
        link.append(run._r)
        return run

    def block(self, block, start, order):
        if shown_whole(block) and block.latex:
            paragraph = self.made.add_paragraph()
            paragraph._p.append(omml(parse(block.latex), display=True))
            return
        if block.picture:
            self.picture(block)
        if shown_whole(block) and self.store.picture(block.picture):
            return
        if block.cells:
            self.table(block)
        elif not block.text.strip():
            return
        elif block.kind in HEADINGS:
            paragraph = self.made.add_heading(level=self.level(block))
            self.spans(paragraph, block)
            self.align(paragraph, block)
        else:
            style = {'number': 'List Number', 'bullet': 'List Bullet'}.get(block.list_kind) if block.kind == 'list_item' else 'Caption' if block.kind == 'caption' else None
            paragraph = self.made.add_paragraph(style=style)
            self.spans(paragraph, block)
            self.align(paragraph, block)
            self.shrink(paragraph, block)
            if block.kind == 'caption':
                self.plain_caption(paragraph)
            if style == 'List Number':
                self.count(paragraph, start, order)

    @staticmethod
    def plain_caption(paragraph):
        from docx.shared import RGBColor
        for run in paragraph.runs:
            if run.font.color.rgb is None:
                run.font.color.rgb = RGBColor(0x40, 0x40, 0x40)

    def count(self, paragraph, start, order):
        from ..markdown_doc import list_numbering
        if start:
            self.number = list_numbering(self.made, 'List Number', order)
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = 0
        properties.get_or_add_numId().val = int(self.number)

    def picture(self, block):
        from docx.image.exceptions import UnrecognizedImageError
        from docx.shared import Pt
        data = self.store.picture(block.picture)
        if not data:
            return
        wanted = min(self.width, block.box[2] - block.box[0] if block.box else self.width)
        if block.box and self.height > 0:
            wanted = min(wanted, self.height * (block.box[2] - block.box[0]) / max(1, block.box[3] - block.box[1]))
        paragraph = self.made.add_paragraph()
        try:
            shape = paragraph.add_run().add_picture(io.BytesIO(data), width=Pt(max(8, wanted)))
            if shown_whole(block):
                self.describe(shape, block.text, block.kind)
        except (UnrecognizedImageError, ValueError):
            paragraph._p.getparent().remove(paragraph._p)
            return
        paragraph.paragraph_format.keep_with_next = block.kind != 'formula'
        self.align(paragraph, block)

    def table(self, block):
        from docx.shared import Pt
        rows, columns = block.shape
        table = self.made.add_table(rows=rows, cols=columns, style='Table Grid')
        table.autofit = False
        widths = self.widths(block, columns)
        places = [list(row.cells) for row in table.rows]
        for row in places:
            for cell, width in zip(row, widths):
                cell.width = Pt(width)
        for column, width in zip(table.columns, widths):
            column.width = Pt(width)
        for cell in block.cells:
            place = places[cell.row][cell.column]
            if cell.row_span > 1 or cell.column_span > 1:
                place = place.merge(places[cell.row + cell.row_span - 1][cell.column + cell.column_span - 1])
            for index, inner in enumerate(cell.blocks):
                paragraph = place.paragraphs[0] if not index else place.add_paragraph()
                paragraph.paragraph_format.space_after = 0
                self.spans(paragraph, inner, cell.header or None)
                self.align(paragraph, inner)
                self.shrink(paragraph, inner)
        for row in table.rows:
            for place in row.cells:
                for paragraph in place.paragraphs:
                    paragraph.paragraph_format.space_after = 0
        self.repeat_header(table, block)
        gap = self.made.add_paragraph()
        gap.paragraph_format.space_after = 0

    def widths(self, block, columns):
        ends = [None] * (columns + 1)
        for cell in block.cells:
            if cell.box:
                ends[cell.column], ends[cell.column + cell.column_span] = cell.box[0], cell.box[2]
        if any(value is None for value in ends) or any(after <= before for before, after in zip(ends, ends[1:])):
            return [self.width / columns] * columns
        whole = ends[-1] - ends[0]
        scale = min(1, self.width / whole)
        return [max(12, (after - before) * scale) for before, after in zip(ends, ends[1:])]

    @staticmethod
    def repeat_header(table, block):
        from docx.oxml import OxmlElement
        for index, row in enumerate(block.rows()):
            if not all(cell.header for cell in row):
                return
            table.rows[index]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))


@one_at_a_time
def write_docx(document, store, path, flowing=()):
    DocxWriter(document, store, flowing).write(path)

