import re

from lxml import etree

from ...utils.exceptions import CodedError
from ..translation.package import local
from .core import MAX_PHRASES, short
from .formulas import Removed, split
from .office_common import clear_custom, forget_titles, look_custom, small_parts
from .office_file import R, TOP, named, remove_node
from .sheet_cells import FORMULA_RE, VALUE_RE, Sheet, Strings, attribute, column_name, plain, string_text

MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
CHART = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'
SHOWN_VALUES = 12
LONG_NUMBER_RE = re.compile(rb'<(?:\w+:)?v>(\d{9,26})</')
CELL_MARKS_RE = re.compile(rb'\s(?:cm|vm)\s*=\s*"[^"]*"')
SECRET_KEYS = ('connection', 'command', 'serverCommand', 'sourceFile', 'odcFile', 'url', 'post', 'description', 'localConnection', 'editPage')
RULES = ('dataValidation', 'cfRule', 'sparkline', 'hyperlink', 'protectedRange', 'inputCells')


class Workbook:
    def __init__(self, book):
        self.book = book
        self.main = next((target for _key, target in book.linked(TOP, 'officeDocument')), None)
        self.root = book.tree(self.main)
        targets = dict(book.linked(self.main, 'worksheet', 'chartsheet', 'dialogsheet', 'macrosheet', 'xlMacrosheet', 'xlIntlMacrosheet'))
        self.sheets = [(node, node.get('name'), node.get('state', 'visible'), targets.get(node.get(f'{R}id'))) for node in self.root.iter(f'{MAIN}sheet', '{*}sheet') if local(node.getparent()) == 'sheets']
        self.string_part = next((target for _key, target in book.linked(self.main, 'sharedStrings')), None)
        self.found_strings = None

    @property
    def strings(self):
        if self.found_strings is None:
            self.found_strings = Strings(self.book.data(self.string_part)) if self.string_part else Strings(b'')
        return self.found_strings

    def hidden(self):
        return [sheet for sheet in self.sheets if sheet[2] != 'visible']

    def visible(self):
        return [sheet for sheet in self.sheets if sheet[2] == 'visible']

    def open(self, part):
        return Sheet(self.book.data(part))

    def value(self, cell):
        kind, inside = attribute(cell[2], b't'), cell[3]
        if not inside:
            return ''
        if kind == 'inlineStr':
            return string_text(inside)
        value = VALUE_RE.search(inside)
        if not value:
            return ''
        return self.strings.text(int(value[2])) if kind == 's' and value[2].strip().isdigit() else plain(value[2])

    def headers(self, part):
        found = {}
        for _key, table in self.book.linked(part, 'table'):
            root = self.book.tree(table)
            if root.get('headerRowCount', '1') != '0':
                (left, top), (right, _bottom) = (split(cell) for cell in (root.get('ref').split(':') * 2)[:2])
                found.setdefault(top, set()).update(range(left, right + 1))
        return found

    def names(self):
        return [(node, node.get('name'), node.text or '') for node in named(self.root, 'definedName')]


def readable(value):
    if not re.fullmatch(r'-?\d+\.\d{12,}', value):
        return value
    return f'{float(value):.12g}'


def is_hidden(match):
    return (attribute(match[2], b'hidden') or '').lower() in ('1', 'true')


def spans_of(numbers, name=str):
    groups = []
    for number in sorted(numbers):
        if groups and number == groups[-1][1] + 1:
            groups[-1][1] = number
        else:
            groups.append([number, number])
    texts = [name(low) if low == high else f'{name(low)}–{name(high)}' for low, high in groups]
    return ', '.join(texts[:6]) + (' …' if len(texts) > 6 else '')


