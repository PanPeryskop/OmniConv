from . import drawing, fitting
from .package import Package, local
from .segments import Content, make_segment, translations
from .tagged import Coded, Text, plain, repair

MAIN = ('presentation.main+xml', 'presentation.macroEnabled.main+xml', 'slideshow.main+xml', 'template.main+xml', 'slideshow.macroEnabled.main+xml', 'template.macroEnabled.main+xml')
LINK = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
ADDED = {'notesSlide': 'note', 'diagramData': 'text', 'diagramDrawing': 'text', 'chart': 'text', 'comments': 'comment'}
SHARED = ('.slideLayout+xml', '.slideMaster+xml')
TITLES = ('title', 'ctrTitle')
SIZE = (12192000, 6858000)


class Deck:
    def __init__(self, package, options):
        self.package, self.comments, self.shared = package, (options or {}).get('comments', True), {}
        name = package.parts(*MAIN)[0]
        root, links = package.root(name), package.links(name)
        self.slides = [links[node.get(LINK)][1] for node in root.iter() if local(node) == 'sldId' and node.get(LINK) in links]
        size = next((node for node in root.iter() if local(node) == 'sldSz'), None)
        self.size = (float(size.get('cx', SIZE[0])), float(size.get('cy', SIZE[1]))) if size is not None else SIZE

    def parts(self):
        seen = set()
        for number, slide in enumerate(self.slides, 1):
            if not self.package.has(slide):
                continue
            yield slide, 'text', str(number)
            for kind, name in self.package.links(slide).values():
                if kind in ADDED and name not in seen and self.package.has(name) and (kind != 'comments' or self.comments):
                    seen.add(name)
                    yield name, ADDED[kind], str(number)
        for name in self.package.parts(*SHARED):
            yield name, 'shared', ''

    def chain(self, slide):
        roots, name = [self.package.root(slide)], slide
        for wanted in ('slideLayout', 'slideMaster'):
            name = next((target for kind, target in self.package.links(name).values() if kind == wanted), None)
            if not name or not self.package.has(name):
                break
            if name not in self.shared:
                self.shared[name] = self.package.root(name)
            roots.append(self.shared[name])
        return roots


def in_placeholder(node):
    return any(local(owner) == 'sp' and fitting.placeholder(owner) for owner in node.iterancestors())


def plain_comments(root):
    return [node for node in root.iter() if local(node) == 'text' and local(node.getparent()) == 'cm']


def title_of(root):
    for shape in root.iter():
        if local(shape) == 'sp' and (fitting.placeholder(shape) or ('',))[0] in TITLES:
            return ' '.join(fitting.words(shape).split())
    return ''


def extract(path, options=None):
    segments, charts, place = [], 0, ''
    with Package(path) as package:
        for name, kind, number in Deck(package, options).parts():
            root = package.root(name)
            if kind == 'text' and package.types[package.names[name.lower()]].endswith('.slide+xml'):
                place = f'{number}. {title_of(root)}'.rstrip('. ')
            shared = kind == 'shared'
            segments += drawing.read(root, name, len(segments), in_placeholder if shared else None, kind='text' if shared else kind, place='' if shared else place)
            charts += any(letter.isalpha() for node in root.iter() if local(node) == 'strCache' for value in node.iter() if local(value) == 'v' for letter in value.text or '')
            for position, node in enumerate(plain_comments(root)):
                if any(letter.isalpha() for letter in node.text or ''):
                    segments.append(make_segment(f'{name}:c', position, Coded([Text(node.text)]), kind='comment', number=len(segments) + 1, place=place))
        signed = any('digital-signature' in kind for kind in package.types.values())
    notes = [('note_translate_charts', charts), ('note_translate_signature', int(signed))]
    return Content(segments, [note for note in notes if note[1]])


def apply(path, segments, target, options=None):
    wanted, language, tight = translations(segments), (options or {}).get('target'), set()
    with Package(path) as package:
        deck = Deck(package, options)
        for name, kind, number in deck.parts():
            slide = name in deck.slides
            roots = deck.chain(name) if slide else [package.root(name)]
            root, boxes = roots[0], []
            if slide:
                boxes = list(fitting.boxes(root, fitting.Sheet(roots, deck.size)))
            done = drawing.write(root, name, wanted, language, in_placeholder if kind == 'shared' else None)
            changed = {id(owner) for node in done for owner in node.iterancestors()}
            for box in boxes:
                if id(box.body if isinstance(box, fitting.Box) else box.table) in changed and not box.fit():
                    tight.add(number)
            for position, node in enumerate(plain_comments(root)):
                coded = Coded([Text(node.text or '')])
                segment = wanted.get(make_segment(f'{name}:c', position, coded).key)
                if segment is not None:
                    node.text = plain(repair(segment.source, segment.target, segment.kept), segment.literals)
                    done.append(node)
            if done:
                package.change(name, root)
        package.drop_signature()
        package.write(target)
    return [('note_translate_tight', ', '.join(sorted(tight, key=int)))] if tight else []
