from ..translation.package import local
from ..translation.word_changes import MARKS, settle
from ..translation.word_parts import q
from .core import short
from .office_common import clear_custom, look_custom
from .office_file import TOP, named, on, remove_node

STORIES = ('header', 'footer', 'footnotes', 'endnotes')
TALK = ('comments', 'commentsExtended', 'commentsIds', 'commentsExtensible')
LABELS = {'ins': 'inserted', 'moveTo': 'moved', 'del': 'deleted', 'moveFrom': 'moved'}
TEXTS = (q('t'), q('delText'), q('tab'), q('br'))
PLAIN_TABLES = ('TableNormal', 'TableGrid', 'Tabela-Siatka', 'Tabellenraster', 'Tablaconcuadrcula', 'Standardowy')
WHITE, UNKNOWN, NEAR_COLOR = (255, 255, 255), 'unknown', 6
KEPT_IN_RUN = ('fldChar', 'instrText', 'footnoteReference', 'endnoteReference', 'commentReference', 'footnoteRef', 'endnoteRef', 'annotationRef', 'sectPr')


def main_of(book):
    return next((target for _key, target in book.linked(TOP, 'officeDocument')), None)


def stories(book):
    main = main_of(book)
    return [main, *(target for _key, target in book.linked(main, *STORIES))]


def text_of(node):
    return ''.join(child.text or '' if child.tag in TEXTS[:2] else ' ' for child in node.iter(*TEXTS))


def paragraph_of(node):
    while node is not None and node.tag != q('p'):
        node = node.getparent()
    return node


def near(node):
    paragraph = paragraph_of(node)
    return short(text_of(paragraph), 90) if paragraph is not None else None


def toggled(holder):
    node = holder.find(q('vanish')) if holder is not None else None
    return None if node is None else on(node.get(q('val')), True)


def paint(node, key):
    value = node.get(q(key)) if node is not None else None
    if value is None:
        return None
    if value.lower() == 'auto':
        return 'auto'
    try:
        return tuple(int(value[at:at + 2], 16) for at in (0, 2, 4)) if len(value) == 6 else UNKNOWN
    except ValueError:
        return UNKNOWN


def shade(holder):
    node = holder.find(q('shd')) if holder is not None else None
    if node is None:
        return None
    if node.get(q('val')) not in ('clear', 'nil', None):
        return UNKNOWN
    fill = paint(node, 'fill')
    return None if fill == 'auto' else fill


def marked(look):
    node = look.find(q('highlight')) if look is not None else None
    if node is not None and node.get(q('val')) not in ('none', None):
        return WHITE if node.get(q('val')) == 'white' else UNKNOWN
    return shade(look)


class Styles:
    def __init__(self, book):
        part = next((target for _key, target in book.linked(main_of(book), 'styles')), None)
        self.known, self.base = {}, None
        for style in book.tree(part).iter(q('style')) if part else ():
            based, look = style.find(q('basedOn')), style.find(q('rPr'))
            name = style.get(q('styleId'))
            self.known[name] = {
                'based': based.get(q('val')) if based is not None else None, 'vanish': toggled(look), 'color': paint(look.find(q('color')) if look is not None else None, 'val'),
                'back': marked(look), 'shade': shade(style.find(q('pPr'))),
            }
            if style.get(q('type')) == 'paragraph' and on(style.get(q('default'))):
                self.base = name

    def of(self, name, key):
        steps = 0
        while name in self.known and steps < 20:
            if self.known[name][key] is not None:
                return self.known[name][key]
            name, steps = self.known[name]['based'], steps + 1
        return None


def style_names(run, styles):
    look, paragraph = run.find(q('rPr')), paragraph_of(run)
    own = look.find(q('rStyle')) if look is not None else None
    given = paragraph.find(f'{q("pPr")}/{q("pStyle")}') if paragraph is not None else None
    return own.get(q('val')) if own is not None else None, given.get(q('val')) if given is not None else styles.base


