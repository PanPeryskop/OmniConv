import re
from collections import defaultdict

from . import drawing
from .package import Package, local
from .segments import Content, make_segment, translations
from .sheet_text import CODE, SECTION, Frozen, SheetText, Styles, area, q, text_of
from .tagged import Coded, Single, Text, plain, repair

MAIN = ('sheet.main+xml', 'sheet.macroEnabled.main+xml', 'template.main+xml', 'template.macroEnabled.main+xml')
LINK = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
STRINGS = '.sharedStrings+xml'
STYLES = '.styles+xml'
TABLE = '.table+xml'
PIVOT = '.pivotCacheDefinition+xml'
DRAWN = {'drawing', 'chart', 'diagramData', 'diagramDrawing'}
FORMULAS = {'f', 'formula', 'formula1', 'formula2', 'calculatedColumnFormula', 'totalsRowFormula', 'definedName'}
PAGE_LINES = ('oddHeader', 'oddFooter', 'evenHeader', 'evenFooter', 'firstHeader', 'firstFooter')
LONGEST_LINE = 255
WIDTH = 8.43
LINE = 1.36


class Book:
    def __init__(self, package, options):
        self.package, self.comments = package, (options or {}).get('comments', True)
        self.main = package.parts(*MAIN)[0]
        root, links = package.root(self.main), package.links(self.main)
        self.sheets = [
            (links[node.get(LINK)][1], node.get('name', '')) for node in root.iter(q('sheet'))
            if node.get(LINK) in links and links[node.get(LINK)][0] == 'worksheet' and package.has(links[node.get(LINK)][1])
        ]
        names = package.parts(STRINGS)
        self.strings_part = names[0] if names else None
        self.strings = package.root(names[0]) if names else None
        self.items = self.strings.findall(q('si')) if names else []
        self.tables = {name: package.root(name) for name in package.parts(TABLE)}
        self.frozen, self.formulas = self.find_frozen(root), False

    def find_frozen(self, root):
        frozen = Frozen()
        for part in (root, *self.tables.values()):
            for node in part.iter():
                if local(node) in FORMULAS:
                    frozen.add_formula(node.text)
        for table in self.tables.values():
            if table.get('tableType') in ('queryTable', 'xml'):
                for column in table.iter(q('tableColumn')):
                    frozen.add(name_text(column.get('name', '')))
        for name in self.package.parts(PIVOT):
            for node in self.package.root(name).iter(q('cacheField'), q('s')):
                frozen.add(node.get('name') or node.get('v') or '')
        return frozen

    def scan(self, root):
        for node in root.iter():
            name = local(node)
            if name in FORMULAS:
                self.formulas = self.formulas or name == 'f'
                if name == 'formula1' and node.getparent().get('type') == 'list' and (node.text or '').startswith('"'):
                    for value in node.text.strip('"').split(','):
                        self.frozen.add(value)
                else:
                    self.frozen.add_formula(node.text)
            elif name in ('filter', 'customFilter'):
                self.frozen.add(node.get('val') or '')
            elif name == 'cfRule' and node.get('text'):
                self.frozen.add_inside(node.get('text'))

    def drawings(self, sheet, seen):
        waiting = [sheet]
        while waiting:
            for kind, name in self.package.links(waiting.pop()).values():
                if kind in DRAWN and name not in seen and self.package.has(name):
                    seen.add(name)
                    waiting.append(name)
                    yield name

    def notes(self, sheet):
        for kind, name in self.package.links(sheet).values() if self.comments else ():
            if kind in ('comments', 'threadedComment') and self.package.has(name):
                yield name


def name_text(name):
    return re.sub(r'_x([0-9A-Fa-f]{4})_', lambda found: chr(int(found[1], 16)), name)


