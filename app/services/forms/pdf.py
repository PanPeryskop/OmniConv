import re
from collections import Counter

import pymupdf

from ...utils.exceptions import CodedError
from ..pdf_changes import drop_second_copy, set_form_key
from .detect import closed_cells, find_fields, overlap, sheet_of
from .fields import ON, Field
from .layout import describe, in_reading_order, read_pieces, with_parts
from .meaning import for_office, understand
from .scans import is_scan
from .values import wants_capitals, written

KINDS = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: 'text', pymupdf.PDF_WIDGET_TYPE_CHECKBOX: 'check', pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: 'radio',
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: 'choice', pymupdf.PDF_WIDGET_TYPE_LISTBOX: 'choice', pymupdf.PDF_WIDGET_TYPE_SIGNATURE: 'signature',
}
TURNS = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}
OFF = ('Off', '', None, False)
HIDDEN = 1
FONT = pymupdf.Font('helv')
LARGEST, SMALLEST = 11, 5
LINE = 1.25
SIDE = 2
MULTILINE_FROM, TALL = 30, 45
LOWEST_CELL = 9
MAX_PAGES = 100
MAX_FIELDS = 3000


def open_form(path):
    try:
        doc = pymupdf.open(path)
    except Exception:
        raise CodedError('err_form_unreadable', 'This form cannot be read') from None
    if doc.needs_pass:
        raise CodedError('err_pdf_password', 'The PDF is protected with a password')
    if doc.page_count > MAX_PAGES:
        raise CodedError('err_form_pages', 'The form has too many pages', max=MAX_PAGES)
    if not has_widgets(doc) and doc.xref_get_key(doc.pdf_catalog(), 'AcroForm/XFA')[0] not in ('null', None):
        raise CodedError('err_form_xfa', 'This form works only in Adobe Reader')
    return doc


def has_widgets(doc):
    return any(widget.field_type in KINDS for page in doc for widget in page.widgets())


def reading_turn(page):
    turns = Counter()
    for block in page.get_text('dict', flags=0)['blocks']:
        for line in block.get('lines', ()):
            turns[TURNS.get((round(line['dir'][0]), round(line['dir'][1])), 0)] += sum(len(span['text']) for span in line['spans'])
    return max(turns, key=turns.get) if turns else page.rotation


def make_upright(page):
    page.set_rotation(reading_turn(page))
    if not page.rotation:
        return page
    turn, doc = page.rotation, page.parent
    for widget in page.widgets():
        kind, own = doc.xref_get_key(widget.xref, 'MK/R')
        doc.xref_set_key(widget.xref, 'MK/R', str(((int(own) if kind == 'int' else 0) - turn) % 360))
    page.remove_rotation()
    return doc.reload_page(page)


def rounded(rect):
    return tuple(round(value, 2) for value in rect)


def option_texts(widget):
    return [str(choice[1] if isinstance(choice, (list, tuple)) else choice) for choice in widget.choice_values or []]


def widget_field(widget):
    kind = KINDS[widget.field_type]
    flags = widget.field_flags or 0
    value = '' if widget.field_value in OFF or kind == 'signature' else ON if kind in ('check', 'radio') else str(widget.field_value)
    comb = kind == 'text' and flags & pymupdf.PDF_TX_FIELD_IS_COMB and widget.text_maxlen
    return Field(
        '', kind, rect=rounded(widget.rect), help=widget.field_label or '', name=widget.field_name or '', value=value, options=option_texts(widget) if kind == 'choice' else [],
        cells=widget.text_maxlen if comb else 0, max_length=widget.text_maxlen or 0 if kind == 'text' else 0,
        multiline=bool(kind == 'text' and flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE), required=bool(flags & pymupdf.PDF_FIELD_IS_REQUIRED), found_by='widget')


def widget_fields(page, seen):
    found = []
    for widget in page.widgets():
        if widget.field_type not in KINDS or widget.field_flags & pymupdf.PDF_FIELD_IS_READ_ONLY or widget.field_display == HIDDEN or widget.rect.is_empty:
            continue
        field = widget_field(widget)
        if field.kind != 'radio' and field.name in seen:
            continue
        seen.add(field.name)
        found.append(field)
    return found


