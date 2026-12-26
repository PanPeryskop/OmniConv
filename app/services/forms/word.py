import re
from copy import deepcopy
from dataclasses import dataclass, field as made

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from ...utils.exceptions import CodedError
from .fields import ON, Field
from .layout import BOXES, LETTERED_RE, capitals, letters, names_person, tidy
from .meaning import SIGNATURE_RE, folded, for_office, keys_of, understand
from .values import wants_capitals, written

W14 = '{http://schemas.microsoft.com/office/word/2010/wordml}'
SPOT = '\ufffc'
TICKED = {'\uf0a8': '\uf0fe', '\uf06f': '\uf0fe', '\uf071': '\uf0fe', '\uf02a': '\uf0fe'}
FULL_BOXES = '☒☑\uf0fe\uf0fd'
BOX_RE = re.compile(rf'[{BOXES}{FULL_BOXES}]|\[\s{{1,3}}\]')
FILL_RE = re.compile(r'(?:[.\u2026]{4,}|\u2026[.\u2026]+|_{3,})(?:[ \u00a0]{0,2}(?:[.\u2026]{4,}|\u2026{2,}|_{3,}))*|(?:\.\s){5,}\.?|(?:_\s){3,}_?')
BLANK_RE = re.compile(r'[\s\u00a0]{5,}|\t')
SENTENCE_RE = re.compile(r'(?<=\w{3}[.;!?])\s+(?=[^\W\d_a-ząćęłńóśźż])')
APART_RE = re.compile(r'\t+|[\s\u00a0]{3,}')
HEADING_RE = re.compile(r'(?:heading|title|subtitle|nagłówek|überschrift|título)\s*(\d?)', re.I)
MAX_FIELDS = 3000
AROUND = (320, 160)
SHORT = 60
LONG = 160
NEARBY = 220
LEAD = 9
LEAD_RE = re.compile(r'\W*\d{1,2}[.)]\s*\D')
EASY = ('text', 'date', 'comboBox', 'dropDownList')


@dataclass
class Mark:
    char: str
    node: object = None
    index: int = 0
    underlined: bool = False


@dataclass
class Page:
    controls: list
    legacy: list
    fields: list = made(default_factory=list)
    spots: list = made(default_factory=list)
    text: list = made(default_factory=list)
    stack: list = made(default_factory=list)
    length: int = 0
    open_line: bool = False

    def write(self, text):
        self.text.append(text)
        self.length += len(text)

    def add(self, field, start, end):
        field.sections = [title for _level, title in self.stack]
        self.fields.append(field)
        self.spots.append((start, end))

    def head(self, text, level):
        self.stack = [*((one, title) for one, title in self.stack if one < level), (level, tidy(text))]


def open_word(path):
    try:
        return Document(path)
    except Exception:
        raise CodedError('err_form_unreadable', 'This form cannot be read') from None


def is_control(sdt):
    about = sdt.find(qn('w:sdtPr'))
    return about is not None and (about.find(f'{W14}checkbox') is not None or any(about.find(qn(f'w:{kind}')) is not None for kind in (*EASY, 'showingPlcHdr')))


def is_on(node):
    return node is not None and (node.get(qn('w:val')) or node.get(f'{W14}val') or '1') not in ('0', 'false', 'off')


def is_underlined(run):
    about = run.find(qn('w:rPr'))
    line = about.find(qn('w:u')) if about is not None else None
    return line is not None and line.get(qn('w:val')) != 'none'


def run_marks(run, state):
    underlined = is_underlined(run)
    for node in run:
        if node.tag == qn('w:fldChar'):
            kind, form = node.get(qn('w:fldCharType')), node.find(qn('w:ffData'))
            if kind == 'begin':
                state.append(form is not None)
                if form is not None:
                    yield Mark(SPOT, form)
            elif kind == 'end' and state:
                state.pop()
        elif any(state):
            continue
        elif node.tag == qn('w:t'):
            yield from (Mark(char, node, index, underlined) for index, char in enumerate(node.text or ''))
        elif node.tag == qn('w:tab'):
            yield Mark('\t', node, 0, underlined)
        elif node.tag in (qn('w:br'), qn('w:cr')):
            yield Mark('\n', node)
        elif node.tag == qn('w:sym'):
            yield Mark(chr(0xF000 | int(node.get(qn('w:char'), '0'), 16) & 0xFFF), node)