def comment_texts(root):
    authors = [node.text or '' for node in root.iter(q('author'))]
    found = []
    for node in root.iter():
        if local(node) == 'comment':
            number = int(node.get('authorId', 0))
            if not (number < len(authors) and authors[number].startswith('tc=')) and node.find(q('text')) is not None:
                found.append(SheetText(node.find(q('text'))))
        elif local(node) == 'threadedComment':
            found += [PlainText(child) for child in node if local(child) == 'text']
    return found


class PlainText:
    def __init__(self, node):
        self.node, self.coded = node, Coded([Text(node.text or '')])

    def put(self, text):
        self.node.text = ''.join(value for _kind, value in self.coded.events(text))


class PageLine:
    def __init__(self, node):
        self.node, self.pieces, self.texts = node, SECTION.split(node.text or ''), {}
        for number, piece in enumerate(self.pieces):
            if not number % 2 and piece:
                self.texts[number] = Coded([Single(part) if at % 2 else Text(part) for at, part in enumerate(CODE.split(piece)) if part])

    def put(self, number, text):
        pieces = [*self.pieces]
        pieces[number] = ''.join(value.replace('&', '&&') if kind == 'text' else value for kind, value in self.texts[number].events(text))
        if len(''.join(pieces)) <= LONGEST_LINE:
            self.pieces, self.node.text = pieces, ''.join(pieces)


def linked_shape(node):
    return any(local(owner) == 'sp' and owner.get('textlink') for owner in node.iterancestors())


def index_of(cell):
    value = cell.find(q('v'))
    return int(value.text) if cell.get('t') == 's' and value is not None and (value.text or '').isdigit() else None


def extract(path, options=None):
    segments, left = [], set()

    def add(part, position, coded, kind, place):
        if drawing.lettered(coded):
            segments.append(make_segment(part, position, coded, kind=kind, number=len(segments) + 1, place=place))

    with Package(path) as package:
        book, used, seen = Book(package, options), set(), set()
        for sheet, _title in book.sheets:
            book.scan(package.root(sheet))
        for sheet, title in book.sheets:
            root, inline = package.root(sheet), 0
            for cell in root.iter(q('c')):
                index, holder = index_of(cell), cell.find(q('is'))
                if index is not None and index < len(book.items) and index not in used:
                    used.add(index)
                    if text_of(book.items[index]) in book.frozen:
                        left.add(text_of(book.items[index]).strip().casefold())
                    else:
                        add(book.strings_part, index, SheetText(book.items[index]).coded, 'cell', title)
                elif holder is not None:
                    if text_of(holder) not in book.frozen:
                        add(sheet, inline, SheetText(holder).coded, 'cell', title)
                    inline += 1
            for position, line in enumerate(map(PageLine, root.iter(*map(q, PAGE_LINES)))):
                for number, coded in line.texts.items():
                    add(f'{sheet}:h{position}', number, coded, 'header', title)
            for name in book.notes(sheet):
                for position, note in enumerate(comment_texts(package.root(name))):
                    add(name, position, note.coded, 'comment', title)
            for name in book.drawings(sheet, seen):
                segments += drawing.read(package.root(name), name, len(segments), linked_shape, place=title)
        signed = any('digital-signature' in kind for kind in package.types.values())
        kept = len(left | book.frozen.exact)
    return Content(segments, [note for note in (('note_translate_frozen', kept), ('note_translate_signature', int(signed))) if note[1]])