def look_sheet(books, name, state, part, found, texts):
    sheet = books.open(part)
    texts.extend(match[1].decode() for match in LONG_NUMBER_RE.finditer(sheet.body, sheet.begin, sheet.end or 0))
    columns, headers = sheet.hidden_columns(), books.headers(part)
    values, count, rows, filled = [], 0, [], set()
    known = found.phrases.get('hidden_sheets' if state != 'visible' else 'hidden_cells', ())
    for number, row in sheet.rows():
        shut = is_hidden(row)
        if state == 'visible' and not shut and not columns:
            continue
        for column, cell in sheet.cells(row[3]):
            if state == 'visible' and not shut and column not in columns or column in headers.get(number, ()) and state == 'visible':
                continue
            if not cell[3] or b'<' not in cell[3]:
                continue
            count += 1
            if shut:
                if not rows or rows[-1] != number:
                    rows.append(number)
            else:
                filled.add(column)
            if len(values) < MAX_PHRASES and len(known) < MAX_PHRASES:
                values.append(books.value(cell))
    values = [value for value in values if value]
    if state != 'visible':
        found.add('hidden_sheets', ', '.join(map(readable, values[:SHOWN_VALUES])), secret=False, sheet=name, label='very_hidden' if state == 'veryHidden' else None, cells=count)
    elif count:
        place = {'rows': spans_of(rows)} if rows else {}
        if filled:
            place['columns'] = spans_of(filled, column_name)
        found.add('hidden_cells', ', '.join(map(readable, values[:SHOWN_VALUES])), secret=False, sheet=name, label='filtered' if rows and sheet.tree.find('{*}autoFilter') is not None else None, cells=count, **place)
    for value in values:
        if not value.replace('.', '').isdigit() or len(value) > 6:
            found.remember('hidden_sheets' if state != 'visible' else 'hidden_cells', value)


def look_comments(books, found):
    book = books.book
    people = {node.get('id'): node.get('displayName') or '' for _key, part in book.linked(books.main, 'person') for node in named(book.tree(part), 'person')}
    for _node, name, _state, part in books.sheets:
        if not part:
            continue
        threaded = set()
        for _key, talk in book.linked(part, 'threadedComment'):
            for node in named(book.tree(talk), 'threadedComment'):
                threaded.add(node.get('ref'))
                text = ''.join(''.join(child.itertext()) for child in node if local(child) == 'text')
                found.add('comments', text, author=short(people.get(node.get('personId')), 80), sheet=name, cell=node.get('ref'))
        for _key, talk in book.linked(part, 'comments'):
            root = book.tree(talk)
            authors = [node.text or '' for node in named(root, 'author')]
            for node in named(root, 'comment'):
                if node.get('ref') in threaded:
                    continue
                number = int(node.get('authorId') or 0)
                author = authors[number] if number < len(authors) else ''
                found.add('comments', ''.join(child.text or '' for child in named(node, 't')), author=short(author, 80), sheet=name, cell=node.get('ref'))
                found.remember('comments', author)
    for name in people.values():
        if 'comments' in found.kinds:
            found.remember('comments', name)
        elif name:
            found.add('metadata', name, label='people')


def caches(books):
    for key, part in books.book.linked(books.main, 'pivotCacheDefinition'):
        records = next((target for _key, target in books.book.linked(part, 'pivotCacheRecords')), None)
        yield key, part, records


def look_pivot(books, found):
    for _key, part, records in caches(books):
        if not records:
            continue
        root = books.book.tree(part)
        source = next(iter(named(root, 'worksheetSource')), None)
        fields = [node.get('name') or '' for node in named(root, 'cacheField')]
        found.add('pivot', ', '.join(fields), secret=False, rows=root.get('recordCount'), sheet=source.get('sheet') if source is not None else None)


def link_targets(books):
    for key, part in books.book.linked(books.main, 'externalLink'):
        yield key, part, next((target for _key, _kind, target, outside, _node in books.book.relations(part) if outside), '')


def connections_of(books):
    return next((target for _key, target in books.book.linked(books.main, 'connections')), None)


def look_refreshers(books, found):
    known = {item['quote'] for item in found.kinds.get('metadata', {'items': ()})['items']}
    for _key, part, _records in caches(books):
        name = books.book.tree(part).get('refreshedBy')
        if name and name not in known:
            known.add(name)
            found.add('metadata', name, label='last_author')


