import posixpath
import re
import zipfile
from pathlib import PurePosixPath

from lxml import etree

from ...utils.exceptions import CodedError
from ..office import MAX_TEXT_PART, check_package

TYPES = '[Content_Types].xml'
RELS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
CONTENT = '{http://schemas.openxmlformats.org/package/2006/content-types}'
SPACE = '{http://www.w3.org/XML/1998/namespace}space'
DOCTYPE = re.compile(rb'<!DOCTYPE|<!ENTITY', re.I)
SIGNATURE = 'digital-signature'


def parse(data):
    plain = data.replace(b'\0', b'')
    if DOCTYPE.search(plain):
        raise CodedError('err_office_unsafe', 'The file has a part that cannot be read safely')
    try:
        return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))
    except etree.XMLSyntaxError as error:
        raise CodedError('err_office_damaged', 'The file is damaged') from error


def written(root):
    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def local(node):
    return etree.QName(node).localname if isinstance(node.tag, str) else ''


class Package:
    def __init__(self, path):
        check_package(path)
        self.archive = zipfile.ZipFile(path)
        self.names = {name.lower(): name for name in self.archive.namelist()}
        self.changed, self.removed = {}, set()
        try:
            self.types = self.read_types()
        except BaseException:
            self.archive.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.archive.close()

    def has(self, name):
        return name.lower() in self.names

    def read(self, name):
        try:
            return self.archive.read(self.names[name.lower()])
        except (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as error:
            raise CodedError('err_office_damaged', 'The file is damaged') from error

    def root(self, name):
        if self.has(name) and self.archive.getinfo(self.names[name.lower()]).file_size > MAX_TEXT_PART:
            raise CodedError('err_document_too_large', 'The file unpacks to too much data')
        return parse(self.read(name))

    def read_types(self):
        root, found = self.root(TYPES), {}
        defaults = {node.get('Extension', '').lower(): node.get('ContentType', '') for node in root.iter(f'{CONTENT}Default')}
        given = {node.get('PartName', '').lstrip('/').lower(): node.get('ContentType', '') for node in root.iter(f'{CONTENT}Override')}
        for low, name in self.names.items():
            found[name] = given.get(low) or defaults.get(PurePosixPath(low).suffix.lstrip('.'), '')
        return found

    def parts(self, *endings):
        found = [(order, name) for name, kind in self.types.items() for order, ending in enumerate(endings) if kind.endswith(ending)]
        return [name for _order, name in sorted(found, key=lambda item: (item[0], [int(piece) if piece.isdigit() else piece for piece in re.split(r'(\d+)', item[1])]))]

    def links(self, name):
        folder, file = posixpath.split(name)
        rels = posixpath.join(folder, '_rels', f'{file}.rels')
        if not self.has(rels):
            return {}
        return {
            node.get('Id'): (node.get('Type', '').rsplit('/', 1)[-1], posixpath.normpath(posixpath.join('/', folder, node.get('Target', ''))).lstrip('/'))
            for node in self.root(rels).iter(f'{RELS}Relationship') if node.get('TargetMode', '').lower() != 'external'
        }

    def change(self, name, root):
        self.changed[self.names.get(name.lower(), name)] = written(root)

    def drop_signature(self):
        signed = [name for name in self.types if name.lower().startswith('_xmlsignatures/') or SIGNATURE in self.types[name]]
        if not signed:
            return False
        self.removed.update(signed)
        gone = {f'/{name.lower()}' for name in signed}
        types = self.root(TYPES)
        for node in list(types.iter(f'{CONTENT}Override')):
            if node.get('PartName', '').lower() in gone:
                types.remove(node)
        self.change(TYPES, types)
        if self.has('_rels/.rels'):
            rels = self.root('_rels/.rels')
            for node in list(rels):
                if SIGNATURE in (node.get('Type') or ''):
                    rels.remove(node)
            self.change('_rels/.rels', rels)
        return True

    def write(self, target):
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as copy:
            for item in self.archive.infolist():
                if item.filename in self.removed:
                    continue
                info = zipfile.ZipInfo(item.filename, item.date_time)
                info.compress_type, info.external_attr = zipfile.ZIP_STORED if item.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED, item.external_attr
                copy.writestr(info, self.changed[item.filename] if item.filename in self.changed else self.archive.read(item))
