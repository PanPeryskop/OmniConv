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


def hidden_styles(book):
    part = next((target for _key, target in book.linked(main_of(book), 'styles')), None)
    if not part:
        return set()
    known = {}
    for style in book.tree(part).iter(q('style')):
        based = style.find(q('basedOn'))
        known[style.get(q('styleId'))] = toggled(style.find(q('rPr'))), based.get(q('val')) if based is not None else None
    hidden = set()
    for name in known:
        at, steps = name, 0
        while at in known and steps < 20:
            value, at = known[at][0], known[at][1]
            steps += 1
            if value is not None:
                if value:
                    hidden.add(name)
                break
    return hidden


def hidden_runs(root, styles):
    for run in root.iter(q('r')):
        look = run.find(q('rPr'))
        direct = toggled(look)
        if direct is None and styles:
            own = look.find(q('rStyle')) if look is not None else None
            paragraph = paragraph_of(run)
            given = paragraph.find(f'{q("pPr")}/{q("pStyle")}') if paragraph is not None else None
            direct = any(node is not None and node.get(q('val')) in styles for node in (own, given))
        if direct and (any(child.text for child in run.iter(q('t'))) or any(local(child) in ('drawing', 'pict', 'object') for child in run)):
            yield run


def look_hidden(book, found):
    styles = hidden_styles(book)
    for part in stories(book):
        last, text = None, []
        for run in hidden_runs(book.tree(part), styles):
            paragraph = paragraph_of(run)
            if text and paragraph is not last:
                found.add('hidden_text', ''.join(text))
                text = []
            last = paragraph
            text.append(text_of(run) or '▢')
        if text:
            found.add('hidden_text', ''.join(text))


def clear_hidden(book):
    styles = hidden_styles(book)
    for part in stories(book):
        for run in list(hidden_runs(book.tree(part), styles)):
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
        found.add('changes', label='formats', count=formats, secret=False)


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
    found.skip('unseen_white')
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