def chart_texts(book):
    return [node.text or '' for part in small_parts(book) if '/charts/' in part.lower() and not part.endswith('.rels') for node in book.tree(part).iter(f'{CHART}v')]


def look_links(books, found):
    for _key, _part, target in link_targets(books):
        found.add('links', target, label='workbook')
    part = connections_of(books)
    for node in named(books.book.tree(part), 'connection') if part else ():
        secrets = [value for child in node.iter() if isinstance(child.tag, str) for key, value in child.attrib.items() if key in SECRET_KEYS and value.strip(' -')]
        if secrets:
            found.add('links', secrets[0], label='connection', name=node.get('name'))
            for text in secrets:
                found.remember('links', text)


def count_used(books, removed, found, kind):
    if kind not in found.kinds:
        return
    used = sum(removed.touches(text, '') for _node, _name, text in books.names() if '_FilterDatabase' not in (_name or '')) if removed.sheets else 0
    for _node, name, _state, part in books.visible():
        if not part:
            continue
        sheet, area = books.open(part), removed.areas.get(name.lower(), ((), ()))
        for number, row in sheet.rows():
            if not row[3] or b'<f' not in row[3] and b':f' not in row[3]:
                continue
            for column, cell in sheet.cells(row[3]):
                match = FORMULA_RE.search(cell[3] or b'')
                if match and match[3] and column not in area[1] and number not in area[0] and removed.touches(plain(match[3]), name):
                    used += 1
    if used:
        found.tell(kind, warning='used_in_formulas', used=used)


def count_charts(books, removed, found, kind):
    if kind not in found.kinds:
        return
    book = books.book
    drawings = [target for _node, _name, _state, part in books.visible() if part for _key, target in book.linked(part, 'drawing')]
    shown = {target for drawing in drawings for _key, target in book.linked(drawing, 'chart')}
    used = sum(any(removed.touches(node.text or '', '') for node in book.tree(part).iter(f'{CHART}f')) for part in shown)
    if used:
        found.tell(kind, charts=used)


def hidden_areas(books):
    areas = {}
    for _node, name, _state, part in books.visible():
        if part and part in books.book.streamed:
            sheet = books.open(part)
            columns, rows = sorted(sheet.hidden_columns()), [number for number, row in sheet.rows() if is_hidden(row)]
            if columns or rows:
                areas[name.lower()] = rows, columns
    return areas


def look_excel(book, found):
    books, texts = Workbook(book), []
    for _node, name, state, part in books.sheets:
        if part and part in book.streamed:
            look_sheet(books, name, state, part, found, texts)
        elif state != 'visible':
            found.add('hidden_sheets', secret=False, sheet=name)
    order = [name for _node, name, _state, _part in books.sheets]
    gone = Removed([name for _node, name, _state, _part in books.hidden()], order)
    count_used(books, gone, found, 'hidden_sheets')
    count_charts(books, gone, found, 'hidden_sheets')
    if 'hidden_cells' in found.kinds:
        areas = Removed(areas=hidden_areas(books))
        count_used(books, areas, found, 'hidden_cells')
        count_charts(books, areas, found, 'hidden_cells')
    look_comments(books, found)
    look_pivot(books, found)
    look_refreshers(books, found)
    look_links(books, found)
    look_custom(book, books.main, found)
    texts.extend(chart_texts(book))
    objects = [part for _node, _name, _state, part in books.sheets if part and book.linked(part, 'oleObject', 'package')]
    if objects:
        found.skip('unseen_objects', len(objects))
    if len(books.strings.items) <= 200000:
        texts.extend(books.strings.text(number) for number in range(len(books.strings.items)))
    else:
        texts.append(plain(re.sub(rb'<[^>]+>', b'\n', books.strings.data)))
    return texts


