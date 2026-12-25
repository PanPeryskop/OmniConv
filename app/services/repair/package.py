import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree

from .inflate import BROKEN, CUT, DOUBTFUL, WHOLE
from .xml_mend import rooted, saved, strict

UNSURE_BYTES = 6000
TYPES_PART, ROOT_LINKS = '[Content_Types].xml', '_rels/.rels'
TYPES_SPACE = '{http://schemas.openxmlformats.org/package/2006/content-types}'
LINKS_SPACE = '{http://schemas.openxmlformats.org/package/2006/relationships}'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_LINK = 'http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties'
WORD, SHEET, SLIDE = (f'application/vnd.openxmlformats-officedocument.{name}' for name in ('wordprocessingml', 'spreadsheetml', 'presentationml'))
DRAWING = 'application/vnd.openxmlformats-officedocument.drawingml'
KNOWN_TYPES = (
    (r'word/document\.xml', f'{WORD}.document.main+xml'), (r'word/(styles|settings|webSettings|fontTable|numbering|footnotes|endnotes|comments)\.xml', f'{WORD}.{{}}+xml'),
    (r'word/stylesWithEffects\.xml', 'application/vnd.ms-word.stylesWithEffects+xml'), (r'word/(header|footer)\d*\.xml', f'{WORD}.{{}}+xml'), (r'xl/workbook\.xml', f'{SHEET}.sheet.main+xml'), (r'xl/worksheets/sheet\d*\.xml', f'{SHEET}.worksheet+xml'),
    (r'xl/(sharedStrings|styles)\.xml', f'{SHEET}.{{}}+xml'), (r'xl/tables/table\d*\.xml', f'{SHEET}.table+xml'), (r'(?:xl|word|ppt)/drawings/drawing\d*\.xml', 'application/vnd.openxmlformats-officedocument.drawing+xml'),
    (r'ppt/presentation\.xml', f'{SLIDE}.presentation.main+xml'), (r'ppt/slides/slide\d*\.xml', f'{SLIDE}.slide+xml'), (r'ppt/slideLayouts/slideLayout\d*\.xml', f'{SLIDE}.slideLayout+xml'),
    (r'ppt/slideMasters/slideMaster\d*\.xml', f'{SLIDE}.slideMaster+xml'), (r'ppt/notesSlides/notesSlide\d*\.xml', f'{SLIDE}.notesSlide+xml'), (r'ppt/notesMasters/notesMaster\d*\.xml', f'{SLIDE}.notesMaster+xml'),
    (r'ppt/(presProps|viewProps|tableStyles)\.xml', f'{SLIDE}.{{}}+xml'), (r'(?:word|xl|ppt)/theme/theme\d*\.xml', 'application/vnd.openxmlformats-officedocument.theme+xml'),
    (r'(?:word|xl|ppt)/charts/chart\d*\.xml', f'{DRAWING}.chart+xml'), (r'docProps/core\.xml', 'application/vnd.openxmlformats-package.core-properties+xml'),
    (r'docProps/app\.xml', 'application/vnd.openxmlformats-officedocument.extended-properties+xml'),
)
LINK_NAMES = {'sheet': 'worksheet', 'app': 'extended-properties'}
PICTURES = {
    'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'bmp': 'image/bmp', 'tif': 'image/tiff', 'tiff': 'image/tiff', 'svg': 'image/svg+xml',
    'emf': 'image/x-emf', 'wmf': 'image/x-wmf', 'webp': 'image/webp',
}
OTHER_FILES = {
    'xlsx': f'{SHEET}.sheet', 'docx': f'{WORD}.document', 'pptx': f'{SLIDE}.presentation', 'bin': 'application/vnd.openxmlformats-officedocument.oleObject', 'vml': 'application/vnd.openxmlformats-officedocument.vmlDrawing',
}


@dataclass
class Package:
    files: dict = field(default_factory=dict)
    states: dict = field(default_factory=dict)
    mends: dict = field(default_factory=dict)
    known: set = field(default_factory=set)

    def tree(self, name):
        return etree.fromstring(self.files[name], etree.XMLParser(resolve_entities=False, no_network=True)) if name in self.files else None

    def intact(self, name):
        return self.states.get(name) == WHOLE and name in self.files and not (name in self.mends and self.mends[name].fixes)

    def put(self, name, root):
        self.files[name] = saved(root)

    def named(self, pattern):
        found = [name for name in self.files if re.fullmatch(pattern, name)]
        return sorted(found, key=lambda name: (int((re.findall(r'\d+', posixpath.basename(name)) or ['0'])[0]), name))


