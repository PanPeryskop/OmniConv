import re
from bisect import bisect_left
from math import isfinite

from lxml import etree

from . import package as packages
from .inflate import DOUBTFUL, WHOLE

MAIN = r'xl/(worksheets/sheet\d*|sharedStrings|workbook)\.xml'
SHEETS = r'xl/worksheets/[^/]+\.xml'
SPACE = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
WORKBOOK, STRINGS, STYLES = 'xl/workbook.xml', 'xl/sharedStrings.xml', 'xl/styles.xml'
LINKS = packages.links_name(WORKBOOK)
PLACE = re.compile(r'([A-Z]{1,3})([1-9]\d{0,6})')
NUMBER, SWITCH = r'\d{1,9}(?:\.\d+)?', r'0|1|true|false'
ROW_MARKS = {'r': '', 'spans': r'[\d: ]+', 's': r'\d{1,5}', 'ht': NUMBER, 'outlineLevel': '[0-7]', **dict.fromkeys(('customFormat', 'customHeight', 'hidden', 'collapsed', 'thickTop', 'thickBot'), SWITCH)}
CELL_MARKS = {'r': '', 's': r'\d{1,5}', 't': 's|b|n|e|str|inlineStr|d', 'cm': r'\d{1,5}', 'vm': r'\d{1,5}'}
MAX_ROW, MAX_COLUMN = 1_048_576, 16_384


def cut_tail(package, name, inner, outer):
    mend = package.mends.get(name)
    if package.states.get(name) in (WHOLE, DOUBTFUL) or not mend or inner.encode() not in mend.tail:
        return
    root = package.tree(name)
    last = [item for item in root.iter(f'{SPACE}{inner}')]
    if last and etree.QName(last[-1].getparent()).localname == outer:
        packages.remove(last[-1])
        package.put(name, root)


def new_workbook(package):
    root = etree.Element(f'{SPACE}workbook', nsmap={None: SPACE.strip('{}'), 'r': packages.OFFICE})
    sheets, links = etree.SubElement(root, f'{SPACE}sheets'), packages.new_links()
    for number, name in enumerate(package.named(SHEETS), 1):
        found = packages.add_link(links, 'worksheet', name.removeprefix('xl/'))
        sheet = etree.SubElement(sheets, f'{SPACE}sheet', name=f'Sheet{number}', sheetId=str(number))
        sheet.set(f'{{{packages.OFFICE}}}id', found)
    package.put(WORKBOOK, root)
    package.put(LINKS, links)


def usable_workbook(package):
    if WORKBOOK not in package.files or not package.intact(LINKS) or not package.intact(WORKBOOK):
        return False
    targets = {packages.target_of(LINKS, link) for link in package.tree(LINKS)}
    return bool(targets & set(package.named(SHEETS)))


def drop_sheets(package):
    root, dead = packages.dead_references(package, WORKBOOK)
    lost = [item for item in dead if etree.QName(item).localname == 'sheet']
    for item in dead:
        packages.remove(item)
    names = [item.get('name') or '' for item in lost]
    if lost:
        for item in [item for item in root.iter(f'{SPACE}definedName') if item.get('localSheetId') or any(name in (item.text or '') for name in names)]:
            packages.remove(item)
        for view in root.iter(f'{SPACE}workbookView'):
            for key in ('activeTab', 'firstSheet'):
                view.attrib.pop(key, None)
    for item in [item for item in root.iter(f'{SPACE}definedNames') if not len(item)]:
        packages.remove(item)
    if dead:
        package.put(WORKBOOK, root)
    return names


def drop_looks(package):
    from openpyxl import Workbook
    package.files[STYLES] = packages.template(Workbook())[STYLES]
    for name in package.named(SHEETS):
        root = package.tree(name)
        for item in root.iter(f'{SPACE}c', f'{SPACE}row', f'{SPACE}col', f'{SPACE}cfRule'):
            for key in ('s', 'style', 'customFormat', 'dxfId'):
                item.attrib.pop(key, None)
        package.put(name, root)