class Cleaner:
    def __init__(self, books, chosen):
        self.books, self.book, self.chosen = books, books.book, chosen
        self.gone = books.hidden() if 'hidden_sheets' in chosen else []
        self.areas = hidden_areas(books) if 'hidden_cells' in chosen else {}
        order = [name for _node, name, _state, _part in books.sheets]
        base = Removed([name for _node, name, _state, _part in self.gone], order, self.areas, outside='links' in chosen)
        self.lost_names = [(node, name) for node, name, text in books.names() if '_FilterDatabase' not in (name or '') and base.touches(text, '')]
        self.dropped = [(node, name) for node, name in self.lost_names if Removed([sheet[1] for sheet in self.gone], order, outside='links' in chosen).touches(node.text or '', '')]
        self.removed = Removed([name for _node, name, _state, _part in self.gone], order, self.areas, [name for _node, name in self.lost_names], 'links' in chosen)

    def run(self):
        if self.gone or self.areas or 'links' in self.chosen:
            self.clear_cells()
            self.drop_names()
            if self.gone:
                self.clear_charts()
                self.drop_sheets()
            self.book.unlink(self.books.main, lambda _key, kind, _target: kind == 'calcChain')

    def frozen_groups(self, sheet, name, area, headers):
        groups = set()
        for number, row in sheet.rows():
            if not row[3] or b'shared' not in row[3]:
                continue
            for column, cell in sheet.cells(row[3]):
                match = FORMULA_RE.search(cell[3] or b'')
                if not match or attribute(match[2], b't') != 'shared' or not match[3]:
                    continue
                ends = [split(end) for end in ((attribute(match[2], b'ref') or 'A1').split(':') * 2)[:2]]
                size = ends[1][1] - ends[0][1], ends[1][0] - ends[0][0]
                if self.emptied(number, column, area, headers) or self.removed.touches(plain(match[3]), name, size):
                    groups.add(attribute(match[2], b'si'))
        return groups

    @staticmethod
    def emptied(number, column, area, headers):
        return bool(area) and (number in area[0] or column in area[1]) and column not in headers.get(number, ())

    def clear_cells(self):
        used = set()
        for _node, name, _state, part in self.books.sheets:
            if not part or part not in self.book.streamed or any(part == sheet[3] for sheet in self.gone):
                continue
            sheet, headers = self.books.open(part), self.books.headers(part)
            area = self.areas.get(name.lower())
            area = (set(area[0]), set(area[1])) if area else None
            groups = self.frozen_groups(sheet, name, area, headers)

            def cell_of(number, column, cell, area=area, headers=headers, groups=groups, name=name):
                if self.emptied(number, column, area, headers):
                    marks = b''.join(b' %s="%s"' % (key, value.encode()) for key in (b'r', b's') if (value := attribute(cell[2], key)))
                    return b'<' + cell[1] + marks + b'/>'
                match = FORMULA_RE.search(cell[3]) if cell[3] else None
                if match and (attribute(match[2], b'si') in groups if attribute(match[2], b't') == 'shared' else match[3] and self.removed.touches(plain(match[3]), name)):
                    if not VALUE_RE.search(cell[3]) and attribute(cell[2], b't') != 'str':
                        raise CodedError('err_check_formulas', 'A formula has no saved result')
                    kept = cell[3][:match.start()] + cell[3][match.end():]
                    return b'<' + cell[1] + CELL_MARKS_RE.sub(b'', cell[2] or b'') + b'>' + kept + b'</' + cell[1] + b'>'
                if attribute(cell[2], b't') == 's' and cell[3] and (value := VALUE_RE.search(cell[3])):
                    used.add(int(value[2]))
                return None

            self.rebuild(sheet, cell_of)
            self.clear_rules(sheet.tree)
            self.book.put(part, sheet.rebuilt())
        strings = self.books.strings
        unused = set(range(len(strings.items))) - used
        if (self.gone or self.areas) and self.books.string_part and unused:
            self.book.put(self.books.string_part, strings.without(unused))

    @staticmethod
    def rebuild(sheet, cell_of):
        pieces, at = [], sheet.begin
        for number, row in sheet.rows():
            inside, start = row[3], row.start(3)
            for column, cell in sheet.cells(inside):
                new = cell_of(number, column, cell)
                if new is not None:
                    pieces += [sheet.body[at:start + cell.start()], new]
                    at = start + cell.end()
        pieces.append(sheet.body[at:sheet.end])
        sheet.pieces = pieces

    def clear_rules(self, tree):
        for node in list(tree.iter()):
            if not isinstance(node.tag, str):
                continue
            text = node.get('location') if local(node) == 'hyperlink' else node.text if local(node) in ('formula1', 'formula2', 'formula', 'f') else None
            if not text or not self.removed.sheets and not self.removed.outside:
                continue
            if not (any(words.search(text) for _name, words in self.removed.sheets) or any(name.lower() in text.lower() for _node, name in self.dropped)):
                continue
            while node is not None and local(node) not in RULES:
                node = node.getparent()
            holder = node.getparent() if node is not None else None
            if holder is not None:
                remove_node(node)
                if not len(holder):
                    remove_node(holder)
                elif holder.get('count'):
                    holder.set('count', str(len(holder)))

    def drop_names(self):
        for node, _name in self.dropped:
            holder = node.getparent()
            remove_node(node)
            if not len(holder):
                remove_node(holder)
        self.book.touch(self.books.main)

    def clear_charts(self):
        def lost(text):
            return any(words.search(text or '') for _name, words in self.removed.sheets)

        for part in small_parts(self.book):
            low = part.lower()
            if '/charts/' in low and not low.endswith('.rels'):
                for node in named(self.book.tree(part), 'numRef', 'strRef', 'multiLvlStrRef'):
                    if lost(node.findtext(f'{CHART}f')):
                        make_literal(node)
                        self.book.touch(part)
                for node in named(self.book.tree(part), 'ext'):
                    if any(lost(child.text) for child in node.iter() if isinstance(child.tag, str)):
                        remove_node(node)
                        self.book.touch(part)
            elif '/drawings/' in low and low.endswith('.xml'):
                for node in self.book.tree(part).iter():
                    if isinstance(node.tag, str) and lost(node.get('textlink')):
                        node.set('textlink', '')
                        self.book.touch(part)

    def drop_sheets(self):
        root, gone = self.books.root, {id(sheet[0]) for sheet in self.gone}
        places, left = {}, 0
        for old, (node, _name, _state, _part) in enumerate(self.books.sheets):
            if id(node) in gone:
                key = node.get(f'{R}id')
                remove_node(node)
                self.book.unlink(self.books.main, lambda one, _kind, _target, key=key: one == key)
            else:
                places[old] = left
                left += 1
        for node in named(root, 'definedName'):
            place = node.get('localSheetId')
            if place and int(place) not in places:
                remove_node(node)
            elif place:
                node.set('localSheetId', str(places[int(place)]))
        for view in named(root, 'workbookView'):
            for key in ('activeTab', 'firstSheet'):
                if view.get(key):
                    view.set(key, str(places.get(int(view.get(key)), 0)))
        for node in named(root, 'customWorkbookViews'):
            remove_node(node)
        names = {sheet[1] for sheet in self.gone}
        for _key, part, _records in caches(self.books):
            tree = self.book.tree(part)
            if any(node.get('sheet') in names for node in named(tree, 'worksheetSource')):
                tree.set('refreshOnLoad', '0')
                tree.set('enableRefresh', '0')
                self.book.touch(part)
        forget_titles(self.book)
        self.book.touch(self.books.main)