class Writer:
    def __init__(self, package, options, wanted):
        self.package, self.wanted, self.language = package, wanted, (options or {}).get('target')
        self.book, self.done, self.clashes = Book(package, options), {}, 0
        names = package.parts(STYLES)
        self.styles = Styles(package.root(names[0])) if names else None
        self.styles_part = names[0] if names else None

    def ready(self, part, position, coded):
        segment = self.wanted.get(make_segment(part, position, coded).key)
        return (repair(segment.source, segment.target, segment.kept), segment.marked, segment.literals) if segment else None

    def inline(self, sheet, root):
        for number, cell in enumerate(cell for cell in root.iter(q('c')) if cell.find(q('is')) is not None):
            yield (sheet, number), cell

    def headers(self, sheets):
        found = defaultdict(dict)
        for sheet, (root, inline) in sheets.items():
            names = [name for kind, name in self.package.links(sheet).values() if kind == 'table' and name in self.book.tables]
            cells = {area(cell.get('r'))[:2]: cell for cell in root.iter(q('c')) if area(cell.get('r'))} if names else {}
            for name in names:
                table = self.book.tables[name]
                place = area(table.get('ref'))
                if not place or table.get('headerRowCount', '1') == '0':
                    continue
                for number, column in enumerate(table.iter(q('tableColumn'))):
                    cell = cells.get((place[0], place[1] + number))
                    if cell is not None:
                        key = inline.get(cell) or (self.book.strings_part, index_of(cell))
                        if key[1] is not None:
                            found[name][number] = (column, key)
        return found

    def translate_strings(self):
        book, ready = self.book, {}
        sheets = {}
        for sheet, _title in book.sheets:
            root = self.package.root(sheet)
            sheets[sheet] = (root, {cell: key for key, cell in self.inline(sheet, root)})
        texts = {(book.strings_part, index): item for index, item in enumerate(book.items)}
        texts |= {key: cell.find(q('is')) for _root, inline in sheets.values() for cell, key in inline.items()}
        for key, node in texts.items():
            text = SheetText(node)
            made = self.ready(*key, text.coded)
            if made:
                ready[key] = (text, *made)
        headers = self.headers(sheets)
        self.drop_clashes(headers, ready)
        for key, (text, target, marked, _literals) in ready.items():
            before = text_of(text.node)
            text.put(target)
            self.done[key] = (before, text_of(text.node), marked)
        if any(key[0] == book.strings_part for key in ready):
            self.package.change(book.strings_part, book.strings)
        self.rename_columns(headers)
        for sheet, (root, inline) in sheets.items():
            self.sheet(sheet, root, inline)

    def drop_clashes(self, headers, ready):
        settled = False
        while not settled:
            settled = True
            for name, columns in headers.items():
                names = defaultdict(list)
                for number, column in enumerate(self.book.tables[name].iter(q('tableColumn'))):
                    key = columns[number][1] if number in columns else None
                    title = plain(ready[key][1], ready[key][3]) if key in ready else name_text(column.get('name', ''))
                    names[title.strip().casefold()].append(key)
                for keys in names.values():
                    for key in keys if len(keys) > 1 else ():
                        if ready.pop(key, None):
                            settled = False
                            self.clashes += 1

    def rename_columns(self, headers):
        titles = {before: after for before, after, _marked in self.done.values()}
        for name, table in self.book.tables.items():
            changed = False
            for column, key in headers.get(name, {}).values():
                if key in self.done:
                    column.set('name', self.done[key][1].replace('\n', '_x000a_'))
                    changed = True
            for column in table.iter(q('tableColumn')):
                if column.get('totalsRowLabel') in titles:
                    column.set('totalsRowLabel', titles[column.get('totalsRowLabel')])
                    changed = True
            if changed:
                self.package.change(name, table)

    def sheet(self, name, root, inline):
        self.book.scan(root)
        texts = {}
        for cell in root.iter(q('c')):
            made = self.done.get(inline.get(cell) or (self.book.strings_part, index_of(cell)))
            if made:
                texts[cell] = made
        changed = self.lay_out(root, texts) if texts else False
        changed = changed or any(cell in inline for cell in texts)
        for position, line in enumerate(map(PageLine, list(root.iter(*map(q, PAGE_LINES))))):
            for number, coded in line.texts.items():
                made = self.ready(f'{name}:h{position}', number, coded)
                if made:
                    line.put(number, made[0])
                    changed = True
        if changed:
            self.package.change(name, root)

    def lay_out(self, root, texts):
        if self.styles is None or self.styles.formats is None:
            return False
        widths = Widths(root)
        filled = {(row, column) for cell in root.iter(q('c')) if len(cell) and area(cell.get('r')) for row, column in [area(cell.get('r'))[:2]]}
        changed = False
        for cell, (before, after, marked) in texts.items():
            place = area(cell.get('r'))
            if not place:
                continue
            row, column = place[:2]
            merged = widths.merged.get((row, column))
            width, size, wraps = widths.of(column, merged[3] if merged else column), self.styles.size(cell.get('s')) / 11, self.styles.wraps(cell.get('s'))
            tight = after != before and rows_of(after, size, width) > rows_of(before, size, width)
            wrap = tight and not wraps and not merged and (row, column + 1) in filled and len(before) * size <= width
            if wrap or marked:
                cell.set('s', self.styles.changed(cell.get('s'), wrap, marked))
                changed = True
            if tight and (wrap or wraps):
                line = cell.getparent()
                needed = rows_of(after, size, width) * size * 11 * LINE
                if merged and merged[0] == merged[2] or line.get('customHeight') in ('1', 'true'):
                    if float(line.get('ht', 0)) < needed and (not merged or merged[0] == merged[2]):
                        line.set('ht', f'{min(needed, 409):.2f}')
                        line.set('customHeight', '1')
                elif not merged:
                    line.attrib.pop('ht', None)
                changed = True
        return changed

    def finish(self):
        if self.styles is not None and self.styles.made:
            self.package.change(self.styles_part, self.styles.root)
        if self.book.formulas and self.package.changed:
            root = self.package.root(self.book.main)
            calculation = root.find(q('calcPr'))
            if calculation is None:
                calculation = root.makeelement(q('calcPr'))
                later = next((at for at, node in enumerate(root) if local(node) in AFTER_CALCULATION), len(root))
                root.insert(later, calculation)
            calculation.set('fullCalcOnLoad', '1')
            self.package.change(self.book.main, root)