def marks_of(node, state=None):
    state = [] if state is None else state
    for child in node:
        if child.tag == qn('w:r'):
            yield from run_marks(child, state)
        elif child.tag == qn('w:sdt'):
            if is_control(child):
                yield Mark(SPOT, child)
            else:
                yield from marks_of(child.find(qn('w:sdtContent')), state)
        elif child.tag in (qn('w:hyperlink'), qn('w:ins'), qn('w:smartTag'), qn('w:fldSimple')):
            yield from marks_of(child, state)


def plain(node):
    return ''.join(item.text or '' for item in node.iter(qn('w:t'))).strip()


def has_leader(paragraph):
    return any(stop.get(qn('w:leader')) in ('dot', 'underscore', 'hyphen', 'middleDot') for stop in paragraph.iter(qn('w:tab')) if stop.getparent().tag == qn('w:tabs'))


def blanks_of(paragraph, marks):
    text = ''.join(mark.char for mark in marks)
    found = [(match.start(), match.start() + len(match.group().rstrip()), 'fill') for match in FILL_RE.finditer(text)]
    found += [(match.start(), match.end(), 'tick') for match in BOX_RE.finditer(text)]
    found += [(index, index + 1, 'spot') for index, char in enumerate(text) if char == SPOT]
    leader = has_leader(paragraph)
    for match in BLANK_RE.finditer(text):
        start, end = match.span()
        if all(mark.underlined for mark in marks[start:end]) or leader and '\t' in match.group():
            found.append((start, end, 'fill'))
    kept = []
    for start, end, kind in sorted(found):
        if not kept or start >= kept[-1][1]:
            kept.append((start, end, kind))
    return text, kept


def bare(text):
    return FILL_RE.sub(' ', text.replace(SPOT, ' '))


def nearest(text):
    return tidy(SENTENCE_RE.split(bare(text).strip())[-1][-LONG:])


def heading_level(document_styles, paragraph, text):
    about = paragraph.find(qn('w:pPr'))
    style = about.find(qn('w:pStyle')) if about is not None else None
    named = HEADING_RE.match(document_styles.get(style.get(qn('w:val')), '')) if style is not None else None
    if named:
        return int(named.group(1) or 1)
    lettered = LETTERED_RE.match(text)
    runs = [run for run in paragraph.iter(qn('w:r')) if plain(run)]
    bold = bool(runs) and all(run.find(qn('w:rPr')) is not None and is_on(run.find(qn('w:rPr')).find(qn('w:b'))) for run in runs)
    if len(text) > 120 or not (bold or capitals(text)) or letters(text) < 4:
        return None
    if lettered:
        return 1 + len(re.findall(r'\d+', lettered.group(2)))
    return 1 if names_person(text) else 2