def make_literal(node):
    cache = next((child for child in node if local(child) in ('numCache', 'strCache', 'multiLvlStrCache')), None)
    holder = node.getparent()
    if local(holder) == 'tx':
        value = etree.Element(f'{CHART}v')
        value.text = next((child.text for child in cache.iter(f'{CHART}v')), '') if cache is not None else ''
        holder.replace(node, value)
        return
    number = local(node) == 'numRef'
    literal = etree.Element(f'{CHART}{"numLit" if number else "strLit"}')
    source = next(iter(named(cache, 'lvl')), None) if cache is not None and local(cache) == 'multiLvlStrCache' else cache
    for child in list(cache) if cache is not None and source is not cache else ():
        if local(child) == 'ptCount':
            literal.append(child)
    for child in list(source) if source is not None else ():
        if local(child) in ('formatCode', 'ptCount', 'pt'):
            literal.append(child)
    holder.replace(node, literal)


def clear_comments(books):
    book = books.book
    for _node, _name, _state, part in books.sheets:
        if not part or not book.linked(part, 'comments', 'threadedComment'):
            continue
        book.unlink(part, lambda _key, kind, _target: kind in ('comments', 'threadedComment'))
        for key, drawing in book.linked(part, 'vmlDrawing'):
            root = book.tree(drawing)
            for node in named(root, 'ClientData'):
                if node.get('ObjectType') == 'Note':
                    remove_node(node.getparent())
                    book.touch(drawing)
            if not named(root, 'shape'):
                sheet = books.open(part)
                marks = [node for node in named(sheet.tree, 'legacyDrawing') if node.get(f'{R}id') == key]
                for node in marks:
                    remove_node(node)
                if marks:
                    book.put(part, sheet.rebuilt())
                    book.unlink(part, lambda one, _kind, _target, key=key: one == key)
    book.unlink(books.main, lambda _key, kind, _target: kind == 'person')


