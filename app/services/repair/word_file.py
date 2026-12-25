import io
import posixpath
import re

from lxml import etree

from . import package as packages
from .inflate import DOUBTFUL, WHOLE

MAIN = r'word/(document|header|footer|footnotes|endnotes|comments)\d*\.xml'
SPACE = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FIXED_LINKS = ('styles', 'numbering', 'settings', 'webSettings', 'fontTable', 'footnotes', 'endnotes', 'comments')
WIDEST = 5_400_000
DRAWINGS = 'http://schemas.openxmlformats.org/drawingml/2006'
SHAPES = 'http://schemas.microsoft.com/office/word/2010'
GRAPHICS = (f'{DRAWINGS}/picture', f'{DRAWINGS}/chart', f'{DRAWINGS}/diagram', *(f'{SHAPES}/wordprocessing{name}' for name in ('Shape', 'Group', 'Canvas', 'Ink')))
PICTURE_PARTS = {'pic', 'nvPicPr', 'cNvPr', 'cNvPicPr', 'blipFill', 'blip', 'spPr'}
KNOWN_SPACES = ('http://schemas.openxmlformats.org/', 'http://schemas.microsoft.com/')


def main_part(package):
    if packages.ROOT_LINKS in package.files:
        for link in package.tree(packages.ROOT_LINKS):
            name = packages.target_of(packages.ROOT_LINKS, link)
            if (link.get('Type') or '').endswith('/officeDocument') and name in package.files:
                return name
    return next(iter(package.named(r'word/document\d*\.xml')), None)


def drop_references(package, owner):
    root, dead = packages.dead_references(package, owner)
    pictures, changed = 0, bool(dead)
    for item in dead:
        if root is not item.getroottree().getroot():
            continue
        name = etree.QName(item).localname
        if name == 'hyperlink':
            for key in [key for key in item.attrib if key.startswith(f'{{{packages.OFFICE}}}')]:
                del item.attrib[key]
            continue
        drawing = packages.around(item, 'drawing', 'pict', 'object')
        if drawing is not None:
            pictures += name in ('blip', 'imagedata')
            drawing = packages.around(drawing, 'AlternateContent') if packages.around(drawing, 'AlternateContent') is not None else drawing
        packages.remove(item if drawing is None else drawing)
    if changed:
        package.put(owner, root)
    return pictures


def is_complete(drawing):
    found = {etree.QName(item).localname: item for item in drawing.iter(etree.Element)}
    if not {'extent', 'docPr', 'graphic', 'graphicData'} <= set(found) or found['graphicData'].get('uri') not in GRAPHICS:
        return False
    if found['graphicData'].get('uri') == GRAPHICS[0] and not PICTURE_PARTS <= set(found):
        return False
    names = {etree.QName(item).namespace or '' for item in drawing.iter(etree.Element)}
    numbers = [item.get(key) for item in drawing.iter(etree.Element) for key in ('cx', 'cy', 'x', 'y', 'distT', 'distB', 'distL', 'distR') if item.get(key) is not None]
    return all(name.startswith(KNOWN_SPACES) for name in names) and all(re.fullmatch(r'-?\d{1,10}', number) for number in numbers) and re.fullmatch(r'\d{1,10}', found['docPr'].get('id') or '') is not None


def drop_broken_drawings(root):
    broken = [item for item in root.iter(f'{SPACE}drawing') if not is_complete(item)]
    for item in broken:
        packages.remove(item)
    loose = [item for item in root.iter(etree.Element) if (etree.QName(item).namespace or '').startswith(DRAWINGS) and packages.around(item, 'drawing', 'pict', 'object') is None]
    for item in loose:
        packages.remove(item)
    for item in [child for text in root.iter(f'{SPACE}t') for child in text]:
        packages.remove(item)
    return len(broken) + sum(etree.QName(item).localname == 'blip' for item in loose)


def close_gaps(root):
    for cell in root.iter(f'{SPACE}tc'):
        last = [child for child in cell if isinstance(child.tag, str)]
        if not last or last[-1].tag != f'{SPACE}p':
            etree.SubElement(cell, f'{SPACE}p')
    for row in [row for row in root.iter(f'{SPACE}tr') if next(row.iter(f'{SPACE}tc'), None) is None]:
        packages.remove(row)
    for table in [table for table in root.iter(f'{SPACE}tbl') if next(table.iter(f'{SPACE}tr'), None) is None]:
        packages.remove(table)
    opened = []
    for mark in root.iter(f'{SPACE}fldChar', f'{SPACE}instrText'):
        kind = mark.get(f'{SPACE}fldCharType') if mark.tag.endswith('fldChar') else 'code'
        if kind == 'begin':
            opened.append([mark])
        elif kind == 'end' and opened:
            opened.pop()
        elif opened:
            opened[-1].append(mark)
    for mark in [mark for field in opened for mark in field]:
        packages.remove(mark)