def first(*values):
    return next((value for value in values if value is not None), None)


def alike(one, two):
    return all(abs(a - b) <= NEAR_COLOR for a, b in zip(one, two))


def background(run, styles, own, given):
    look, paragraph = run.find(q('rPr')), paragraph_of(run)
    near_one = first(marked(look), styles.of(own, 'back'), styles.of(given, 'back'), shade(paragraph.find(q('pPr'))) if paragraph is not None else None, styles.of(given, 'shade'))
    if near_one is not None:
        return near_one
    for holder in run.iterancestors():
        name = local(holder)
        if name in ('txbxContent', 'textbox'):
            return UNKNOWN
        if name == 'tc':
            filled = shade(holder.find(q('tcPr')))
            if filled is not None:
                return filled
        if name == 'tbl':
            props = holder.find(q('tblPr'))
            style = props.find(q('tblStyle')) if props is not None else None
            filled = shade(props)
            if filled is not None:
                return filled
            if style is not None and style.get(q('val')) not in PLAIN_TABLES:
                return UNKNOWN
    return WHITE


def covered_page(root):
    return any(local(node) == 'background' or local(node) == 'anchor' and on(node.get('behindDoc')) or local(node) == 'pict' for node in root.iter() if isinstance(node.tag, str))


def white_runs(root, styles):
    unknown = None
    for run in root.iter(q('r')):
        if not any((child.text or '').strip() for child in run.iter(q('t'))):
            continue
        look = run.find(q('rPr'))
        own, given = style_names(run, styles)
        color = first(paint(look.find(q('color')) if look is not None else None, 'val'), styles.of(own, 'color'), styles.of(given, 'color'))
        if not isinstance(color, tuple):
            continue
        back = background(run, styles, own, given)
        if back == UNKNOWN:
            if alike(color, WHITE):
                yield run, False
            continue
        if alike(color, back):
            unknown = covered_page(root) if unknown is None else unknown
            yield run, not unknown


def hidden_runs(root, styles):
    for run in root.iter(q('r')):
        own, given = style_names(run, styles)
        direct = toggled(run.find(q('rPr')))
        if direct is None:
            direct = bool(styles.of(own, 'vanish') or styles.of(given, 'vanish'))
        if direct and (any(child.text for child in run.iter(q('t'))) or any(local(child) in ('drawing', 'pict', 'object') for child in run)):
            yield run


def unseen_runs(root, styles):
    found = {run: None for run in hidden_runs(root, styles)}
    found.update({run: 'white' for run, sure in white_runs(root, styles) if sure and run not in found})
    return [(run, found[run]) for run in root.iter(q('r')) if run in found]


def look_hidden(book, found):
    styles = Styles(book)
    for part in stories(book):
        last, text = None, []
        for run, label in unseen_runs(book.tree(part), styles):
            spot = paragraph_of(run), label
            if text and spot != last:
                found.add('hidden_text', ''.join(text), label=last[1])
                text = []
            last = spot
            text.append(text_of(run) or '▢')
        if text:
            found.add('hidden_text', ''.join(text), label=last[1])
        unsure = sum(not sure for _run, sure in white_runs(book.tree(part), styles))
        if unsure:
            found.skip('unseen_white', unsure)


def clear_hidden(book):
    styles = Styles(book)
    for part in stories(book):
        for run, _label in unseen_runs(book.tree(part), styles):
            if any(local(child) in KEPT_IN_RUN for child in run):
                for child in list(run):
                    if local(child) in ('t', 'drawing', 'pict', 'object'):
                        run.remove(child)
            else:
                remove_node(run)
            book.touch(part)