def clear_pivot(books):
    book = books.book
    for _key, part, records in caches(books):
        if not records:
            continue
        root = book.tree(part)
        key = root.get(f'{R}id')
        book.unlink(part, lambda one, kind, _target, key=key: kind == 'pivotCacheRecords')
        root.attrib.pop(f'{R}id', None)
        root.attrib.pop('recordCount', None)
        root.set('saveData', '0')
        shown = shown_fields(book, part)
        for number, field in enumerate(named(root, 'cacheField')):
            items = next((child for child in field if local(child) == 'sharedItems'), None)
            if items is not None and number not in shown and len(items):
                for child in list(items):
                    items.remove(child)
                items.attrib.pop('count', None)
        book.touch(part)


def shown_fields(book, cache):
    shown = set()
    for part in book.reached():
        if '/pivottables/' not in part.lower() or not any(target == cache for _key, target in book.linked(part, 'pivotCacheDefinition')):
            continue
        for number, field in enumerate(named(book.tree(part), 'pivotField')):
            if field.get('axis') or field.find('{*}items') is not None:
                shown.add(number)
    return shown


def clear_links(books):
    book = books.book
    keys = {key for key, _part, _target in link_targets(books)}
    if keys:
        for node in named(books.root, 'externalReferences'):
            remove_node(node)
        book.touch(books.main)
        book.unlink(books.main, lambda key, _kind, _target: key in keys)
    part = connections_of(books)
    if part:
        for node in book.tree(part).iter():
            for key in SECRET_KEYS if isinstance(node.tag, str) else ():
                if node.get(key):
                    if key in ('connection', 'command', 'url'):
                        node.set(key, '-')
                    else:
                        del node.attrib[key]
            if isinstance(node.tag, str) and local(node) == 'connection':
                node.set('refreshOnLoad', '0')
        book.touch(part)


def clear_excel(book, chosen):
    books = Workbook(book)
    Cleaner(books, chosen).run()
    if 'comments' in chosen:
        clear_comments(books)
    if 'pivot' in chosen:
        clear_pivot(books)
    if 'links' in chosen:
        clear_links(books)
    if 'custom' in chosen:
        clear_custom(book, books.main)
    if 'metadata' in chosen:
        for _key, part, _records in caches(books):
            if book.tree(part).attrib.pop('refreshedBy', None):
                book.touch(part)