def one_text(item):
    texts = item.findall(f'{SPACE}t')
    for extra in [child for child in item if child.tag != f'{SPACE}r' and child not in texts[:1]] + (texts[:1] if item.find(f'{SPACE}r') is not None else []):
        item.remove(extra)
    for part in item.iter(f'{SPACE}t'):
        for child in list(part):
            part.remove(child)


def check_cells(package):
    root = package.tree(STRINGS)
    known = 0 if root is None else sum(1 for item in root if item.tag == f'{SPACE}si')
    if root is not None:
        for item in [item for item in root if item.tag != f'{SPACE}si']:
            root.remove(item)
        for item in root if not package.intact(STRINGS) else ():
            one_text(item)
        for key in ('count', 'uniqueCount'):
            root.attrib.pop(key, None)
        package.put(STRINGS, root)
    lost = rows = gone = 0
    for name in package.named(SHEETS):
        root = package.tree(name)
        cells, removed = (0, 0) if package.intact(name) else drop_garbage(root)
        lost, gone = lost + cells + drop_wrong_values(root, known), gone + removed
        rows += sum(1 for row in root.iter(f'{SPACE}row') if len(row))
        package.put(name, root)
    return rows, lost, gone


def column_of(place):
    number = 0
    for letter in place:
        number = number * 26 + ord(letter) - 64
    return number


def is_number(text):
    try:
        return isfinite(float(text))
    except ValueError:
        return False


def fits(cell, known):
    value, kind = cell.find(f'{SPACE}v'), cell.get('t', 'n')
    if value is None or kind in ('str', 'e', 'd', 'inlineStr'):
        return True
    if kind not in ('s', 'b', 'n') or len(cell.findall(f'{SPACE}v')) > 1:
        return False
    text = value.text or ''
    return text.isascii() and (text.isdigit() and int(text) < known if kind == 's' else text in ('0', '1') if kind == 'b' else is_number(text))


def in_order(rows):
    ends, last, before = [], [], {}
    for index, (_row, number) in enumerate(rows):
        place = bisect_left(ends, number)
        ends[place:place + 1], last[place:place + 1] = [number], [index]
        before[index] = last[place - 1] if place else None
    kept, index = set(), last[-1] if last else None
    while index is not None:
        kept.add(index)
        index = before[index]
    return kept


def tidy_attributes(item, allowed):
    for key in [key for key, value in item.attrib.items() if key not in allowed or key != 'r' and not re.fullmatch(allowed[key], value)]:
        del item.attrib[key]


def drop_garbage(root):
    if root.find(f'{SPACE}sheetData') is None:
        before = [index for index, item in enumerate(root) if item.tag in {f'{SPACE}{name}' for name in ('sheetPr', 'dimension', 'sheetViews', 'sheetFormatPr', 'cols')}]
        root.insert(max(before, default=-1) + 1, etree.Element(f'{SPACE}sheetData'))
    for data in root.iter(f'{SPACE}sheetData'):
        for item in [item for item in data if item.tag != f'{SPACE}row']:
            data.remove(item)
    rows = list(root.iter(f'{SPACE}row'))
    numbered = [(row, int(row.get('r'))) for row in rows if re.fullmatch(r'[1-9][0-9]{0,6}', row.get('r') or '') and int(row.get('r')) <= MAX_ROW]
    kept = in_order(numbered)
    fine = {row: number for index, (row, number) in enumerate(numbered) if index in kept} if numbered else {row: number for number, row in enumerate(rows, 1)}
    gone, lost = sum(row not in fine and len(row) > 0 for row in rows), 0
    for row in rows:
        if row not in fine:
            packages.remove(row)
            continue
        tidy_attributes(row, ROW_MARKS)
        column = 0
        for cell in list(row):
            place = PLACE.fullmatch(cell.get('r') or '')
            spot = column_of(place[1]) if place and int(place[2]) == fine[row] else column + 1 if not numbered and cell.get('r') is None else 0
            if cell.tag != f'{SPACE}c' or not column < spot <= MAX_COLUMN:
                lost += cell.tag == f'{SPACE}c' and len(cell) > 0
                row.remove(cell)
                continue
            column = spot
            tidy_attributes(cell, CELL_MARKS)
    return lost, gone