class Reader:
    def __init__(self, document):
        self.body = document.element.body
        self.styles = {style.style_id: style.name for style in document.styles}
        self.page = Page(list(self.body.iter(qn('w:sdt'))), list(self.body.iter(qn('w:ffData'))))
        self.paragraphs = list(self.body.iter(qn('w:p')))
        self.numbers = {id(paragraph): number for number, paragraph in enumerate(self.paragraphs)}
        self.last = ''

    def read(self):
        self.blocks(self.body)
        whole = ''.join(self.page.text)
        for field, (start, end) in zip(self.page.fields, self.page.spots, strict=True):
            field.place = [whole[max(0, start - AROUND[0]):start], whole[end:end + AROUND[1]]]
            field.line = ' '.join(SENTENCE_RE.split(bare(whole[max(0, start - NEARBY):start]))[-1].split())
        return self.page.fields

    def blocks(self, parent, around=''):
        nodes = list(parent)
        for index, node in enumerate(nodes):
            if node.tag == qn('w:p'):
                following = nodes[index + 1] if index + 1 < len(nodes) and nodes[index + 1].tag == qn('w:p') else None
                self.paragraph(node, around, plain(following) if following is not None else '', following)
            elif node.tag == qn('w:tbl'):
                self.table(node)
                self.last, self.page.open_line = '', False
            elif node.tag == qn('w:sdt'):
                if is_control(node):
                    start = self.page.length
                    self.page.write(f'{plain(node)}\n')
                    self.control(node, around or nearest(self.last), start, start + len(plain(node)))
                else:
                    self.blocks(node.find(qn('w:sdtContent')), around)

    def paragraph(self, node, around, after, following):
        marks = list(marks_of(node))
        text, blanks = blanks_of(node, marks)
        begin = self.page.length
        self.page.write(text.replace(SPOT, '____') + '\n')
        shift = lambda place: begin + place + 3 * text[:place].count(SPOT)
        number = self.numbers[id(node)]
        if not blanks:
            said = text.strip()
            level = heading_level(self.styles, node, said) if said and not around else None
            if level:
                self.page.head(said, level)
            elif said.endswith(':') and len(said) <= SHORT and keys_of(tidy(said))[0] and not (following is not None and not after) and not self.answered_below(following):
                end = begin + len(text)
                self.page.add(Field('', 'text', label=tidy(said), name=f'after:{number}'), end, end)
            elif said and not around and (said.endswith(':') or LEAD_RE.match(said)):
                self.page.head(said, LEAD)
            self.last, self.page.open_line = said or self.last, False
            return
        only = not re.sub(r'\W', '', bare(BOX_RE.sub(' ', text)))
        captions = self.captions(after, following, sum(kind != 'tick' for *_, kind in blanks)) if only else []
        if only and not captions and self.page.open_line:
            return
        done, order, ticked = 0, 0, ''
        for position, (start, end, kind) in enumerate(blanks):
            left = text[done:start]
            next_start = blanks[position + 1][0] if position + 1 < len(blanks) else len(text)
            if kind == 'tick' or kind == 'spot' and self.is_tick(marks[start].node):
                label = nearest_after(text[end:next_start]) or nearest(left) or around
                done, ticked = next_start if nearest_after(text[end:next_start]) else end, label
            else:
                label = captions[order] if order < len(captions) else nearest(left) if letters(left) > 1 else ticked or around or (nearest(self.last) if order == 0 else '')
                order, done, ticked = order + 1, end, ''
            if kind == 'spot':
                self.control(marks[start].node, label, shift(start), shift(end) + 3)
            elif kind == 'tick':
                on = ON if text[start:end] in FULL_BOXES else ''
                self.page.add(Field('', 'check', label=label, value=on, group=tidy(self.last)), shift(start), shift(end))
                self.page.fields[-1].name = f'tick:{number}:{start}:{end}'
            else:
                self.page.add(Field('', 'text', label=label, name=f'fill:{number}:{start}:{end}'), shift(start), shift(end))
        words = bare(BOX_RE.sub(' ', text)).strip()
        self.last = words if letters(words) > 1 and not any(kind == 'tick' for *_, kind in blanks) else self.last
        self.page.open_line = blanks[-1][2] == 'fill' and not text[blanks[-1][1]:].strip()

    @staticmethod
    def answered_below(following):
        return following is not None and bool(blanks_of(following, list(marks_of(following)))[1])

    @staticmethod
    def captions(after, following, count):
        if following is None or not after or len(after) > LONG or not (after.startswith('(') or SIGNATURE_RE.search(folded(after)) or keys_of(after)[0]):
            return []
        text, blanks = blanks_of(following, list(marks_of(following)))
        parts = [tidy(part.strip(' ()')) for part in APART_RE.split(text.strip()) if letters(part) > 1]
        return [] if blanks or after.endswith(':') else parts if len(parts) == count else [tidy(after.strip(' ()'))] if count == 1 else []

    def is_tick(self, node):
        if node.tag == qn('w:ffData'):
            return node.find(qn('w:checkBox')) is not None
        return node.find(qn('w:sdtPr')).find(f'{W14}checkbox') is not None

    def control(self, node, label, start, end):
        field = self.legacy(node) if node.tag == qn('w:ffData') else self.modern(node)
        if field:
            field.label = label if letters(label) > 1 else field.help or label
            self.page.add(field, start, end)

    def legacy(self, node):
        name, tip = f'legacy:{self.page.legacy.index(node)}', node.find(qn('w:helpText'))
        about = tidy(tip.get(qn('w:val')) or '') if tip is not None else ''
        box, choice, line = (node.find(qn(f'w:{kind}')) for kind in ('checkBox', 'ddList', 'textInput'))
        if box is not None:
            state = box.find(qn('w:checked')) if box.find(qn('w:checked')) is not None else box.find(qn('w:default'))
            return Field('', 'check', name=name, help=about, value=ON if is_on(state) else '')
        if choice is not None:
            return Field('', 'choice', name=name, help=about, options=[entry.get(qn('w:val')) or '' for entry in choice.findall(qn('w:listEntry'))])
        limit = line.find(qn('w:maxLength')) if line is not None else None
        return Field('', 'text', name=name, help=about, max_length=int(limit.get(qn('w:val'))) if limit is not None else 0, value=result_of(node).strip('\u2002 '))

    def modern(self, node):
        about, name = node.find(qn('w:sdtPr')), f'control:{self.page.controls.index(node)}'
        lock, title = about.find(qn('w:lock')), about.find(qn('w:alias'))
        if lock is not None and lock.get(qn('w:val')) in ('contentLocked', 'sdtContentLocked'):
            return None
        help_text, box = tidy(title.get(qn('w:val')) or '') if title is not None else '', about.find(f'{W14}checkbox')
        if box is not None:
            return Field('', 'check', name=name, help=help_text, value=ON if is_on(box.find(f'{W14}checked')) else '')
        value = '' if is_on(about.find(qn('w:showingPlcHdr'))) else plain(node.find(qn('w:sdtContent')))
        listed = about.find(qn('w:dropDownList')) if about.find(qn('w:dropDownList')) is not None else about.find(qn('w:comboBox'))
        options = [entry.get(qn('w:displayText')) or entry.get(qn('w:val')) or '' for entry in listed.findall(qn('w:listItem'))] if listed is not None else []
        strict = about.find(qn('w:dropDownList')) is not None
        return Field('', 'choice' if strict else 'text', name=name, help=help_text, value=value, options=[option for option in options if option] if strict else [])

    def table(self, node):
        rows = [cells_of(row) for row, _control in opened(node, 'w:tr')]
        empty = [bool(row) and any(cell.empty for cell in row) for row in rows]
        header, titles = grid_header(rows, empty), titles_of(rows)
        for number, row in enumerate(rows):
            if len(row) == 1 and not row[0].empty and not row[0].joined and row[0].control is None:
                self.blocks(row[0].node)
                continue
            for index, cell in enumerate(row):
                if cell.joined:
                    continue
                if cell.empty and number in titles.values():
                    continue
                label, line = self.cell_label(rows, header, titles, number, index)
                if not cell.empty:
                    if index:
                        self.page.write(' | ')
                    self.page.open_line = False
                    if cell.control is not None:
                        start = self.page.length
                        self.page.write(cell.text)
                        self.control(cell.control, label, start, self.page.length)
                    else:
                        self.inside_cell(cell.node, label, line, '' if number not in titles else ' · '.join(other.text for other in rows[titles[number]] if other.text))
                    continue
                paragraph = cell.node.find(qn('w:p'))
                if label and paragraph is not None:
                    first = row[0].text if line and index and letters(row[0].text) > 1 else ''
                    place = self.page.length
                    self.page.add(Field('', 'text', label=label, group=tidy(first), row=line, name=f'cell:{self.numbers[id(paragraph)]}'), place, place)
                self.page.write(' | ')
            self.page.write('\n')

    def inside_cell(self, node, label, line, titles):
        begin = len(self.page.fields)
        self.blocks(node, label)
        for field in self.page.fields[begin:]:
            field.row = field.row or line
            field.group = field.group or (tidy(titles) if not label else label if label != field.label else '')

    @staticmethod
    def cell_label(rows, header, titles, number, index):
        row, cell = rows[number], rows[number][index]
        head = next((other for other in rows[header] if other.start <= cell.start < other.end), None) if header is not None and number > header else None
        if head:
            return tidy(head.text), number - header
        if number in titles:
            title = next((other for other in rows[titles[number]] if other.start <= cell.start < other.end), None)
            again = sum(top == titles[number] for top in titles.values()) > 1
            return tidy(title.text) if title else '', number - titles[number] if again else 0
        left = row[index - 1] if index else None
        if left and not left.empty and not left.open and letters(bare(left.text)) > 1 and len(left.text) <= LONG:
            return tidy(left.text), 0
        above = next((other for other in rows[number - 1] if other.start <= cell.start < other.end), None) if number and all(other.empty for other in row) else None
        return (tidy(above.text), 0) if above and not above.empty and letters(bare(above.text)) > 1 and len(above.text) <= LONG else ('', 0)


