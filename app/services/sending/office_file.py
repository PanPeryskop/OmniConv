import posixpath
import re
import zipfile
from pathlib import PurePosixPath
from urllib.parse import unquote

from lxml import etree

from ..translation.package import CONTENT, RELS, TYPES, Package

R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PATH_RE = re.compile(r'(?:file:/{2,5})?(?:(?<![A-Za-z])[A-Za-z]:(?:[\\/]|%5C)|(?<![\\\w:])\\\\[\w.$-]+\\)[^"<>|*?\r\n;]*', re.I)
STREAMED = ('spreadsheetml.worksheet+xml', 'spreadsheetml.sharedStrings+xml', 'spreadsheetml.pivotCacheRecords+xml')
NAMED_LINKS = ('image', 'hdphoto', 'video', 'audio', 'media', 'oleObject', 'package', 'chart', 'chartEx', 'hyperlink', 'diagramData', 'diagramLayout', 'diagramQuickStyle', 'diagramColors')
SIGNATURES = '_xmlsignatures/'
ROOT_RELS = '_rels/.rels'
TOP = ''


def rels_of(name):
    folder, file = posixpath.split(name)
    return posixpath.join(folder, '_rels', f'{file}.rels') if name else ROOT_RELS


def without_folder(path):
    return re.split(r'[\\/]', unquote(path).rstrip('\\/ '))[-1]


def remove_node(node):
    parent = node.getparent()
    if parent is None:
        return
    if node.tail:
        before = node.getprevious()
        if before is not None:
            before.tail = (before.tail or '') + node.tail
        else:
            parent.text = (parent.text or '') + node.tail
    parent.remove(node)


def named(root, *names):
    wanted = set(names)
    return [node for node in root.iter() if isinstance(node.tag, str) and node.tag.rsplit('}', 1)[-1] in wanted]


def on(value, default=False):
    return default if value is None else value.lower() in ('1', 'true', 'on')


class OfficeFile(Package):
    def __init__(self, path):
        super().__init__(path)
        self.trees, self.touched, self.raw, self.added = {}, set(), {}, {}
        self.streamed = {name for name, kind in self.types.items() if kind.endswith(STREAMED)}

    def key(self, name):
        return self.names.get(name.lower(), name)

    def tree(self, name):
        name = self.key(name)
        if name not in self.trees:
            self.trees[name] = self.root(name)
        return self.trees[name]

    def touch(self, name):
        self.touched.add(self.key(name))

    def data(self, name):
        name = self.key(name)
        return self.raw[name] if name in self.raw else self.read(name)

    def put(self, name, data):
        self.raw[self.key(name)] = data

    def relations(self, name):
        rels = rels_of(name)
        if not self.has(rels):
            return []
        folder, found = posixpath.dirname(name), []
        for node in self.tree(rels).iter(f'{RELS}Relationship'):
            target, outside = node.get('Target', ''), node.get('TargetMode', '').lower() == 'external'
            place = target if outside else self.key(posixpath.normpath(posixpath.join('/', folder, target.split('#')[0])).lstrip('/'))
            found.append((node.get('Id'), node.get('Type', '').rsplit('/', 1)[-1], place, outside, node))
        return found

    def linked(self, name, *kinds):
        return [(key, target) for key, kind, target, outside, _node in self.relations(name) if kind in kinds and not outside and self.has(target)]

    def unlink(self, name, wanted):
        gone = []
        for key, kind, target, _outside, node in self.relations(name):
            if wanted(key, kind, target):
                node.getparent().remove(node)
                self.touch(rels_of(name))
                gone.append(key)
        return gone

    def prune(self, name):
        used = {value for node in self.tree(name).iter() if isinstance(node.tag, str) for value in node.attrib.values()}
        gone = self.unlink(name, lambda key, kind, _target: kind in NAMED_LINKS and key not in used)
        if gone and not any(kind == 'diagramData' for _key, kind, *_rest in self.relations(name)):
            self.unlink(name, lambda _key, kind, _target: kind.startswith('diagram'))

    def attach(self, name, data, kind):
        extension = PurePosixPath(name).suffix
        number, stem = 1, name[:-len(extension)]
        while self.has(f'{stem}{number}{extension}'):
            number += 1
        name = f'{stem}{number}{extension}'
        self.names[name.lower()] = name
        self.added[name] = data
        node = etree.SubElement(self.tree(TYPES), f'{CONTENT}Override')
        node.set('PartName', f'/{name}')
        node.set('ContentType', kind)
        self.touch(TYPES)
        return name

    def reached(self):
        seen, waiting = set(), [TOP]
        while waiting:
            name = waiting.pop()
            if name in seen:
                continue
            seen.add(name)
            waiting += [target for _key, _kind, target, outside, _node in self.relations(name) if not outside and self.has(target)]
        return seen

    def save(self, target, before):
        for name in [name for name in self.touched if self.has(rels_of(name)) and not name.lower().endswith('.rels')]:
            self.prune(name)
        self.unlink(TOP, lambda _key, _kind, target: target.lower().startswith(SIGNATURES))
        after = self.reached()
        self.removed |= {name for name in self.archive.namelist() if name.lower().startswith(SIGNATURES)}
        lost = {name for name in before - after if name}
        lost |= {rels_of(name) for name in lost if self.has(rels_of(name))}
        self.removed |= {self.key(name) for name in lost}
        low = {f'/{name.lower()}' for name in self.removed}
        types = self.tree(TYPES)
        for node in list(types.iter(f'{CONTENT}Override')):
            if node.get('PartName', '').lower() in low:
                types.remove(node)
                self.touch(TYPES)
        for name in self.touched - self.removed:
            self.change(name, self.trees[name])
        self.changed.update({name: data for name, data in self.raw.items() if name not in self.removed})
        self.write(target)
        extra = {name: data for name, data in self.added.items() if name in after}
        if extra:
            with zipfile.ZipFile(target, 'a', zipfile.ZIP_DEFLATED) as copy:
                for name, data in extra.items():
                    copy.writestr(name, data)

    def signed(self):
        return any(name.lower().startswith(SIGNATURES) and not name.lower().endswith('.rels') for name in self.types)