def drop_wrong_values(root, known):
    lost = 0
    for cell in root.iter(f'{SPACE}c'):
        if not fits(cell, known):
            for child in list(cell):
                cell.remove(child)
            cell.attrib.pop('t', None)
            lost += 1
    return lost


def first_unsure(package, name, data):
    edge = packages.unsure_edge(package, name, len(data))
    if edge is None:
        return 0
    found = re.findall(rb'<row[^>]*?\br="(\d{1,7})"', data[:edge])
    return int(found[-1]) if found else 1


def only_cells(package, name):
    root = package.tree(name)
    for item in [item for item in root if item.tag not in (f'{SPACE}sheetData', f'{SPACE}sheetFormatPr')]:
        root.remove(item)
    package.put(name, root)


def repair_sheets(parts, target, notes, bare=False):
    package = packages.load(parts, MAIN)
    sheets = package.named(SHEETS)
    for name in sheets if bare else ():
        only_cells(package, name)
    if not sheets:
        return False
    package.files.pop('xl/calcChain.xml', None)
    unfinished = [name for name in sheets if package.states.get(name) not in (WHOLE, DOUBTFUL) or package.mends[name].tail]
    parts_by_name = {name.lstrip('/'): name for name in parts.parts}
    unsure = [found for name in sheets if (found := first_unsure(package, name, parts.read(parts_by_name[name])))]
    for name in sheets:
        cut_tail(package, name, 'c', 'row')
    cut_tail(package, STRINGS, 'si', 'sst')
    known = {name for name in package.known if re.fullmatch(SHEETS, name)}
    named = usable_workbook(package)
    if not named:
        new_workbook(package)
        notes.add('note_repair_sheet_names')
    links = package.tree(LINKS)
    linked = {packages.target_of(LINKS, link) for link in links}
    if STYLES not in package.files:
        drop_looks(package)
        notes.add('note_repair_look')
    for kind, name in (('styles', STYLES), ('sharedStrings', STRINGS)):
        if name in package.files and name not in linked:
            packages.add_link(links, kind, name.removeprefix('xl/'))
    package.put(LINKS, links)
    packages.drop_dead_links(package)
    names = drop_sheets(package)
    pictures = 0
    for name in [*sheets, *package.named(r'xl/drawings/drawing\d*\.xml')]:
        root, dead = packages.dead_references(package, name)
        for item in dead:
            anchor = packages.around(item, 'twoCellAnchor', 'oneCellAnchor', 'absoluteAnchor')
            pictures += etree.QName(item).localname in ('blip', 'drawing')
            packages.remove(item if anchor is None else anchor)
        for item in [item for item in root.iter(f'{SPACE}tableParts') if not len(item)]:
            packages.remove(item)
        if dead:
            package.put(name, root)
    rows, texts, gone = check_cells(package)
    if not rows and unfinished:
        return False
    packages.write_root_links(package, WORKBOOK)
    packages.write_types(package)
    packages.write(package, target)
    notes.add('note_repair_rows', rows)
    if unfinished:
        notes.add('note_repair_sheet_cut', len(unfinished))
    if names:
        notes.add('note_repair_sheets_lost', len(names), names=', '.join(names[:10]))
    elif not named:
        notes.add('note_repair_sheets_lost', len(known - set(sheets)), names='?')
    notes.add('note_repair_rows_unsure', min(unsure, default=0))
    notes.add('note_repair_rows_lost', gone)
    if STRINGS in package.mends and (package.states[STRINGS] == DOUBTFUL or package.mends[STRINGS].first is not None):
        notes.add('note_repair_text_unsure')
    notes.add('note_repair_cells_lost', texts)
    notes.add('note_repair_pictures_lost', pictures)
    return True
