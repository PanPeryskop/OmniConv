import re

from lxml import etree

from . import package as packages
from .inflate import DOUBTFUL, WHOLE

MAIN = r'ppt/(slides/slide\d*|notesSlides/notesSlide\d*|presentation)\.xml'
SLIDES = r'ppt/slides/slide\d*\.xml'
SPACE = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
TEXT = '{http://schemas.openxmlformats.org/drawingml/2006/main}t'
PRESENTATION = 'ppt/presentation.xml'
LINKS = packages.links_name(PRESENTATION)
TITLE, TITLE_AND_BODY, TITLE_ONLY, EMPTY = 1, 2, 6, 7


def linked(package, name, kind):
    links = packages.links_name(name)
    if links not in package.files:
        return None
    return next((packages.target_of(links, link) for link in package.tree(links) if (link.get('Type') or '').endswith(f'/{kind}')), None)


def has_design(package, slide):
    layout = linked(package, slide, 'slideLayout')
    master = layout in package.files and linked(package, layout, 'slideMaster')
    return bool(master) and master in package.files and linked(package, master, 'theme') in package.files


def fill_empty_slides(package, slides):
    for name in slides:
        root = package.tree(name)
        design = root.find(f'{SPACE}cSld')
        if design is not None and design.find(f'{SPACE}spTree') is not None:
            continue
        if design is None:
            design = etree.Element(f'{SPACE}cSld')
            root.insert(0, design)
        tree = etree.SubElement(design, f'{SPACE}spTree')
        about = etree.SubElement(tree, f'{SPACE}nvGrpSpPr')
        etree.SubElement(about, f'{SPACE}cNvPr', id='1', name='')
        etree.SubElement(about, f'{SPACE}cNvGrpSpPr')
        etree.SubElement(about, f'{SPACE}nvPr')
        etree.SubElement(tree, f'{SPACE}grpSpPr')
        package.put(name, root)


def drop_lonely_layouts(package):
    for name in package.named(r'ppt/slideLayouts/slideLayout\d*\.xml'):
        if linked(package, name, 'slideMaster') not in package.files:
            del package.files[name]
            package.files.pop(packages.links_name(name), None)


def simple_layout(root):
    kinds = {item.get('type') or 'body' for item in root.iter(f'{SPACE}ph')}
    if 'ctrTitle' in kinds:
        return TITLE
    if 'title' in kinds:
        return TITLE_AND_BODY if kinds & {'body', 'obj'} else TITLE_ONLY
    return EMPTY


def size_of(package):
    root = package.tree(PRESENTATION)
    return None if root is None else root.find(f'{SPACE}sldSz')


def on_simple_design(package):
    from pptx import Presentation
    size, slides = size_of(package), package.named(SLIDES)
    kept = {name: data for name, data in package.files.items() if re.match(r'ppt/(slides|media|charts|embeddings|diagrams|drawings)/', name) or name.startswith('docProps/')}
    base = packages.template(Presentation())
    package.files = {name: data for name, data in base.items() if name != packages.TYPES_PART and name != packages.ROOT_LINKS}
    package.files.update(kept)
    root, links = package.tree(PRESENTATION), package.tree(LINKS)
    if size is not None:
        root.replace(root.find(f'{SPACE}sldSz'), size)
    write_order(root, links, slides)
    package.put(PRESENTATION, root)
    package.put(LINKS, links)
    for name in slides:
        own = packages.links_name(name)
        found = package.tree(own) if own in package.files else packages.new_links()
        for link in [link for link in found if (link.get('Type') or '').rsplit('/', 1)[-1] in ('slideLayout', 'notesSlide', 'comments', 'tags')]:
            found.remove(link)
        packages.add_link(found, 'slideLayout', f'../slideLayouts/slideLayout{simple_layout(package.tree(name))}.xml')
        package.put(own, found)


def write_order(root, links, slides):
    listed = root.find(f'{SPACE}sldIdLst')
    if listed is None:
        listed = etree.Element(f'{SPACE}sldIdLst')
        before = [item for item in root if etree.QName(item).localname in ('sldMasterIdLst', 'notesMasterIdLst', 'handoutMasterIdLst')]
        root.insert(root.index(before[-1]) + 1 if before else 0, listed)
    for item in list(listed):
        listed.remove(item)
    for number, name in enumerate(slides):
        found = packages.add_link(links, 'slide', name.removeprefix('ppt/'))
        etree.SubElement(listed, f'{SPACE}sldId', id=str(256 + number)).set(f'{{{packages.OFFICE}}}id', found)


def repair_slides(parts, target, notes):
    package = packages.load(parts, MAIN)
    slides = package.named(SLIDES)
    if not slides:
        return False
    fill_empty_slides(package, slides)
    drop_lonely_layouts(package)
    total = len({name for name in package.known if re.fullmatch(SLIDES, name)})
    states = {name: package.states.get(name) for name in slides}
    whole_order = package.intact(PRESENTATION) and package.intact(LINKS)
    if whole_order:
        total = len(list(package.tree(PRESENTATION).iter(f'{SPACE}sldId')))
    if not whole_order or not all(has_design(package, name) for name in slides):
        order = [name for name in ordered(package) if name in slides] if whole_order else slides
        on_simple_design(package)
        if order != slides:
            root, links = package.tree(PRESENTATION), package.tree(LINKS)
            for link in [link for link in links if (link.get('Type') or '').endswith('/slide')]:
                links.remove(link)
            write_order(root, links, order)
            package.put(PRESENTATION, root)
            package.put(LINKS, links)
        notes.add('note_repair_look')
    packages.drop_dead_links(package)
    pictures = 0
    for name in [PRESENTATION, *package.named(r'ppt/(slides|slideLayouts|slideMasters|notesSlides)/[^/]+\.xml')]:
        root, dead = packages.dead_references(package, name)
        for item in dead:
            shape = packages.around(item, 'pic', 'graphicFrame', 'bg', 'sldId', 'notesMasterId', 'handoutMasterId')
            if shape is None:
                shape = packages.around(item, 'blipFill')
            pictures += etree.QName(item).localname == 'blip'
            if shape is None and etree.QName(item).localname in ('hlinkClick', 'hlinkHover'):
                shape = item
            packages.remove(item if shape is None else shape)
        if dead:
            package.put(name, root)
    packages.write_root_links(package, PRESENTATION)
    packages.write_types(package)
    packages.write(package, target)
    if whole_order:
        notes.add('note_repair_slides', len(slides), total=total)
    else:
        notes.add('note_repair_slides_unknown', len(slides))
    notes.add('note_repair_slides_cut', sum(state not in (WHOLE, DOUBTFUL) for state in states.values()))
    if DOUBTFUL in states.values():
        notes.add('note_repair_text_unsure')
    notes.add('note_repair_pictures_lost', pictures)
    return True


def ordered(package):
    places = {link.get('Id'): packages.target_of(LINKS, link) for link in package.tree(LINKS)}
    return [places.get(item.get(f'{{{packages.OFFICE}}}id')) for item in package.tree(PRESENTATION).iter(f'{SPACE}sldId')]
