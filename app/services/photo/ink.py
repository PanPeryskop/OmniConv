import cv2
import numpy

from ...utils.exceptions import CodedError
from .pictures import smaller, work_size

ROUGH_SIDE = 400
DARK_TABLE = 0.6
LEAST_SHEET = 0.15
FAINTEST = 0.1
LEAST_INK = 40
SPECK = 0.001
MUCH_INK = 0.25
MARGIN = 0.04
FROM_MAD = 1.4826


def paper_light(colors):
    size = work_size(colors.shape[1::-1], ROUGH_SIDE)
    rough = smaller(colors, size)
    wide = max(9, max(size) // 10) | 1
    paper = cv2.morphologyEx(cv2.medianBlur(rough, 3), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (wide, wide)))
    return cv2.GaussianBlur(paper, (0, 0), wide / 6)


def sheet(paper):
    light = cv2.cvtColor(paper, cv2.COLOR_RGB2GRAY)
    level, _made = cv2.threshold(light, 0, 255, cv2.THRESH_OTSU)
    bright = (light > level).astype(numpy.uint8)
    share = bright.mean()
    everything = numpy.ones_like(bright)
    if not LEAST_SHEET < share < 1 or light[bright == 0].mean() > DARK_TABLE * light[bright == 1].mean():
        return everything
    _count, labels, facts, _middles = cv2.connectedComponentsWithStats(bright)
    largest = (labels == 1 + facts[1:, cv2.CC_STAT_AREA].argmax()).astype(numpy.uint8)
    edges, _tree = cv2.findContours(largest, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    whole = cv2.fillPoly(numpy.zeros_like(largest), edges, 1)
    side = max(9, max(light.shape) // 14) | 1
    return cv2.erode(whole, numpy.ones((side, side), numpy.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=1)


def lift(colors):
    colors = smaller(colors, work_size(colors.shape[1::-1]))
    size = colors.shape[1::-1]
    paper = paper_light(colors)
    inside = cv2.resize(sheet(paper), size, interpolation=cv2.INTER_NEAREST).astype(bool)
    clean = numpy.clip(colors.astype(numpy.float32) / numpy.maximum(cv2.resize(paper, size, interpolation=cv2.INTER_LINEAR).astype(numpy.float32), 1), 0, 1)
    depth = (1 - clean.min(axis=2)) * inside
    middle = numpy.median(depth[inside])
    noise = middle + 5 * FROM_MAD * numpy.median(numpy.abs(depth[inside] - middle))
    dark = depth[depth > max(FAINTEST, noise)]
    if dark.size < LEAST_INK:
        raise CodedError('err_photo_no_ink', 'No writing was found')
    full = float(numpy.percentile(dark, 85))
    low = max(noise, 0.3 * full)
    alpha = numpy.clip((depth - low) / max(0.05, 0.8 * full - low), 0, 1)
    _count, labels, facts, _middles = cv2.connectedComponentsWithStats((alpha > 0).astype(numpy.uint8), connectivity=8)
    sizes = facts[:, cv2.CC_STAT_AREA].copy()
    sizes[0] = 0
    alpha[(sizes < max(6, SPECK * sizes.sum()))[labels]] = 0
    rows, columns = numpy.nonzero(alpha)
    if rows.size < LEAST_INK:
        raise CodedError('err_photo_no_ink', 'No writing was found')
    weight = alpha ** 2
    color = cv2.GaussianBlur(clean * weight[:, :, None], (0, 0), 3) / numpy.maximum(cv2.GaussianBlur(weight, (0, 0), 3), 1e-4)[:, :, None]
    color = numpy.where(alpha[:, :, None] == 1, clean, color)
    edge = round(MARGIN * max(numpy.ptp(rows), numpy.ptp(columns))) + 2
    place = slice(max(0, rows.min() - edge), rows.max() + edge + 1), slice(max(0, columns.min() - edge), columns.max() + edge + 1)
    result = numpy.rint(numpy.dstack([color, alpha])[place] * 255).astype(numpy.uint8)
    result[result[:, :, 3] == 0] = 0
    return result, 'unsure' if (alpha > 0.5).sum() > MUCH_INK * inside.sum() else 'clear'