@dataclass
class Cell:
    node: object
    text: str
    start: int
    end: int
    empty: bool
    joined: bool
    control: object = None

    @property
    def open(self):
        return bool(FILL_RE.search(self.text))


def opened(parent, tag, control=None):
    for node in parent:
        if node.tag == qn(tag):
            yield node, control
        elif node.tag == qn('w:sdt'):
            yield from opened(node.find(qn('w:sdtContent')), tag, node if is_control(node) else None)


def cells_of(row):
    found, place = [], 0
    for node, control in opened(row, 'w:tc'):
        about = node.find(qn('w:tcPr'))
        span = about.find(qn('w:gridSpan')) if about is not None else None
        merge = about.find(qn('w:vMerge')) if about is not None else None
        width = int(span.get(qn('w:val')) or 1) if span is not None else 1
        text, joined = plain(node), merge is not None and merge.get(qn('w:val')) != 'restart'
        filled = bool(text) or joined or any(next(node.iter(qn(tag)), None) is not None for tag in ('w:drawing', 'w:pict', 'w:sdt', 'w:ffData', 'w:tbl', 'w:sym'))
        found.append(Cell(node, text, place, place + width, not filled and control is None, joined, control))
        place += width
    return found


def titles_of(rows):
    titles, last = {}, None
    for number, row in enumerate(rows):
        written_in = sum(cell.open for cell in row)
        if last is not None and written_in >= 2 and [cell.start for cell in row] == [cell.start for cell in rows[last]]:
            titles[number] = last
        else:
            last = number if not written_in and sum(letters(cell.text) > 1 for cell in row) >= 2 else None
    return titles


