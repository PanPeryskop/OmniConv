import cv2
import numpy

from .models import session
from .pictures import work_size

SIDE = 1024
MEAN = numpy.float32([0.485, 0.456, 0.406])
SPREAD = numpy.float32([0.229, 0.224, 0.225])
EDGE = 1e-4
STRIP = 512
SURE = 0.02
NOTHING = 0.003
WHOLE = 0.97
UNSURE = 0.2
ADDED, REMOVED = 255, 0


def find(colors, model):
    small = cv2.resize(colors, (SIDE, SIDE), interpolation=cv2.INTER_AREA).astype(numpy.float32) / 255
    network = session(model)
    found = network.run(None, {network.get_inputs()[0].name: ((small - MEAN) / SPREAD).transpose(2, 0, 1)[None]})[0].reshape(SIDE, SIDE)
    return 1 / (1 + numpy.exp(-found.astype(numpy.float32)))


def fitting(mask, size):
    return cv2.resize(mask, work_size(size), interpolation=cv2.INTER_LINEAR)


def verdict(mask):
    share = float((mask > 0.5).mean())
    if share < NOTHING:
        return 'nothing'
    if share > WHOLE:
        return 'whole'
    soft = numpy.count_nonzero((mask > 0.1) & (mask < 0.9)) / max(1, numpy.count_nonzero(mask > 0.1))
    return 'unsure' if soft > UNSURE else 'clear'


