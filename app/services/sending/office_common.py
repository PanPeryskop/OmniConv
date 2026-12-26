import io
from pathlib import PurePosixPath

from lxml import etree

from ...utils.exceptions import CodedError
from ..image import eight_bit, open_picture
from ..translation.package import RELS, local
from . import pictures
from .core import Found, short
from .office_file import PATH_RE, R, TOP, named, remove_node, rels_of, without_folder

CORE = {
    'creator': 'author', 'lastModifiedBy': 'last_author', 'title': 'title', 'subject': 'subject', 'keywords': 'keywords', 'description': 'description', 'category': 'keywords',
    'created': 'created', 'modified': 'modified', 'lastPrinted': 'printed', 'contentStatus': 'other',
}
APP = {'Company': 'company', 'Manager': 'manager', 'Application': 'program', 'Template': 'template', 'HyperlinkBase': 'other'}
APP_QUIET = ('TotalTime', 'AppVersion')
PLAIN_TEMPLATES = ('normal', 'normal.dotm', 'normal.dot', 'office theme')
QUIET = ('program', 'created', 'modified', 'printed', 'template')
RASTER = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.gif', '.webp')
INNER = ('metadata', 'gps', 'camera', 'thumbnail', 'extra')
QUIET_CUSTOM = ('Sources', 'CoverPageProperties', 'FormTemplates')
TEXT_NODES = ('t', 'v', 'delText', 'text', 'definedName', 'f')
LINK_PARTS = ('/externallinks/', 'xl/connections.xml')
SPAN = 100000
MAX_PIXELS = 120_000_000


def core_of(book):
    return next((target for _key, target in book.linked(TOP, 'core-properties')), None)


def app_of(book):
    return next((target for _key, target in book.linked(TOP, 'extended-properties')), None)


def date_text(value):
    return value[:16].replace('T', ' ')


def look_details(book, found):
    for part, names in ((core_of(book), CORE), (app_of(book), APP)):
        for node in book.tree(part) if part else ():
            label, text = names.get(local(node)), ' '.join((node.text or '').split())
            if not label or not text or label == 'template' and text.lower() in PLAIN_TEMPLATES:
                continue
            found.add('metadata', date_text(text) if label in ('created', 'modified', 'printed') else text, label=label, secret=label not in QUIET)
    if book.linked(TOP, 'thumbnail'):
        found.add('thumbnail', label='page_picture')
    for _key, part in book.linked(TOP, 'custom-properties'):
        for node in book.tree(part):
            found.add('custom', f'{node.get("name")}: {" ".join(node.itertext()).strip()}', label='property')
            found.remember('custom', ' '.join(node.itertext()))
    for _key, part in book.linked(TOP, 'classificationlabels'):
        found.add('custom', label='label')


def clear_details(book, chosen):
    if 'metadata' in chosen:
        for part, names in ((core_of(book), CORE), (app_of(book), (*APP, *APP_QUIET))):
            for node in list(book.tree(part)) if part else ():
                if local(node) in names or local(node) in ('revision', 'identifier', 'version', 'language'):
                    remove_node(node)
                    book.touch(part)
    if 'thumbnail' in chosen:
        book.unlink(TOP, lambda _key, kind, _target: kind == 'thumbnail')
    if 'custom' in chosen:
        book.unlink(TOP, lambda _key, kind, _target: kind in ('custom-properties', 'classificationlabels'))


def forget_titles(book):
    part = app_of(book)
    for node in named(book.tree(part), 'TitlesOfParts', 'HeadingPairs') if part else ():
        remove_node(node)
        book.touch(part)


def custom_parts(book, main):
    for key, part in book.linked(main, 'customXml'):
        root = book.tree(part)
        text = ' '.join(''.join(root.itertext()).split())
        if local(root) in QUIET_CUSTOM and not text:
            continue
        yield key, part, text or short(local(root))


def look_custom(book, main, found):
    for _key, _part, text in custom_parts(book, main):
        found.add('custom', text, label='private', secret=False)


def clear_custom(book, main):
    keys = {key for key, _part, _text in custom_parts(book, main)}
    book.unlink(main, lambda key, _kind, _target: key in keys)


def small_parts(book):
    for name in book.reached():
        for part in (name, rels_of(name)):
            low = part.lower()
            if part and book.has(part) and low.endswith(('.xml', '.rels', '.vml')) and part not in book.streamed and '/theme/' not in low:
                yield part


def path_spots(book):
    for part in small_parts(book):
        if any(name in part.lower() for name in LINK_PARTS):
            continue
        try:
            root = book.tree(part)
        except CodedError:
            continue
        for node in root.iter():
            if not isinstance(node.tag, str):
                continue
            for key, value in node.attrib.items():
                if (':' in value or value.startswith('\\\\')) and PATH_RE.search(value):
                    yield part, node, key, value
            if local(node) not in TEXT_NODES and node.text and PATH_RE.search(node.text):
                yield part, node, None, node.text


def look_paths(book, found):
    seen = set()
    for _part, _node, _key, value in path_spots(book):
        for match in PATH_RE.finditer(value):
            path = match[0].strip()
            if path not in seen:
                seen.add(path)
                found.add('paths', path, label='path')


def clear_paths(book):
    for part, node, key, value in list(path_spots(book)):
        cleaned = PATH_RE.sub(lambda match: without_folder(match[0]) or '-', value)
        if key is None:
            node.text = cleaned
        else:
            node.set(key, cleaned)
        book.touch(part)


def media_of(book):
    return sorted(name for name in book.reached() if name.lower().endswith(RASTER) and name not in book.added)