def text_of(paragraph):
    return ''.join(item.text or '' for item in paragraph.iter(f'{SPACE}t'))


def mark_unsure(root, first):
    marked = 0
    for number, paragraph in enumerate(root.iter(f'{SPACE}p')):
        if number < first or not text_of(paragraph).strip():
            continue
        marked += 1
        for run in paragraph.iter(f'{SPACE}r'):
            style = run.find(f'{SPACE}rPr')
            if style is None:
                style = etree.Element(f'{SPACE}rPr')
                run.insert(0, style)
            for old in style.findall(f'{SPACE}shd'):
                style.remove(old)
            shade = etree.Element(f'{SPACE}shd')
            for key, value in (('val', 'clear'), ('color', 'auto'), ('fill', 'FFF2A8')):
                shade.set(f'{SPACE}{key}', value)
            after = {f'{SPACE}{name}' for name in ('fitText', 'vertAlign', 'rtl', 'cs', 'em', 'lang', 'eastAsianLayout', 'specVanish', 'oMath', 'rPrChange')}
            place = next((index for index, child in enumerate(style) if child.tag in after), len(style))
            style.insert(place, shade)
    return marked


def unsure_paragraphs(package, main, data):
    edge = packages.unsure_edge(package, main, len(data))
    return None if edge is None else len(re.findall(rb'<w:p[ >]', data[:edge]))


def add_loose_pictures(target, package, names):
    from docx import Document
    document, added = Document(target), 0
    for name in names:
        try:
            shape = document.add_picture(io.BytesIO(package.files[name]))
        except Exception:
            continue
        if shape.width > WIDEST:
            shape.height, shape.width = int(shape.height * WIDEST / shape.width), WIDEST
        added += 1
    if added:
        document.save(target)
    return added


def repair_word(parts, target, notes):
    package = packages.load(parts, MAIN)
    main = main_part(package)
    if not main:
        return False
    if package.states.get('word/styles.xml') is None or 'word/styles.xml' not in package.files:
        from docx import Document
        package.files['word/styles.xml'] = packages.template(Document())['word/styles.xml']
        notes.add('note_repair_look')
    links = packages.links_name(main)
    links_lost = not package.intact(links)
    root = package.tree(links) if links in package.files else packages.new_links()
    linked = {packages.target_of(links, link) for link in root if not packages.is_outside(link)}
    folder = posixpath.dirname(main)
    for kind in FIXED_LINKS:
        if f'{folder}/{kind}.xml' in package.files and f'{folder}/{kind}.xml' not in linked:
            packages.add_link(root, kind, f'{kind}.xml')
    package.put(links, root)
    packages.drop_dead_links(package)
    owners = [name for name in package.files if re.fullmatch(MAIN, name) or name in ('word/settings.xml', 'word/fontTable.xml', 'word/numbering.xml')]
    lost = sum(drop_references(package, name) for name in owners)
    root = package.tree(main)
    lost += drop_broken_drawings(root) if not package.intact(main) else 0
    close_gaps(root)
    first = unsure_paragraphs(package, main, parts.read(next(name for name in parts.parts if name.lstrip('/') == main)))
    marked = 0 if first is None else mark_unsure(root, first)
    package.put(main, root)
    packages.write_root_links(package, main)
    packages.write_types(package)
    packages.write(package, target)
    used = {packages.target_of(links, link) for link in package.tree(links)}
    loose = [name for name in package.named(r'word/media/[^/]+') if name not in used] if links_lost else []
    added = add_loose_pictures(target, package, loose) if loose else 0
    paragraphs = sum(bool(text_of(item).strip()) for item in root.iter(f'{SPACE}p'))
    notes.add('note_repair_paragraphs', paragraphs)
    if package.states.get(main) not in (WHOLE, DOUBTFUL) or package.mends[main].tail:
        notes.add('note_repair_text_cut')
    if package.states.get(main) == DOUBTFUL:
        notes.add('note_repair_text_unsure')
    notes.add('note_repair_marked', marked)
    notes.add('note_repair_pictures_lost', max(0, lost - added))
    notes.add('note_repair_pictures_end', added)
    return True