def rows_of(values, size, top, bottom):
    scale_x, scale_y = values.shape[1] / size[0], values.shape[0] / size[1]
    first = max(0, int((top + 0.5) * scale_y - 0.5) - 1)
    last = min(values.shape[0], int(numpy.ceil((bottom + 0.5) * scale_y - 0.5)) + 2)
    move = numpy.float32([[scale_x, 0, 0.5 * scale_x - 0.5], [0, scale_y, (top + 0.5) * scale_y - 0.5 - first]])
    return cv2.warpAffine(values[first:last], move, (size[0], bottom - top), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


class Edges:
    def __init__(self, colors, mask):
        self.size = colors.shape[1::-1]
        self.mask = mask.astype(numpy.float32)
        reach = max(2, round(max(self.mask.shape) / 400))
        window = (2 * reach + 1, 2 * reach + 1)

        def mean(values):
            return cv2.blur(values, window)
        guide = cv2.resize(colors, self.mask.shape[::-1], interpolation=cv2.INTER_AREA).astype(numpy.float32) / 255
        self.guide_mean, mask_mean = mean(guide), mean(self.mask)
        together = [mean(guide[:, :, channel] * self.mask) - self.guide_mean[:, :, channel] * mask_mean for channel in range(3)]
        rr, rg, rb, gg, gb, bb = [
            mean(guide[:, :, first] * guide[:, :, second]) - self.guide_mean[:, :, first] * self.guide_mean[:, :, second] + (EDGE if first == second else 0)
            for first, second in ((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2))
        ]
        inverse = [gg * bb - gb * gb, gb * rb - rg * bb, rg * gb - gg * rb, rr * bb - rb * rb, rb * rg - rr * gb, rr * gg - rg * rg]
        whole = numpy.maximum(rr * inverse[0] + rg * inverse[1] + rb * inverse[2], EDGE ** 3)
        one, two, three, four, five, six = inverse
        slopes = [
            (one * together[0] + two * together[1] + three * together[2]) / whole,
            (two * together[0] + four * together[1] + five * together[2]) / whole,
            (three * together[0] + five * together[1] + six * together[2]) / whole,
        ]
        base = mask_mean - sum(slope * self.guide_mean[:, :, channel] for channel, slope in enumerate(slopes))
        self.lines = [mean(values) for values in (*slopes, base)]
        around = numpy.ones((4 * reach + 1, 4 * reach + 1), numpy.uint8)
        self.low, self.high = cv2.erode(self.mask, around), cv2.dilate(self.mask, around)

    def alpha(self, colors, top, bottom):
        guide = colors[top:bottom].astype(numpy.float32) / 255
        result = rows_of(self.lines[3], self.size, top, bottom)
        for channel in range(3):
            result += rows_of(self.lines[channel], self.size, top, bottom) * guide[:, :, channel]
        low, high = rows_of(self.low, self.size, top, bottom), rows_of(self.high, self.size, top, bottom)
        result = numpy.clip((result - SURE) / (1 - 2 * SURE), 0, 1)
        result[low > 1 - SURE] = 1
        result[high < SURE] = 0
        return result


def reach_of(size):
    return max(4, round(max(size) / 100))


def shown(colors, mask):
    size = colors.shape[1::-1]
    alpha = Edges(colors, fitting(mask, size)).alpha(colors, 0, size[1])
    front = numpy.where(alpha[:, :, None] == 1, colors, numpy.rint(own_colors(colors, alpha, reach_of(size))).astype(numpy.uint8))
    return numpy.rint(alpha * 255).astype(numpy.uint8), front


def own_colors(colors, alpha, reach):
    image = colors.astype(numpy.float32)
    ahead = image
    for size in (reach, max(2, reach // 12)):
        window = (2 * size + 1, 2 * size + 1)
        weight = cv2.blur(alpha, window)[:, :, None]
        front = cv2.blur(ahead * alpha[:, :, None], window) / numpy.maximum(weight, 1e-4)
        behind = cv2.blur(image * (1 - alpha[:, :, None]), window) / numpy.maximum(1 - weight, 1e-4)
        ahead = numpy.clip(front + alpha[:, :, None] * (image - alpha[:, :, None] * front - (1 - alpha[:, :, None]) * behind), 0, 255)
    return ahead


class Hand:
    def __init__(self, marks, size):
        self.size = size
        self.added, self.removed = [(marks == wanted).astype(numpy.float32) for wanted in (ADDED, REMOVED)]

    def apply(self, alpha, top, bottom):
        added, removed = [rows_of(values, self.size, top, bottom) for values in (self.added, self.removed)]
        return (alpha * (1 - added) + added) * (1 - removed)


def cut_out(photo, mask, color=None, by_hand=None, on_share=lambda _share: None):
    width, height = photo.size
    edges, reach = Edges(photo.colors, fitting(mask, photo.size)), reach_of(photo.size)
    result = numpy.zeros((height, width, 3 if color else 4), numpy.uint8)
    hand = Hand(by_hand, photo.size) if by_hand is not None else None
    for top in range(0, height, STRIP):
        bottom = min(height, top + STRIP)
        first, last = max(0, top - 2 * reach), min(height, bottom + 2 * reach)
        alpha = edges.alpha(photo.colors, first, last)
        if hand:
            alpha = hand.apply(alpha, first, last)
        if photo.alpha is not None:
            alpha *= photo.alpha[first:last].astype(numpy.float32) / 255
        inside = slice(top - first, bottom - first)
        source, level = photo.colors[top:bottom], numpy.rint(alpha[inside] * 255).astype(numpy.uint8)
        soft = (level > 0) & (level < 255)
        part = source.copy()
        if soft.any():
            columns = numpy.flatnonzero(soft.any(axis=0))
            across = slice(max(0, columns[0] - 2 * reach), columns[-1] + 2 * reach + 1)
            own = own_colors(photo.colors[first:last, across], alpha[:, across], reach)[inside]
            part[:, across][soft[:, across]] = numpy.rint(own[soft[:, across]]).astype(numpy.uint8)
        if color:
            share = level[:, :, None].astype(numpy.float32) / 255
            result[top:bottom] = numpy.where(level[:, :, None] == 255, part, numpy.rint(part * share + numpy.float32(color) * (1 - share)).astype(numpy.uint8))
        else:
            part[level == 0] = 0
            result[top:bottom, :, :3], result[top:bottom, :, 3] = part, level
        on_share(bottom / height)
    return result
