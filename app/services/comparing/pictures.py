import pymupdf

from .words import share

PICTURE_AREA = (0.01, 0.85)
PICTURE_SIDE = 24
PICTURE_DIFFERENCE = 10


def picture_look(page, box):
    look = page.get_pixmap(clip=box, matrix=pymupdf.Matrix(PICTURE_SIDE / box.width, PICTURE_SIDE / box.height), colorspace=pymupdf.csGRAY, alpha=False)
    rows = [look.samples[row * look.stride:row * look.stride + PICTURE_SIDE] for row in range(min(PICTURE_SIDE, look.height))]
    return b''.join(row.ljust(PICTURE_SIDE, b'\xff') for row in rows).ljust(PICTURE_SIDE ** 2, b'\xff')


def pictures(doc, check):
    found = []
    for number, page in enumerate(doc):
        check()
        area = abs(page.rect.width * page.rect.height) or 1
        for info in page.get_image_info():
            box = pymupdf.Rect(info['bbox']) & page.cropbox
            if not box.is_empty and PICTURE_AREA[0] < box.width * box.height / area < PICTURE_AREA[1]:
                found.append({'page': number, 'box': share(box, page), 'look': picture_look(page, box), 'shape': box.width / box.height})
    return found


def same_picture(one, other):
    if abs(one['shape'] - other['shape']) > 0.1 * max(one['shape'], other['shape']):
        return False
    return sum(abs(a - b) for a, b in zip(one['look'], other['look'], strict=True)) / PICTURE_SIDE ** 2 < PICTURE_DIFFERENCE


def picture_changes(left, right):
    waiting, gone = list(right), []
    for picture in left:
        twin = next((other for other in waiting if same_picture(picture, other)), None)
        if twin:
            waiting.remove(twin)
        else:
            gone.append(picture)
    return [together(kind, side, found) for kind, side, found in (('picture_removed', 'left', gone), ('picture_added', 'right', waiting)) if found]


def together(kind, side, found):
    places = [{'page': picture['page'], 'box': picture['box']} for picture in found]
    at = {'page': found[0]['page'], 'y': found[0]['box'][1]}
    return {
        'kind': kind, 'before': '', 'after': '', 'context': '', 'following': '', 'left': places if side == 'left' else [], 'right': places if side == 'right' else [], 'left_at': at, 'right_at': at,
        'left_crop': places[0] if side == 'left' else None, 'right_crop': places[0] if side == 'right' else None, 'cell': '', 'span': None, 'count': len(found),
    }