AFTER_CALCULATION = ('oleSize', 'customWorkbookViews', 'pivotCaches', 'smartTagPr', 'smartTagTypes', 'webPublishing', 'fileRecoveryPr', 'webPublishObjects', 'extLst')


def rows_of(text, size, width):
    return sum(max(1, -(-len(line) * size // max(width, 1))) for line in text.split('\n'))


class Widths:
    def __init__(self, root):
        look = root.find(q('sheetFormatPr'))
        self.usual = float(look.get('defaultColWidth') or WIDTH) if look is not None else WIDTH
        self.columns = [(int(node.get('min', 1)), int(node.get('max', 1)), float(node.get('width') or self.usual)) for node in root.iter(q('col'))]
        self.merged = {area(node.get('ref'))[:2]: area(node.get('ref')) for node in root.iter(q('mergeCell')) if area(node.get('ref'))}

    def of(self, first, last):
        return sum(next((width for start, end, width in self.columns if start <= column <= end), self.usual) for column in range(first, last + 1))


def apply(path, segments, target, options=None):
    wanted, seen = translations(segments), set()
    with Package(path) as package:
        writer = Writer(package, options, wanted)
        writer.translate_strings()
        for sheet, _title in writer.book.sheets:
            for name in writer.book.notes(sheet):
                root, done = package.root(name), False
                for position, note in enumerate(comment_texts(root)):
                    made = writer.ready(name, position, note.coded)
                    if made:
                        note.put(made[0])
                        done = True
                if done:
                    package.change(name, root)
            for name in writer.book.drawings(sheet, seen):
                root = package.root(name)
                if drawing.write(root, name, wanted, writer.language, linked_shape):
                    package.change(name, root)
        writer.finish()
        package.drop_signature()
        package.write(target)
    return [('note_translate_clash', writer.clashes)] if writer.clashes else []