def give_cells(fields, page):
    cells = [cell for cell in closed_cells(sheet_of(page)) if cell.height >= LOWEST_CELL]
    for field in fields:
        rect = pymupdf.Rect(field.rect)
        around = [cell for cell in cells if overlap(cell, rect) > 0.9 * rect.get_area()]
        cell = min(around, key=lambda item: item.get_area(), default=None)
        if cell and not any(other is not field and overlap(other.rect, cell) > 0.5 * pymupdf.Rect(other.rect).get_area() for other in fields):
            field.area = tuple(cell)


def with_radios(fields):
    groups, kept = {}, []
    for field in fields:
        if field.kind != 'radio':
            kept.append(field)
            continue
        first = groups.get(field.name)
        if not first:
            groups[field.name] = first = field
            first.parts, first.options, first.value, picked = [], [], '', first.value
            first.label, option = first.group or first.section or first.label, first.label
            kept.append(first)
        else:
            option, picked = field.label, field.value
        option = option if option and option not in first.options else f'{option} ({len(first.options) + 1})'.strip()
        first.options.append(option)
        first.parts.append({'rect': list(field.rect), 'page': field.page, 'cells': 0, 'name': field.name})
        first.value = option if picked else first.value
    return kept


def useful(field):
    if for_office(field.label, field.help, field.section):
        return False
    return field.found_by == 'widget' or bool(field.label)


def read_page(page, stack, seen, widgets, sheet=None):
    if widgets:
        fields, pieces = widget_fields(page, seen), read_pieces(page)
        give_cells(fields, page)
    else:
        sheet = sheet or sheet_of(page)
        fields, pieces = find_fields(sheet), sheet.pieces
    for field in fields:
        field.page, field.rect, field.area, field.found_by = page.number, rounded(field.rect), rounded(field.area), field.found_by or 'rules'
    fields = in_reading_order(fields)
    return with_parts(fields), pieces, describe(fields, pieces, stack)


def scanned_pages(doc):
    return [] if has_widgets(doc) else [page.number for page in doc if is_scan(page)]


def read_fields(doc, check=lambda: None, sheets=None):
    widgets, fields, stack, seen, texts = has_widgets(doc), [], (), set(), []
    for number in range(doc.page_count):
        check()
        sheet = (sheets or {}).get(number)
        page = doc[number] if sheet else make_upright(doc[number])
        found, pieces, stack = read_page(page, stack, seen, widgets, sheet)
        fields += found
        texts += [piece.text for piece in pieces]
    return finished(fields), wants_capitals(texts)


def finished(fields):
    fields = [field for field in with_radios(fields) if useful(field)][:MAX_FIELDS]
    for number, field in enumerate(fields, 1):
        field.id = f'f{number}'
        understand(field)
    return fields


def lines_at(text, size, width):
    count = 0
    for line in text.split('\n'):
        used, count = 0, count + 1
        for word in re.findall(r'\S+\s*', line):
            wide = FONT.text_length(word.rstrip(), size)
            if used and used + wide > width:
                used, count = 0, count + 1
            if wide > width:
                return None
            used += FONT.text_length(word, size)
    return count


def size_for(text, rect, multiline, largest=LARGEST):
    width, height = rect.width - 2 * SIDE - 1, rect.height - 1
    size = min(largest, max(SMALLEST, height * 0.8))
    while size >= SMALLEST:
        lines = lines_at(text, size, width) if multiline else FONT.text_length(text, size) <= width
        if lines and (not multiline or lines * size * LINE <= height or size == SMALLEST and lines == 1):
            return round(size, 1)
        size -= 0.5
    return None


def needs_lines(text, rect):
    if rect.height < MULTILINE_FROM:
        return False
    return rect.height >= TALL or '\n' in text or FONT.text_length(text, LARGEST) > rect.width - 2 * SIDE - 1