def unsure_edge(package, name, size):
    state, first = package.states.get(name), package.mends[name].first
    if state == WHOLE or first is None and state != BROKEN:
        return 0 if state == DOUBTFUL else None
    return max(0, (size if first is None else first) - UNSURE_BYTES)


def is_xml(name):
    return name.lower().endswith(('.xml', '.rels', '.vml'))


def load(parts, main):
    package = Package(known={name for name in (*parts.listed, *parts.parts) if not name.endswith('/')})
    for name, part in parts.parts.items():
        clean = name.lstrip('/')
        if clean.endswith('/') or '..' in clean.split('/') or '\\' in clean or not clean.isascii():
            continue
        important = bool(re.fullmatch(main, clean)) or clean.endswith('.rels') or clean == TYPES_PART
        if part.state != WHOLE and not important and not (is_xml(clean) and part.state == CUT and clean == 'word/styles.xml'):
            continue
        data = parts.read(name)
        package.states[clean] = part.state
        if is_xml(clean):
            mend = rooted(data, part.state not in (WHOLE, DOUBTFUL), part.state != WHOLE)
            if mend.root is None or mend.fixes and not important and clean != 'word/styles.xml':
                continue
            package.files[clean] = saved(mend.root) if mend.fixes else data
            package.mends[clean] = mend
            mend.root = None
        else:
            package.files[clean] = data
    drop_unknown(package)
    for name in [name for name in package.files if name.endswith('.rels') and package.states[name] != WHOLE]:
        name_links(package, name)
    return package


def kind_of_target(name):
    if name == 'docProps/core.xml':
        return PACKAGE_LINK
    if name in ('word/document.xml', 'xl/workbook.xml', 'ppt/presentation.xml'):
        return 'officeDocument'
    if '/media/' in name:
        return 'image'
    kind = re.sub(r'\d*\.xml$', '', posixpath.basename(name))
    return LINK_NAMES.get(kind, kind) if type_of(name) else None


def name_links(package, name):
    root, seen = package.tree(name), set()
    for link in list(root):
        outside = is_outside(link)
        kind = 'hyperlink' if outside else kind_of_target(target_of(name, link))
        number = link.get('Id')
        if kind is None or number in seen or outside and not re.match(r'(?:https?|mailto):', link.get('Target') or ''):
            root.remove(link)
            continue
        seen.add(number)
        link.set('Type', kind if '://' in kind else f'{OFFICE}/{kind}')
    package.put(name, root)


def sound(parts):
    names, wanted, links = {name.lstrip('/').lower() for name in parts.parts}, {}, {}
    for name in parts.parts:
        if not name.lower().endswith(('.xml', '.rels')) or not parts.parts[name].size:
            continue
        root, clean = strict(parts.read(name)), name.lstrip('/')
        if root is None:
            return False
        if clean.endswith('.rels'):
            links[owner_of(clean)] = {link.get('Id') for link in root}
            if any(isinstance(link.tag, str) and not is_outside(link) and target_of(clean, link).lower() not in names for link in root):
                return False
        else:
            wanted[clean] = {value for value in root.xpath('//@r:*', namespaces={'r': OFFICE}) if value}
    return all(found <= links.get(name, set()) for name, found in wanted.items() if name.startswith(('word/', 'xl/', 'ppt/')))


def links_name(name):
    folder, base = posixpath.split(name)
    return posixpath.join(folder, '_rels', f'{base}.rels')


def owner_of(links):
    folder, base = posixpath.split(links)
    return posixpath.join(posixpath.dirname(folder), base[:-5])


def target_of(links, link):
    target = link.get('Target') or ''
    if target.startswith('/'):
        return posixpath.normpath(target).lstrip('/')
    return posixpath.normpath(posixpath.join(posixpath.dirname(posixpath.dirname(links)), target))


def is_outside(link):
    return (link.get('TargetMode') or '').lower() == 'external'


def new_links():
    return etree.Element(f'{LINKS_SPACE}Relationships', nsmap={None: LINKS_SPACE.strip('{}')})


def add_link(root, kind, target, mode=None):
    taken = {link.get('Id') for link in root}
    number = next(number for number in range(1, len(taken) + 2) if f'rIdFix{number}' not in taken)
    link = etree.SubElement(root, f'{LINKS_SPACE}Relationship', Id=f'rIdFix{number}', Type=kind if '://' in kind else f'{OFFICE}/{kind}', Target=target)
    if mode:
        link.set('TargetMode', mode)
    return link.get('Id')


