from .package import local
from .word_parts import q

GONE = {True: ('del', 'moveFrom'), False: ('ins', 'moveTo')}
KEPT = {True: ('ins', 'moveTo'), False: ('del', 'moveFrom')}
RANGES = ('moveFromRangeStart', 'moveFromRangeEnd', 'moveToRangeStart', 'moveToRangeEnd')
FORMATS = ('rPrChange', 'pPrChange', 'sectPrChange', 'tblPrChange', 'tblPrExChange', 'tblGridChange', 'trPrChange', 'tcPrChange', 'numberingChange')
MARKS = {*GONE[True], *GONE[False], *FORMATS}


def found(root, names):
    return [node for name in names for node in root.iter(q(name))]


def unwrap(node):
    parent, at = node.getparent(), node.getparent().index(node)
    for child in list(node):
        parent.insert(at, child)
        at += 1
    parent.remove(node)


def drop_paragraph_end(paragraph):
    following = paragraph.getnext()
    while following is not None and local(following) in ('bookmarkStart', 'bookmarkEnd', 'commentRangeStart', 'commentRangeEnd'):
        following = following.getnext()
    content = [child for child in paragraph if local(child) != 'pPr']
    if following is None or following.tag != q('p'):
        return
    at = 1 if following.find(q('pPr')) is not None else 0
    for child in content:
        following.insert(at, child)
        at += 1
    paragraph.getparent().remove(paragraph)


def old_format(change):
    owner = change.getparent()
    before = change.find(owner.tag)
    if before is None:
        owner.remove(change)
        return
    kept = [child for child in owner if owner.tag == q('pPr') and local(child) in ('rPr', 'sectPr')]
    for child in list(owner):
        owner.remove(child)
    owner.extend([*before, *kept])


def settle(root, accept=True):
    count = sum(1 for _node in root.iter(*(q(name) for name in MARKS)))
    if not count:
        return 0
    rows, ends = [], []
    for node in found(root, GONE[accept]):
        owner = node.getparent()
        if owner.tag == q('trPr'):
            rows.append(owner.getparent())
        elif owner.tag == q('rPr') and owner.getparent().tag == q('pPr'):
            ends.append(owner.getparent().getparent())
    for row in rows:
        if row.getparent() is not None:
            row.getparent().remove(row)
    for node in found(root, [*GONE[accept], *RANGES]):
        if node.getparent() is not None:
            node.getparent().remove(node)
    for node in found(root, KEPT[accept]):
        unwrap(node)
    for paragraph in ends:
        if paragraph.getparent() is not None:
            drop_paragraph_end(paragraph)
    for change in found(root, FORMATS):
        if accept:
            change.getparent().remove(change)
        else:
            old_format(change)
    if not accept:
        for name, plain in (('delText', 't'), ('delInstrText', 'instrText')):
            for node in root.iter(q(name)):
                node.tag = q(plain)
    for table in list(root.iter(q('tbl'))):
        if table.find(q('tr')) is None and table.getparent() is not None:
            table.getparent().remove(table)
    return count


