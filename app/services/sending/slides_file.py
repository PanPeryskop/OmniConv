from ..translation.package import local
from .core import short
from .office_common import forget_titles
from .office_file import R, TOP, named, on, remove_node

A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
SHAPES = ('sp', 'pic', 'graphicFrame', 'grpSp', 'cxnSp', 'contentPart')
NEAR_EDGE = 12700


def main_of(book):
    return next((target for _key, target in book.linked(TOP, 'officeDocument')), None)


def slides(book):
    main = main_of(book)
    targets = dict(book.linked(main, 'slide'))
    for number, node in enumerate(book.tree(main).iter(f'{P}sldId'), 1):
        part = targets.get(node.get(f'{R}id'))
        if part:
            yield number, node, part


def hidden(book, part):
    return not on(book.tree(part).get('show'), True)


def text_of(node):
    return ' '.join(' '.join(''.join(run.text or '' for run in paragraph.iter(f'{A}t')) for paragraph in node.iter(f'{A}p')).split())


def note_text(book, part):
    for _key, notes in book.linked(part, 'notesSlide'):
        for shape in book.tree(notes).iter(f'{P}sp'):
            kind = next((node.get('type', 'obj') for node in shape.iter(f'{P}ph')), 'body')
            if kind in ('body', 'obj'):
                yield text_of(shape)


def size_of(book):
    node = next(book.tree(main_of(book)).iter(f'{P}sldSz'), None)
    return (int(node.get('cx')), int(node.get('cy'))) if node is not None else (9144000, 6858000)


def outside(shape, size):
    if any(on(node.get('hidden')) for node in shape.iter() if local(node) == 'cNvPr' and node.getparent().getparent() is shape):
        return True
    place = next((node for node in shape.iter() if local(node) == 'xfrm'), None)
    if place is None:
        return False
    start, extent = place.find(f'{A}off'), place.find(f'{A}ext')
    if start is None or extent is None:
        return False
    x, y, width, height = int(start.get('x')), int(start.get('y')), int(extent.get('cx')), int(extent.get('cy'))
    turn = int(place.get('rot') or 0) // 60000 % 180
    if 45 < turn < 135:
        x, y, width, height = x + (width - height) // 2, y + (height - width) // 2, height, width
    return x + width <= NEAR_EDGE or y + height <= NEAR_EDGE or x >= size[0] - NEAR_EDGE or y >= size[1] - NEAR_EDGE


def off_shapes(book, part):
    root, size = book.tree(part), size_of(book)
    moving = {node.get('spid') for node in root.iter(f'{P}spTgt')}
    tree = next(root.iter(f'{P}spTree'), None)
    for shape in list(tree) if tree is not None else ():
        inner = [shape] if local(shape) in SHAPES else [child for node in shape for child in node if local(child) in SHAPES] if local(shape) == 'AlternateContent' else []
        if inner and any(outside(one, size) for one in inner) and not any(node.get('id') in moving for node in shape.iter() if local(node) == 'cNvPr'):
            yield shape


def comment_lists(book, part):
    return [target for _key, target in book.linked(part, 'comments', 'comment')]


def people(book):
    return {node.get('id'): node.get('name') or '' for _key, part in book.linked(main_of(book), 'commentAuthors', 'authors') for node in book.tree(part) if node.get('name')}


def look_slides(book, found):
    names, texts = people(book), []
    for number, _node, part in slides(book):
        root = book.tree(part)
        texts.append(text_of(root))
        for text in note_text(book, part):
            if text:
                found.add('speaker_notes', text, slide=number)
                texts.append(text)
        if hidden(book, part):
            found.add('hidden_slides', text_of(root), slide=number)
        for shape in off_shapes(book, part):
            title = next((node.get('name') for node in shape.iter() if local(node) == 'cNvPr'), '')
            text = text_of(shape)
            found.add('off_slide', text or title, secret=bool(text), slide=number)
        for comments in comment_lists(book, part):
            for node in book.tree(comments).iter():
                if local(node) in ('cm', 'reply'):
                    body = next((child for child in node if local(child) in ('text', 'txBody')), None)
                    text = '' if body is None else body.text if local(body) == 'text' else text_of(body)
                    found.add('comments', text, author=short(names.get(node.get('authorId')), 80), slide=number)
        for node in named(root, 'oleObj'):
            found.add('embedded', node.get('progId') or node.get('name') or '', label='object', secret=False, slide=number)
    for name in names.values():
        if 'comments' in found.kinds:
            found.remember('comments', name)
    if names and 'comments' not in found.kinds:
        found.add('metadata', ', '.join(names.values()), label='people')
    return texts


def drop_slide(book, node, part):
    main = main_of(book)
    key, number = node.get(f'{R}id'), node.get('id')
    remove_node(node)
    for other in named(book.tree(main), 'sldId'):
        if other.get('id') == number and not other.get(f'{R}id'):
            remove_node(other)
    for shows in named(book.tree(main), 'custShow'):
        for other in named(shows, 'sld'):
            if other.get(f'{R}id') == key:
                remove_node(other)
    book.touch(main)
    book.unlink(main, lambda _key, _kind, target: target == part)
    for other in [name for name in book.reached() if name and name != part]:
        gone = [one for one, _kind, target, outside, _node in book.relations(other) if target == part and not outside]
        if gone and other not in (part, main) and '/notesslides/' not in other.lower():
            for link in list(book.tree(other).iter(f'{A}hlinkClick', f'{A}hlinkHover', f'{A}hlinkMouseOver')):
                if link.get(f'{R}id') in gone:
                    remove_node(link)
            book.touch(other)
            book.unlink(other, lambda one, _kind, _target, gone=gone: one in gone)


def clear_objects(book, part):
    for node in named(book.tree(part), 'oleObj'):
        picture, frame = next(node.iter(f'{P}pic'), None), node.getparent()
        while frame is not None and local(frame) != 'graphicFrame':
            frame = frame.getparent()
        key = node.get(f'{R}id')
        if picture is not None and frame is not None and frame.getparent() is not None:
            frame.getparent().replace(frame, picture)
            book.touch(part)
            book.unlink(part, lambda one, _kind, _target, key=key: one == key)


def clear_slides(book, chosen):
    main = main_of(book)
    if 'hidden_slides' in chosen:
        gone = [(node, part) for _number, node, part in list(slides(book)) if hidden(book, part)]
        if len(gone) < len(list(slides(book))):
            for node, part in gone:
                drop_slide(book, node, part)
            forget_titles(book)
    for _number, _node, part in list(slides(book)):
        if 'speaker_notes' in chosen and any(note_text(book, part)):
            book.unlink(part, lambda _key, kind, _target: kind == 'notesSlide')
        if 'off_slide' in chosen:
            for shape in list(off_shapes(book, part)):
                remove_node(shape)
                book.touch(part)
        if 'comments' in chosen:
            book.unlink(part, lambda _key, kind, _target: kind in ('comments', 'comment'))
        if 'embedded' in chosen:
            clear_objects(book, part)
    if {'comments', 'metadata'} & set(chosen) and not any(comment_lists(book, part) for _number, _node, part in slides(book)):
        book.unlink(main, lambda _key, kind, _target: kind in ('commentAuthors', 'authors'))