def grid_header(rows, empty):
    for number, row in enumerate(rows[:-2]):
        below = rows[number + 1:]
        if len(row) > 1 and not empty[number] and all(len(other) == len(row) for other in below[:2]) and empty[number + 1] and empty[number + 2]:
            open_cells = sum(cell.empty for other in below[:2] for cell in other)
            if open_cells > 2 or below[0][0].empty or len(row) > 2 and open_cells == 2 and all(re.fullmatch(r'\W*\d*\W*', other[0].text) for other in below[:2]):
                return number
    return None


def nearest_after(text):
    return tidy(bare(text).strip().partition('\n')[0])


def result_of(form):
    return ''.join(node.text or '' for node in result_texts(form))


def result_runs(form):
    run = form.getparent().getparent()
    depth, shown = 0, False
    for node in [run, *run.itersiblings()]:
        for mark in node.iter(qn('w:fldChar')):
            kind = mark.get(qn('w:fldCharType'))
            depth += (kind == 'begin') - (kind == 'end')
            shown = shown or kind == 'separate' and depth == 1
        if depth <= 0:
            return
        if shown and node.tag == qn('w:r') and node.find(qn('w:fldChar')) is None:
            yield node


def result_texts(form):
    return [text for run in result_runs(form) for text in run.iter(qn('w:t'))]


def read_fields(document):
    fields = [field for field in Reader(document).read() if letters(field.label) > 1 and not for_office(field.label, field.help)][:MAX_FIELDS]
    for number, field in enumerate(fields, 1):
        field.id, field.found_by = f'f{number}', 'word'
        understand(field)
    return fields, wants_capitals([paragraph.text for paragraph in document.paragraphs])


def set_text(node, text):
    node.text = text
    node.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')


def new_text(text):
    node = OxmlElement('w:t')
    set_text(node, text)
    return node


def replace_marks(marks, start, end, text):
    touched = {}
    for mark in marks[start:end]:
        touched.setdefault(id(mark.node), (mark.node, []))[1].append(mark.index)
    for number, (node, places) in enumerate(touched.values()):
        said = text if number == 0 else ''
        if node.tag == qn('w:t'):
            set_text(node, node.text[:places[0]] + said + node.text[places[-1] + 1:])
        else:
            if said:
                node.addprevious(new_text(said))
            node.getparent().remove(node)


def fill_line(marks, start, end, text):
    before, after = marks[start - 1].char if start else ' ', marks[end].char if end < len(marks) else ' '
    replace_marks(marks, start, end, f'{"" if before.isspace() or before in "([" else " "}{text}{"" if not after.isalnum() else " "}')


