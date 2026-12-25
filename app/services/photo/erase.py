import cv2
import numpy

from ...utils.exceptions import CodedError
from .models import session

SIDE = 512
AROUND = 2
MOST_AREAS = 8
TOO_MUCH = 0.8
SOFT = 3
GRAIN = 0.8
GRAIN_SEED = 7
FROM_MAD = 1.4826


def window_of(box, size):
    left, top, right, bottom = box
    side = max(SIDE, AROUND * max(right - left, bottom - top))
    result = []
    for first, last, whole in ((left, right, size[0]), (top, bottom, size[1])):
        length = min(whole, side)
        start = min(max(0, (first + last - length) // 2), whole - length)
        result.append((start, start + length))
    return result[0][0], result[1][0], result[0][1], result[1][1]


def meets(one, other):
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


def around(boxes):
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def areas(marks, size):
    count, _labels, facts, _middles = cv2.connectedComponentsWithStats(marks)
    scale_x, scale_y = size[0] / marks.shape[1], size[1] / marks.shape[0]
    boxes = [
        (int(left * scale_x), int(top * scale_y), min(size[0], int(numpy.ceil((left + width) * scale_x))), min(size[1], int(numpy.ceil((top + height) * scale_y))))
        for left, top, width, height, _area in facts[1:count].tolist()
    ]
    merged = True
    while merged:
        merged = False
        for number, box in enumerate(boxes):
            other = next((place for place in range(number + 1, len(boxes)) if meets(window_of(box, size), window_of(boxes[place], size))), None)
            if other is not None:
                boxes[number] = around([box, boxes.pop(other)])
                merged = True
                break
    return boxes if len(boxes) <= MOST_AREAS else [around(boxes)]


def marked(marks, size, window):
    left, top, right, bottom = window
    scale_x, scale_y = marks.shape[1] / size[0], marks.shape[0] / size[1]
    move = numpy.float32([[scale_x, 0, (left + 0.5) * scale_x - 0.5], [0, scale_y, (top + 0.5) * scale_y - 0.5]])
    return cv2.warpAffine(marks * numpy.uint8(255), move, (right - left, bottom - top), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE) >= 128


def grain(part, smooth, hole):
    near = cv2.dilate(hole.astype(numpy.uint8), numpy.ones((3, 3), numpy.uint8), iterations=max(4, max(hole.shape) // 20)).astype(bool) & ~hole
    if not near.any():
        return 0
    rest = part[near].astype(numpy.float32) - smooth[near]
    spread = numpy.median(numpy.abs(rest - numpy.median(rest, axis=0)), axis=0) * FROM_MAD
    noise = numpy.random.default_rng(GRAIN_SEED).standard_normal(hole.shape, numpy.float32)
    return cv2.GaussianBlur(noise, (0, 0), 0.6)[:, :, None] * 2 * GRAIN * spread


def filled(part, hole, network):
    height, width = hole.shape
    scale = min(1, SIDE / max(height, width))
    small = max(1, round(width * scale)), max(1, round(height * scale))
    colors = cv2.resize(part, small, interpolation=cv2.INTER_AREA)
    gap = (cv2.resize(hole.astype(numpy.uint8) * 255, small, interpolation=cv2.INTER_AREA) > 0).astype(numpy.uint8)
    gap = cv2.dilate(gap, numpy.ones((3, 3), numpy.uint8))
    if gap.mean() > TOO_MUCH:
        raise CodedError('err_photo_mark_all', 'Almost everything is marked')
    edges = 0, SIDE - small[1], 0, SIDE - small[0]
    image, mask = [cv2.copyMakeBorder(values, *edges, cv2.BORDER_REFLECT_101) for values in (colors, gap)]
    found = network.run(None, {'image': image.astype(numpy.float32).transpose(2, 0, 1)[None] / 255, 'mask': mask.astype(numpy.float32)[None, None]})[0][0]
    found = found.transpose(1, 2, 0)[:small[1], :small[0]]
    result = cv2.resize(found, (width, height), interpolation=cv2.INTER_CUBIC)
    if scale < 1:
        result = result + grain(part, cv2.resize(colors, (width, height), interpolation=cv2.INTER_CUBIC), hole)
    return numpy.rint(numpy.clip(result, 0, 255)).astype(numpy.uint8), 1 / scale


def erase(colors, marks, model, on_share=lambda _share: None):
    size, marks = colors.shape[1::-1], (marks >= 128).astype(numpy.uint8)
    boxes = areas(marks, size)
    if not boxes:
        raise CodedError('err_photo_mark_none', 'Nothing is marked')
    network, patches, largest = session(model), [], 1
    for number, box in enumerate(boxes):
        window = window_of(box, size)
        left, top, right, bottom = window
        hole, part = marked(marks, size, window), colors[top:bottom, left:right]
        made, scale = filled(part, hole, network)
        part[hole] = made[hole]
        patches.append((left, top, numpy.dstack([numpy.where(hole[:, :, None], part, 0), hole.astype(numpy.uint8) * 255]).astype(numpy.uint8)))
        largest = max(largest, scale)
        on_share((number + 1) / len(boxes))
    return patches, largest > SOFT


def lay(colors, patch, left, top):
    height, width = patch.shape[:2]
    if left < 0 or top < 0 or left + width > colors.shape[1] or top + height > colors.shape[0]:
        raise CodedError('err_photo_mask', 'The marked area does not fit this picture')
    hole = patch[:, :, 3] > 0
    colors[top:top + height, left:left + width][hole] = patch[:, :, :3][hole]
