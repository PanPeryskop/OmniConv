import math
import re

from lxml import etree

from ...utils.exceptions import CodedError
from ...utils.xml_lock import one_at_a_time
from ..translation.package import Package

SPREADSHEET = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
DRAWN = '{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}'
BOOK_KIND = 'sheet.main+xml'
SHEET_KIND, DRAWING_KIND = 'spreadsheetml.worksheet+xml', 'drawing'
A4 = '9'
MARGINS = {'left': '0.4', 'right': '0.4', 'top': '0.5', 'bottom': '0.5', 'header': '0.3', 'footer': '0.3'}
PORTRAIT, LANDSCAPE = 537, 784
SMALLEST_SCALE = 0.55
CHARACTER, CELL_EDGE, PIXEL = 7, 5, 0.75
DEFAULT_WIDTH = 9.14
DEFAULT_COLUMN = 609_600
AFTER_SETUP = ('headerFooter', 'rowBreaks', 'colBreaks', 'customProperties', 'cellWatches', 'ignoredErrors', 'smartTags', 'drawing', 'legacyDrawing', 'legacyDrawingHF', 'drawingHF', 'picture', 'oleObjects', 'controls', 'webPublishItems', 'tableParts', 'extLst')
PLACE = re.compile(r'([A-Z]+)\d+$')


def tag(name):
    return f'{{{SPREADSHEET}}}{name}'


def column_number(letters):
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def used_columns(root):
    dimension = root.find(tag('dimension'))
    found = PLACE.search(dimension.get('ref', '') if dimension is not None else '')
    if found and column_number(found[1]) < 16000 and dimension.get('ref') != 'A1':
        return column_number(found[1])
    return max((column_number(match[1]) for match in (PLACE.match(cell.get('r', '')) for cell in root.iter(tag('c'))) if match), default=0)


def drawn_columns(package, name):
    ends = [0]
    for kind, target in package.links(name).values():
        if kind == DRAWING_KIND and package.has(target):
            root = package.root(target)
            ends += [int(place.findtext(f'{DRAWN}col') or 0) + 1 for place in root.iter(f'{DRAWN}to')]
            for anchor in root.iter(f'{DRAWN}oneCellAnchor'):
                size = anchor.find(f'{DRAWN}ext')
                ends.append(int(anchor.findtext(f'{DRAWN}from/{DRAWN}col') or 0) + math.ceil(int(size.get('cx') if size is not None else 0) / DEFAULT_COLUMN))
    return max(ends)


def width_of(root, columns):
    default = root.find(tag('sheetFormatPr'))
    usual = float(default.get('defaultColWidth') or DEFAULT_WIDTH) if default is not None else DEFAULT_WIDTH
    widths = {}
    for column in root.iter(tag('col')):
        size = 0 if column.get('hidden') in ('1', 'true') else float(column.get('width') or usual)
        for number in range(int(column.get('min')), min(int(column.get('max')), columns) + 1):
            widths[number] = size
    return sum((widths.get(number, usual) * CHARACTER + CELL_EDGE * bool(widths.get(number, usual))) * PIXEL for number in range(1, columns + 1))


def chosen_by_author(root):
    setup, sheet = root.find(tag('pageSetup')), root.find(f'{tag("sheetPr")}/{tag("pageSetUpPr")}')
    scaled = setup is not None and setup.get('scale', '100') != '100'
    fitted = sheet is not None and sheet.get('fitToPage') in ('1', 'true')
    return scaled or fitted or any(root.find(tag(name)) is not None for name in ('rowBreaks', 'colBreaks'))


def insert(root, node):
    after = [child for child in root if isinstance(child.tag, str) and etree.QName(child).localname in AFTER_SETUP]
    if after:
        after[0].addprevious(node)
    else:
        root.append(node)


def arrange(root, columns):
    width = width_of(root, columns)
    if not columns or chosen_by_author(root):
        return False
    setup = root.find(tag('pageSetup'))
    if setup is None:
        setup = etree.Element(tag('pageSetup'))
        insert(root, setup)
        if root.find(tag('pageMargins')) is None:
            setup.addprevious(etree.Element(tag('pageMargins'), MARGINS))
    setup.set('paperSize', setup.get('paperSize') or A4)
    wide = width > PORTRAIT * 1.1
    if setup.get('orientation', 'default') == 'default' or wide:
        setup.set('orientation', 'landscape' if wide else 'portrait')
    room = LANDSCAPE if wide else PORTRAIT
    setup.set('fitToWidth', str(max(1, math.ceil(width * SMALLEST_SCALE / room))))
    setup.set('fitToHeight', '0')
    sheet = root.find(tag('sheetPr'))
    if sheet is None:
        sheet = etree.Element(tag('sheetPr'))
        root.insert(0, sheet)
    fit = sheet.find(tag('pageSetUpPr'))
    if fit is None:
        fit = etree.SubElement(sheet, tag('pageSetUpPr'))
    fit.set('fitToPage', '1')
    return True


@one_at_a_time
def prepare(path, target):
    with Package(path) as package:
        for name in package.parts(SHEET_KIND):
            root = package.root(name)
            if etree.QName(root).namespace != SPREADSHEET:
                continue
            try:
                changed = arrange(root, max(used_columns(root), drawn_columns(package, name)))
            except (ValueError, TypeError, CodedError):
                continue
            if changed:
                package.change(name, root)
        package.write(target)
        return sum(sheet.get('state', 'visible') != 'visible' for sheet in package.root(package.parts(BOOK_KIND)[0]).iter(tag('sheet'))) if package.parts(BOOK_KIND) else 0


def paper_scale(rect):
    import pymupdf
    longer, shorter = max(rect.width, rect.height), min(rect.width, rect.height)
    for name in ('a4', 'letter', 'legal', 'a3'):
        paper = pymupdf.paper_rect(name)
        if abs(longer / shorter - paper.height / paper.width) < 0.004:
            return paper.height / longer
    return 1


def real_paper(path):
    import pymupdf
    with pymupdf.open(path) as doc:
        scales = [paper_scale(page.rect) for page in doc]
        if all(abs(scale - 1) < 0.01 for scale in scales):
            return
        for page, scale in zip(doc, scales):
            links = page.get_links()
            for link in links:
                page.delete_link(link)
            start, end = doc.get_new_xref(), doc.get_new_xref()
            for xref, content in ((start, f'q {scale:.6f} 0 0 {scale:.6f} 0 0 cm\n'), (end, '\nQ')):
                doc.update_object(xref, '<<>>')
                doc.update_stream(xref, content.encode())
            doc.xref_set_key(page.xref, 'Contents', f'[{" ".join(f"{xref} 0 R" for xref in (start, *page.get_contents(), end))}]')
            page.set_mediabox(pymupdf.Rect(0, 0, page.rect.width * scale, page.rect.height * scale))
            for link in links:
                link['from'] = link['from'] * scale
                page.insert_link(link)
        doc.saveIncr()