def pieces_of(field, text):
    if not field.parts or field.kind == 'radio':
        return [({'rect': field.rect, 'name': field.name, 'cells': field.cells}, text)]
    found, start = [], 0
    for part in field.parts:
        found.append((part, text[start:start + part['cells']]))
        start += part['cells']
    return found


def new_widget(page, part, field, text, number):
    widget = pymupdf.Widget()
    widget.field_name, widget.rect, widget.field_label = f'{field.id}_{number}', pymupdf.Rect(part['rect']), field.label[:120] or None
    if field.kind == 'check':
        widget.field_type, widget.field_value = pymupdf.PDF_WIDGET_TYPE_CHECKBOX, True
    else:
        widget.field_type, widget.text_font, widget.text_color = pymupdf.PDF_WIDGET_TYPE_TEXT, 'Helv', (0, 0, 0)
        set_text(widget, text, part['cells'], needs_lines(text, widget.rect))
    page.add_widget(widget)


def set_text(widget, text, cells, multiline):
    flags = widget.field_flags or 0
    if cells:
        widget.field_flags, widget.text_maxlen = flags | pymupdf.PDF_TX_FIELD_IS_COMB, cells
        widget.text_fontsize = round(min(LARGEST, widget.rect.height * 0.8, widget.rect.width / cells * 1.4), 1)
    else:
        widget.field_flags = flags | pymupdf.PDF_TX_FIELD_IS_MULTILINE if multiline else flags
        widget.text_fontsize = size_for(text, widget.rect, multiline, widget.text_fontsize or LARGEST) or SMALLEST
    widget.field_value = text


def change_widget(widget, field, part, text):
    if field.kind == 'check':
        widget.field_value = widget.on_state() if text else 'Off'
    elif field.kind == 'radio':
        if overlap(widget.rect, part['rect']) < 0.5 * widget.rect.get_area():
            return
        widget.field_value = True
    elif field.kind == 'choice':
        widget.field_value = text
    else:
        set_text(widget, text, part['cells'], field.multiline)
    widget.update()


def problem_of(field, text):
    if field.kind == 'text':
        if field.cells:
            return 'long' if len(text) > field.cells else None
        if field.max_length and len(text) > field.max_length:
            return 'long'
        rect = pymupdf.Rect(field.rect)
        return None if size_for(text, rect, field.multiline or field.found_by != 'widget' and rect.height >= MULTILINE_FROM) else 'long'
    return 'choice' if field.kind in ('choice', 'radio') and text not in field.options else None


def ready_values(fields, values):
    ready, wrong = {}, {'long': [], 'choice': []}
    for field in fields:
        if field.id not in values or field.kind == 'signature':
            continue
        text = written(field, values[field.id]) if field.kind == 'text' else values[field.id]
        if not text and field.found_by != 'widget':
            continue
        problem = problem_of(field, text) if text else None
        if problem:
            wrong[problem].append(field.label or f'{field.page + 1}')
        ready[field.id] = text
    for problem, code in (('long', 'err_form_too_long'), ('choice', 'err_form_choice')):
        if wrong[problem]:
            raise CodedError(code, 'Some answers do not fit into the form', fields=', '.join(wrong[problem][:5]), count=len(wrong[problem]))
    return ready


def write_values(doc, fields, values, flat):
    ready = ready_values(fields, values)
    widgets = {}
    for field in fields:
        if field.id not in ready:
            continue
        if field.kind == 'radio':
            part = field.parts[field.options.index(ready[field.id])] if ready[field.id] else None
            if part:
                widgets[field.name] = [(field, part, ON)]
            continue
        for number, (part, text) in enumerate(pieces_of(field, ready[field.id]), 1):
            if field.found_by == 'widget':
                widgets.setdefault(part['name'], []).append((field, part, text))
            else:
                new_widget(doc[field.page], part, field, text, number)
    if widgets:
        for page in doc:
            for widget in page.widgets():
                for field, part, text in widgets.get(widget.field_name, ()):
                    change_widget(widget, field, part, text)
        set_form_key(doc, 'NeedAppearances', 'false')
        drop_second_copy(doc)
    if flat:
        doc.bake(annots=False, widgets=True)
    return len(ready)