def tick(marks, start, end):
    node, shown = marks[start].node, ''.join(mark.char for mark in marks[start:end])
    if node.tag == qn('w:sym'):
        node.set(qn('w:char'), 'F0FE')
    else:
        replace_marks(marks, start, end, '[X]' if shown.startswith('[') else TICKED.get(shown, '☒'))


def append_text(paragraph, text, spaced):
    runs = paragraph.findall(qn('w:r'))
    run = OxmlElement('w:r')
    look = runs[-1].find(qn('w:rPr')) if runs else None
    if look is None:
        about = paragraph.find(qn('w:pPr'))
        look = about.find(qn('w:rPr')) if about is not None else None
    if look is not None:
        kept = OxmlElement('w:rPr')
        kept.extend([deepcopy(child) for child in look if child.tag not in (qn('w:b'), qn('w:bCs'), qn('w:ins'), qn('w:del'))])
        run.append(kept)
    run.append(new_text(f'{" " if spaced else ""}{text}'))
    paragraph.append(run)


def write_control(node, field, text):
    about, content = node.find(qn('w:sdtPr')), node.find(qn('w:sdtContent'))
    box = about.find(f'{W14}checkbox')
    if box is not None:
        state = box.find(f'{W14}checked')
        if state is None:
            state = box.makeelement(f'{W14}checked')
            box.insert(0, state)
        state.set(f'{W14}val', '1' if text else '0')
        look = box.find(f'{W14}{"" if text else "un"}checkedState')
        text = chr(int(look.get(f'{W14}val'), 16)) if look is not None and look.get(f'{W14}val') else '☒' if text else '☐'
    for name in ('w:showingPlcHdr', 'w:dataBinding'):
        extra = about.find(qn(name))
        if extra is not None:
            about.remove(extra)
    for style in list(content.iter(qn('w:rStyle'))):
        style.getparent().remove(style)
    texts = list(content.iter(qn('w:t')))
    if texts:
        for index, item in enumerate(texts):
            set_text(item, text if index == 0 else '')
        return
    run = OxmlElement('w:r')
    run.append(new_text(text))
    paragraph = next(content.iter(qn('w:p')), None)
    (content if paragraph is None else paragraph).append(run)


def write_legacy(form, field, text):
    box, choice = form.find(qn('w:checkBox')), form.find(qn('w:ddList'))
    if box is not None or choice is not None:
        parent, name, value = (box, 'w:checked', '1' if text else '0') if box is not None else (choice, 'w:result', str(field.options.index(text)))
        state = parent.find(qn(name))
        if state is None:
            state = OxmlElement(name)
            if choice is not None:
                parent.insert(0, state)
            else:
                parent.append(state)
        state.set(qn('w:val'), value)
        return
    texts = result_texts(form)
    if texts:
        for index, item in enumerate(texts):
            set_text(item, text if index == 0 else '')
        return
    runs = list(result_runs(form))
    if runs:
        runs[0].append(new_text(text))


def ready_values(fields, values):
    ready, wrong = [], []
    for field in fields:
        if field.id not in values or field.kind == 'signature':
            continue
        text = written(field, values[field.id])
        if not text and not field.value:
            continue
        if field.kind == 'choice' and text not in field.options:
            wrong.append(('err_form_choice', field.label))
        elif field.max_length and len(text) > field.max_length:
            wrong.append(('err_form_too_long', field.label))
        ready.append((field, text))
    if wrong:
        named = [label for code, label in wrong if code == wrong[0][0]]
        raise CodedError(wrong[0][0], 'Some answers do not fit into the form', fields=', '.join(named[:5]), count=len(named))
    return ready


def write_values(document, fields, values):
    body = document.element.body
    paragraphs, controls, forms = (list(body.iter(qn(tag))) for tag in ('w:p', 'w:sdt', 'w:ffData'))
    marks = {}
    ready = ready_values(fields, values)
    for field, text in reversed(ready):
        kind, *numbers = field.name.split(':')
        place, *span = map(int, numbers)
        if kind == 'control':
            write_control(controls[place], field, text)
        elif kind == 'legacy':
            write_legacy(forms[place], field, text)
        elif kind in ('cell', 'after'):
            append_text(paragraphs[place], text, kind == 'after')
        else:
            known = marks.setdefault(place, list(marks_of(paragraphs[place])))
            if kind == 'fill':
                fill_line(known, *span, text)
            elif text:
                tick(known, *span)
    return len(ready)