def drop_dead_links(package):
    gone = {}
    for name in [name for name in package.files if name.endswith('.rels')]:
        owner = owner_of(name)
        if owner and owner not in package.files:
            del package.files[name]
            continue
        root = package.tree(name)
        dead = [link for link in root if not isinstance(link.tag, str) or not is_outside(link) and target_of(name, link) not in package.files]
        for link in dead:
            gone.setdefault(owner, {})[link.get('Id')] = (link.get('Type') or '').rsplit('/', 1)[-1]
            root.remove(link)
        if dead:
            package.put(name, root)
    return gone


def dead_references(package, owner):
    links = package.tree(links_name(owner)) if links_name(owner) in package.files else ()
    alive, root = {link.get('Id') for link in links}, package.tree(owner)
    found = [item for item in root.iter(etree.Element) if any(name.startswith(f'{{{OFFICE}}}') and value and value not in alive for name, value in item.attrib.items())]
    return root, found


def remove(item):
    parent = item.getparent()
    if parent is not None:
        parent.remove(item)


def around(item, *names):
    return next((other for other in (item, *item.iterancestors()) if etree.QName(other).localname in names), None)


def write_root_links(package, main):
    root = package.tree(ROOT_LINKS) if ROOT_LINKS in package.files else None
    if root is None or not any(target_of(ROOT_LINKS, link) == main for link in root):
        root = new_links()
        add_link(root, 'officeDocument', main)
        for kind, name in ((PACKAGE_LINK, 'docProps/core.xml'), ('extended-properties', 'docProps/app.xml')):
            if name in package.files:
                add_link(root, kind, name)
        package.put(ROOT_LINKS, root)


def type_of(name):
    for pattern, kind in KNOWN_TYPES:
        match = re.fullmatch(pattern, name)
        if match:
            return kind.format(*match.groups())
    return None


def listed_types(package):
    root = package.tree(TYPES_PART) if TYPES_PART in package.files and package.states.get(TYPES_PART) == WHOLE else ()
    listed = {item.get('PartName', '').lstrip('/'): item.get('ContentType') for item in root if item.tag == f'{TYPES_SPACE}Override'}
    simple = {item.get('Extension', '').lower(): item.get('ContentType') for item in root if item.tag == f'{TYPES_SPACE}Default'}
    simple.update(rels='application/vnd.openxmlformats-package.relationships+xml')
    simple.setdefault('xml', 'application/xml')
    return listed, simple


def part_type(name, listed, simple):
    extension = name.rsplit('.', 1)[-1].lower()
    if name in listed:
        return listed[name]
    if extension == 'xml':
        return type_of(name) or (simple['xml'] if name.startswith('customXml/') or listed else None)
    return simple.get(extension) or PICTURES.get(extension) or OTHER_FILES.get(extension)


def drop_unknown(package):
    listed, simple = listed_types(package)
    for name in [name for name in package.files if name != TYPES_PART and part_type(name, listed, simple) is None]:
        del package.files[name]


def write_types(package):
    listed, simple = listed_types(package)
    root, overrides = etree.Element(f'{TYPES_SPACE}Types', nsmap={None: TYPES_SPACE.strip('{}')}), {}
    for name in package.files:
        extension, kind = name.rsplit('.', 1)[-1].lower(), part_type(name, listed, simple)
        if name == TYPES_PART or kind is None or simple.get(extension) == kind:
            continue
        if extension == 'xml' or name in listed:
            overrides[name] = kind
        else:
            simple[extension] = kind
    for extension, kind in simple.items():
        etree.SubElement(root, f'{TYPES_SPACE}Default', Extension=extension, ContentType=kind)
    for name, kind in overrides.items():
        etree.SubElement(root, f'{TYPES_SPACE}Override', PartName=f'/{name}', ContentType=kind)
    package.put(TYPES_PART, root)


def write(package, target):
    first = [name for name in (TYPES_PART, ROOT_LINKS) if name in package.files]
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in [*first, *(name for name in package.files if name not in first)]:
            archive.writestr(name, package.files[name])


def template(document):
    stream = io.BytesIO()
    document.save(stream)
    with zipfile.ZipFile(stream) as archive:
        return {name: archive.read(name) for name in archive.namelist()}
