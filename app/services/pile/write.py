import hashlib
import os
import unicodedata
import zipfile

import pymupdf

from ...utils.exceptions import CodedError
from ...utils.file_handler import clean_filename
from ..ocr import OCRService
from ..pdf_tools import PdfTools, page_runs
from .names import tidy

PICTURE_FILTERS = ('DCT', 'JPX', 'CCITT', 'JBIG2')


def wrong(reason):
    return CodedError('err_pile_pages', f'The pages do not add up: {reason}')


def checked_state(state, count):
    groups, trash, turns = (state.get(name) for name in ('groups', 'trash', 'turns')) if isinstance(state, dict) else (None, None, None)
    if not isinstance(groups, list) or not isinstance(trash, list) or not isinstance(turns, dict):
        raise CodedError('err_pile_state', 'This arrangement cannot be saved')
    if not all(isinstance(group, dict) and isinstance(group.get('name'), str) and isinstance(group.get('pages'), list) and group['pages'] for group in groups):
        raise CodedError('err_pile_state', 'This arrangement cannot be saved')
    used = [page for group in groups for page in group['pages']] + trash
    if not all(type(page) is int for page in used) or sorted(used) != list(range(count)):
        raise wrong(f'{len(used)} of {count}')
    if not all(page.isdigit() and int(page) < count and turn in (0, 90, 180, 270) and type(turn) is int for page, turn in turns.items()):
        raise CodedError('err_pile_state', 'This arrangement cannot be saved')
    return {
        'groups': [{'name': tidy(group['name']), 'pages': group['pages'], 'named': group.get('named') is True} for group in groups],
        'trash': trash, 'turns': {page: turn for page, turn in turns.items() if turn},
    }


def file_names(groups, word):
    names, seen = [], set()
    for number, group in enumerate(groups, 1):
        stem = unicodedata.normalize('NFC', tidy(group['name'])) or f'{word} {number}'
        name, copy = clean_filename(f'{stem}.pdf'), 2
        while name.casefold() in seen:
            name, copy = clean_filename(f'{stem} ({copy}).pdf'), copy + 1
        seen.add(name.casefold())
        names.append(name)
    return names


def picture_print(doc, xref):
    kind, value = doc.xref_get_key(xref, 'Filter')
    raw = kind == 'name' and any(name in value for name in PICTURE_FILTERS)
    return hashlib.sha256(doc.xref_stream_raw(xref) if raw else doc.xref_stream(xref) or b'').hexdigest()


def page_print(doc, index, with_text=True):
    page = doc[index]
    pictures = sorted(picture_print(doc, xref) for xref in {image[0] for image in page.get_images()})
    return pictures, (page.get_text() if with_text else ''), len(page.get_drawings()), [round(side) for side in page.mediabox]


def write_group(stack, group, turns, path, layer, font):
    with pymupdf.open() as made:
        for start, end in page_runs(group['pages']):
            made.insert_pdf(stack, from_page=start, to_page=end)
        for page, index in zip(made, group['pages'], strict=True):
            if layer.get(str(index)):
                OCRService._place_lines(page, [(text, pymupdf.Point(ends[:2]), pymupdf.Point(ends[2:]), height) for text, ends, height in layer[str(index)] if text], font)
            if turns.get(str(index)):
                page.set_rotation((page.rotation + turns[str(index)]) % 360)
        made.set_metadata({'title': group['name']})
        PdfTools.save(made, path)


def verify_group(stack, group, turns, path, layer):
    with pymupdf.open(path) as made:
        if made.page_count != len(group['pages']):
            raise wrong(f'{made.page_count} of {len(group["pages"])}')
        for place, index in enumerate(group['pages']):
            plain = not layer.get(str(index))
            turned = (stack[index].rotation + turns.get(str(index), 0)) % 360 == made[place].rotation
            if not turned or page_print(stack, index, plain) != page_print(made, place, plain):
                raise wrong(f'page {index + 1} differs')
        return made.page_count


def write_all(source, state, folder, title, word, context, layer=None):
    layer, saved, paths = layer or {}, 0, []
    font = pymupdf.Font('helv')
    with pymupdf.open(source) as stack:
        state = checked_state(state, stack.page_count)
        if not state['groups']:
            raise CodedError('err_pile_empty', 'There is nothing to save')
        names = file_names(state['groups'], word)
        for number, (group, name) in enumerate(zip(state['groups'], names, strict=True)):
            context.check()
            path = os.path.join(folder, f'{number}.pdf')
            write_group(stack, group, state['turns'], path, layer, font)
            saved += verify_group(stack, group, state['turns'], path, layer)
            paths.append(path)
            context.report((number + 1) / len(names) * 0.95)
        if saved + len(state['trash']) != stack.page_count:
            raise wrong(f'{saved} + {len(state["trash"])} of {stack.page_count}')
    summary = {'documents': len(names), 'pages': saved, 'removed': len(state['trash']), 'names': names}
    if len(paths) == 1:
        return paths[0], names[0], summary
    target = os.path.join(folder, 'all.zip')
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as archive:
        for path, name in zip(paths, names, strict=True):
            archive.write(path, name)
    with zipfile.ZipFile(target) as archive:
        if archive.namelist() != names or archive.testzip():
            raise wrong('the ZIP is damaged')
    return target, clean_filename(f'{tidy(title)}.zip'), summary
