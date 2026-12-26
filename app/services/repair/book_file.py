import posixpath
import re
import zipfile
from html import escape
from urllib.parse import quote, unquote

from lxml import etree

from .inflate import CUT, DOUBTFUL, WHOLE
from .xml_mend import parser, rooted, saved, strict

CONTAINER = 'META-INF/container.xml'
PAGES = ('.xhtml', '.html', '.htm')
KINDS = {
    'xhtml': 'application/xhtml+xml', 'html': 'application/xhtml+xml', 'htm': 'application/xhtml+xml', 'css': 'text/css', 'ncx': 'application/x-dtbncx+xml', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
    'png': 'image/png', 'gif': 'image/gif', 'svg': 'image/svg+xml', 'webp': 'image/webp', 'ttf': 'font/ttf', 'otf': 'font/otf', 'woff': 'font/woff', 'woff2': 'font/woff2',
}
LOCKS = ('META-INF/rights.xml', 'META-INF/license.lcpl', 'META-INF/sinf.xml')


def page_data(data):
    data = data.decode('utf-8', 'replace').encode('utf-8') if b'encoding=' not in data[:100] or b'utf-8' in data[:100].lower() else data
    try:
        etree.fromstring(re.sub(rb'<!DOCTYPE[^>]*>', b'', data, flags=re.I), parser())
        return data
    except (etree.XMLSyntaxError, ValueError):
        pass
    try:
        root = etree.fromstring(data, etree.HTMLParser(encoding='utf-8', no_network=True))
    except (etree.XMLSyntaxError, ValueError):
        return None
    if root is None or root.tag != 'html':
        return None
    root.set('xmlns', 'http://www.w3.org/1999/xhtml')
    for item in root.iter():
        for key in [key for key in item.attrib if ':' in key and not key.startswith('xml:') or key == 'xmlns' and item is not root]:
            del item.attrib[key]
    data = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
    return data if strict(re.sub(rb'<!DOCTYPE[^>]*>', b'', data, flags=re.I)) is not None else None


def has_text(data):
    root = etree.fromstring(re.sub(rb'<!DOCTYPE[^>]*>', b'', data, flags=re.I), parser())
    body = root.find('.//{*}body')
    return body is not None and (bool(''.join(body.itertext()).strip()) or body.find('.//{*}img') is not None)


def new_outline(files, title):
    items, order = [], []
    for number, name in enumerate(files):
        kind = KINDS.get(name.rsplit('.', 1)[-1].lower())
        if kind:
            items.append(f'<item id="i{number}" href="{escape(quote(name))}" media-type="{kind}"/>')
            if name.lower().endswith(PAGES) and not re.search(r'(?:^|/)(?:nav|toc)\.x?html?$', name, re.I):
                order.append(f'<itemref idref="i{number}"/>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">{escape(title)}</dc:identifier><dc:title>{escape(title)}</dc:title><dc:language>und</dc:language></metadata>'
        f'<manifest>{"".join(items)}</manifest><spine>{"".join(order)}</spine></package>'
    ).encode()


def repair_book(parts, target, title, notes):
    files, cut, unsure = {}, 0, False
    for name, part in parts.parts.items():
        if '..' in name.split('/') or name.startswith('/') or part.state != WHOLE and not name.lower().endswith((*PAGES, '.opf')):
            continue
        data = parts.read(name)
        if name.lower().endswith(PAGES):
            data = page_data(data)
            if data is None or part.state == CUT and not has_text(data):
                continue
            cut += part.state not in (WHOLE, DOUBTFUL)
            unsure = unsure or part.state == DOUBTFUL
        elif name.lower().endswith(('.opf', '.ncx')) or name == CONTAINER:
            mend = rooted(data, part.state == CUT)
            if mend.root is None or mend.fixes and name.lower().endswith('.opf'):
                continue
            data = saved(mend.root) if mend.fixes else data
        files[name] = data
    pages = [name for name in files if name.lower().endswith(PAGES)]
    if not pages:
        return False
    outline = next((name for name in files if name.lower().endswith('.opf')), None)
    lost = []
    if outline:
        root, folder = etree.fromstring(files[outline], parser()), posixpath.dirname(outline)
        gone = set()
        for item in list(root.iterfind('.//{*}manifest/{*}item')):
            name = posixpath.normpath(posixpath.join(folder, unquote(item.get('href') or '')))
            if name not in files:
                gone.add(item.get('id'))
                lost += [name] if name.lower().endswith(PAGES) else []
                item.getparent().remove(item)
        for item in [item for item in root.iterfind('.//{*}spine/{*}itemref') if item.get('idref') in gone]:
            item.getparent().remove(item)
        if gone:
            files[outline] = saved(root)
    else:
        outline = 'recovered.opf'
        files[outline] = new_outline(list(files), title)
        notes.add('note_repair_book_order')
    if CONTAINER not in files or outline == 'recovered.opf':
        files[CONTAINER] = f'<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="{escape(outline)}" media-type="application/oebps-package+xml"/></rootfiles></container>'.encode()
    files.pop('mimetype', None)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('mimetype', 'application/epub+zip', zipfile.ZIP_STORED)
        for name, data in files.items():
            archive.writestr(name, data)
    notes.add('note_repair_chapters', len(pages))
    notes.add('note_repair_chapters_cut', cut)
    notes.add('note_repair_chapters_lost', len(lost), names=', '.join(posixpath.basename(name) for name in lost[:8]))
    if unsure:
        notes.add('note_repair_text_unsure')
    return True