def look_changes(book, found):
    formats = 0
    for part in stories(book):
        last = None
        for node in book.tree(part).iter(*(q(name) for name in MARKS)):
            name = local(node)
            label, text, author = LABELS.get(name), text_of(node), short(node.get(q('author')), 80)
            if author:
                found.remember('changes', author)
            if not label or not text.strip():
                formats += 1
                continue
            paragraph = paragraph_of(node)
            if last and last[:3] == (paragraph, name, author) and node.getprevious() is last[3]:
                item = found.kinds['changes']['items'][-1]
                item['quote'] = short(f'{item["quote"]}{text}')
                last = (paragraph, name, author, node)
                continue
            found.add('changes', text, label=label, author=author, secret=name in ('del', 'moveFrom'), near=near(node))
            last = (paragraph, name, author, node)
    if formats:
        found.add('changes', label='formats', count=formats, number=formats, secret=False)


def comment_parts(book):
    main = main_of(book)
    return [target for _key, target in book.linked(main, 'comments')]


def look_comments(book, found):
    spots = {}
    for part in stories(book):
        for node in book.tree(part).iter(q('commentRangeStart'), q('commentReference')):
            spots.setdefault(node.get(q('id')), near(node))
    for part in comment_parts(book):
        for node in book.tree(part).iter(q('comment')):
            author = short(node.get(q('author')), 80)
            found.add('comments', ' '.join(text_of(paragraph) for paragraph in node.iter(q('p'))), author=author, near=spots.get(node.get(q('id'))))
            found.remember('comments', author)


def clear_comments(book):
    for part in stories(book):
        root = book.tree(part)
        for node in list(root.iter(q('commentRangeStart'), q('commentRangeEnd'), q('commentReference'))):
            run = node.getparent()
            remove_node(node)
            if run.tag == q('r') and all(local(child) == 'rPr' for child in run):
                remove_node(run)
            book.touch(part)
    book.unlink(main_of(book), lambda _key, kind, _target: kind in TALK)


def settings_of(book):
    return next((target for _key, target in book.linked(main_of(book), 'settings')), None)


def look_word(book, found):
    main = main_of(book)
    look_comments(book, found)
    look_changes(book, found)
    look_hidden(book, found)
    look_custom(book, main, found)
    settings = settings_of(book)
    for node in named(book.tree(settings), 'docVar') if settings else ():
        found.add('custom', f'{node.get(q("name"))}: {node.get(q("val"))}', label='property')
        found.remember('custom', node.get(q('val')) or '')
    for part in stories(book):
        for node in named(book.tree(part), 'OLEObject'):
            found.add('embedded', node.get('ProgID') or '', label='object', secret=False, near=near(node))
    return [text_of(paragraph) for part in stories(book) for paragraph in book.tree(part).iter(q('p'))]


def clear_objects(book):
    for part in stories(book):
        for node in named(book.tree(part), 'OLEObject'):
            holder, key = node.getparent(), next((value for name, value in node.attrib.items() if name.endswith('}id')), None)
            remove_node(node)
            if holder.tag == q('object'):
                holder.tag = q('pict')
            book.unlink(part, lambda one, _kind, _target, key=key: one == key)
            book.touch(part)


def clear_word(book, chosen):
    main = main_of(book)
    if 'comments' in chosen:
        clear_comments(book)
    if 'changes' in chosen:
        for part in stories(book):
            if settle(book.tree(part), accept=True):
                book.touch(part)
    if 'hidden_text' in chosen:
        clear_hidden(book)
    if 'custom' in chosen:
        clear_custom(book, main)
        settings = settings_of(book)
        for node in named(book.tree(settings), 'docVars') if settings else ():
            remove_node(node)
            book.touch(settings)
    if 'embedded' in chosen:
        clear_objects(book)
    if 'comments' in chosen and not any(node is not None for part in stories(book) for node in book.tree(part).iter(*(q(name) for name in MARKS))):
        book.unlink(main, lambda _key, kind, _target: kind == 'people')
    elif 'changes' in chosen and not comment_parts(book):
        book.unlink(main, lambda _key, kind, _target: kind == 'people')