def look_media(book, found, place=lambda name: {}):
    details = []
    for name in media_of(book):
        inner = Found()
        try:
            pictures.look(book.read(name), inner)
        except CodedError:
            continue
        if 'gps' in inner.kinds:
            found.add('gps', inner.kinds['gps']['items'][0]['quote'], label='position', secret=False, **place(name))
        details += [item['quote'] for kind in ('metadata', 'camera') for item in inner.kinds.get(kind, {'items': ()})['items'] if item['label'] in ('author', 'camera', 'serial')]
    if details:
        found.add('metadata', ', '.join(dict.fromkeys(details)), label='in_picture', secret=False)


def clear_media(book, chosen):
    kinds = [*(['gps'] if 'gps' in chosen else []), *(['metadata', 'camera', 'thumbnail'] if 'metadata' in chosen else [])]
    for name in media_of(book) if kinds else ():
        data = book.data(name)
        try:
            cleaned = pictures.strip(data, INNER if len(kinds) == 4 else kinds)
        except CodedError:
            continue
        if cleaned != data:
            book.put(name, cleaned)


def crop_of(node):
    crop = next((child for child in node if local(child) == 'srcRect'), None)
    if crop is None:
        return None
    values = [max(0, int(crop.get(side) or 0)) / SPAN for side in ('l', 't', 'r', 'b')]
    return values if any(value > 0.002 for value in values) and values[0] + values[2] < 1 and values[1] + values[3] < 1 else None


def picture_uses(book):
    for part in small_parts(book):
        if part.lower().endswith('.rels') or not book.has(rels_of(part)):
            continue
        targets = {key: target for key, kind, target, outside, _node in book.relations(part) if kind == 'image' and not outside}
        for fill in named(book.tree(part), 'blipFill') if targets else ():
            blip = next((child for child in fill if local(child) == 'blip'), None)
            target = targets.get(blip.get(f'{R}embed')) if blip is not None else None
            if target and book.has(target):
                yield part, fill, blip, target, crop_of(fill)


def look_cropped(book, found, place=lambda name: {}):
    uses = list(picture_uses(book))
    whole = {target for _part, _fill, _blip, target, crop in uses if not crop}
    for part, _fill, _blip, target, crop in uses:
        if crop and target not in whole:
            if target.lower().endswith(RASTER):
                found.add('cropped', label='cropped', share=round(100 * (1 - (1 - crop[0] - crop[2]) * (1 - crop[1] - crop[3]))), **place(part))
            else:
                found.skip('unseen_crop')


def clear_cropped(book):
    done = {}
    for part, fill, blip, target, crop in list(picture_uses(book)):
        if not crop or not target.lower().endswith(RASTER):
            continue
        key = (target, *crop)
        if key not in done:
            cut = cut_picture(book.data(target), crop)
            if cut is None:
                continue
            done[key] = book.attach(f'{PurePosixPath(target).parent}/cut.{cut[1]}', cut[0], f'image/{"jpeg" if cut[1] == "jpg" else "png"}')
        number = add_relation(book, part, 'image', done[key])
        old = blip.get(f'{R}embed')
        blip.set(f'{R}embed', number)
        remove_node(next(child for child in fill if local(child) == 'srcRect'))
        for ext in named(blip, 'imgProps'):
            remove_node(ext.getparent())
        book.touch(part)
        text_keys = {value for node in book.tree(part).iter() if isinstance(node.tag, str) for name, value in node.attrib.items() if name.startswith(R)}
        book.unlink(part, lambda one, _kind, _target, old=old, used=text_keys: one == old and one not in used or _kind == 'hdphoto' and one not in used)


def cut_picture(data, crop):
    try:
        with open_picture(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, 'n_frames', 1) > 1:
                return None
            photo = image.format in ('JPEG', 'MPO')
            left, top, right, bottom = crop
            box = round(left * image.width), round(top * image.height), round((1 - right) * image.width), round((1 - bottom) * image.height)
            if box[2] <= box[0] or box[3] <= box[1]:
                return None
            profile, density = image.info.get('icc_profile'), image.info.get('dpi')
            cut, target = image.crop(box), io.BytesIO()
            extra = {'dpi': density} if density else {}
            if photo:
                cut.save(target, 'JPEG', quality=95, subsampling=0, icc_profile=profile, **extra)
            else:
                eight_bit(cut).save(target, 'PNG', icc_profile=profile, **extra)
            return target.getvalue(), 'jpg' if photo else 'png'
    except (OSError, ValueError, SyntaxError):
        return None


def add_relation(book, part, kind, target):
    root = book.tree(rels_of(part))
    known = {node.get('Id') for node in root}
    number = next(number for number in range(1, 100000) if f'rIdN{number}' not in known)
    node = etree.SubElement(root, f'{RELS}Relationship')
    node.set('Id', f'rIdN{number}')
    node.set('Type', f'http://schemas.openxmlformats.org/officeDocument/2006/relationships/{kind}')
    node.set('Target', f'/{target}')
    book.touch(rels_of(part))
    return f'rIdN{number}'


def chart_books(book):
    for part in small_parts(book):
        if '/charts/' in part.lower() and part.lower().endswith('.xml') and '/_rels/' not in part.lower():
            for key, target in book.linked(part, 'package', 'oleObject'):
                yield part, key, target


def look_chart_books(book, found, place=lambda name: {}):
    for part, _key, target in chart_books(book):
        found.add('embedded', PurePosixPath(target).name, label='chart_data', secret=False, **place(part))


def clear_chart_books(book):
    for part, key, _target in list(chart_books(book)):
        for node in named(book.tree(part), 'externalData'):
            remove_node(node)
        book.touch(part)
        book.unlink(part, lambda one, _kind, _place, key=key: one == key)
