import posixpath
import zipfile
from urllib.parse import unquote

from lxml import etree

from ...utils.exceptions import CodedError
from ..office import OfficeError, check_size
from . import html_file
from .package import parse
from .segments import Content, translations
from .textfile import MAX_FILE, decoded

CONTAINER = 'META-INF/container.xml'
ENCRYPTION = 'META-INF/encryption.xml'
RIGHTS = ('META-INF/rights.xml', 'META-INF/license.lcpl')
FONT_LOCKS = ('http://www.idpf.org/2008/embedding', 'http://ns.adobe.com/pdf/enc#RC')
LANGUAGE = '{http://purl.org/dc/elements/1.1/}language'
CONTENTS = 'application/x-dtbncx+xml'
PAGES = ('application/xhtml+xml', 'text/html')


def damaged():
    return CodedError('err_office_damaged', 'The book is damaged')


class Book:
    def __init__(self, path):
        try:
            self.archive = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as error:
            raise damaged() from error
        try:
            check_size(self.archive)
            self.names = set(self.archive.namelist())
            self.check_locks()
            self.package, self.pages, self.contents = self.manifest()
        except BaseException:
            self.archive.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.archive.close()

    def read(self, name):
        try:
            if self.archive.getinfo(name).file_size > MAX_FILE:
                raise OfficeError('The book has a page that is too large', code='err_document_too_large')
            return self.archive.read(name)
        except (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as error:
            raise damaged() from error

    def check_locks(self):
        locked = any(name in self.names for name in RIGHTS)
        if ENCRYPTION in self.names and not locked:
            methods = [node.get('Algorithm') for node in parse(self.read(ENCRYPTION)).iterfind('.//{*}EncryptedData/{*}EncryptionMethod')]
            locked = any(method not in FONT_LOCKS for method in methods)
        if locked:
            raise CodedError('err_book_locked', 'The book is locked by its publisher')

    def manifest(self):
        root = parse(self.read(CONTAINER)).find('.//{*}rootfile')
        package = root.get('full-path') if root is not None else None
        if not package:
            raise damaged()
        tree, folder = parse(self.read(package)), posixpath.dirname(package)
        items = {node.get('id'): (posixpath.normpath(posixpath.join(folder, unquote(node.get('href') or ''))), node.get('media-type')) for node in tree.iterfind('.//{*}manifest/{*}item')}
        order = [node.get('idref') for node in tree.iterfind('.//{*}spine/{*}itemref')]
        pages = [items[name][0] for name in [*order, *(name for name in items if name not in order)] if name in items and items[name][1] in PAGES]
        contents = [name for name, kind in items.values() if kind == CONTENTS]
        return package, [name for name in dict.fromkeys(pages) if name in self.names], [name for name in dict.fromkeys(contents) if name in self.names]

    def page(self, name):
        data = self.read(name)
        return decoded(data, html_file.declared(data), 'cp1252')

    def language(self, language):
        tree = parse(self.read(self.package))
        found = tree.findall(f'.//{LANGUAGE}')
        if not found or not language:
            return None
        found[0].text = language
        return etree.tostring(tree.getroottree(), xml_declaration=True, encoding='UTF-8')


def extract(path, _options=None):
    segments = []
    with Book(path) as book:
        for name in [*book.pages, *book.contents]:
            segments += html_file.text_segments(book.page(name).text, name, len(segments), '' if name in book.contents else posixpath.basename(name))
    return Content(segments)


def apply(path, segments, target, options=None):
    wanted, language = translations(segments), (options or {}).get('target')
    with Book(path) as book, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as made:
        texts, about = {*book.pages, *book.contents}, book.language(language)
        for item in book.archive.infolist():
            data = book.read(item.filename) if item.filename in texts else about if item.filename == book.package and about else book.archive.read(item)
            if item.filename in texts:
                source = book.page(item.filename)
                data = source.encoded(html_file.text_applied(source.text, item.filename, wanted, language), 'xmlcharrefreplace')
            info = zipfile.ZipInfo(item.filename, item.date_time)
            info.compress_type, info.external_attr = zipfile.ZIP_STORED if item.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED, item.external_attr
            made.writestr(info, data)
