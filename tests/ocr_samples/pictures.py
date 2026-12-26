import cv2
import numpy

VARIANTS = ('clean', 'photo', 'weak')
PHOTO_WIDTH, PHOTO_HEIGHT = 2400, 3200


def rendered(page, dpi):
    pixels = page.get_pixmap(dpi=dpi, alpha=False)
    return cv2.cvtColor(numpy.frombuffer(pixels.samples, numpy.uint8).reshape(pixels.height, pixels.width, 3), cv2.COLOR_RGB2BGR)


def photographed(picture, dice):
    height, width = picture.shape[:2]
    down, across = numpy.mgrid[0:PHOTO_HEIGHT, 0:PHOTO_WIDTH].astype(numpy.float32)
    grain = numpy.sin(down / 23 + numpy.sin(across / 310) * 4) * 9
    corners = numpy.float32([[200, 210], [2170, 260], [2200, 2960], [170, 2900]]) + dice.uniform(-70, 70, (4, 2)).astype(numpy.float32)
    matrix = cv2.getPerspectiveTransform(numpy.float32([[0, 0], [width, 0], [width, height], [0, height]]), corners)
    size = (PHOTO_WIDTH, PHOTO_HEIGHT)
    paper = cv2.warpPerspective(picture, matrix, size, flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(numpy.full((height, width), 255, numpy.uint8), matrix, size) > 127
    shade = numpy.ones((PHOTO_HEIGHT, PHOTO_WIDTH), numpy.float32)
    cv2.fillPoly(shade, [numpy.array([[1500, PHOTO_HEIGHT], [PHOTO_WIDTH, 1500], [PHOTO_WIDTH, PHOTO_HEIGHT]])], 0.65)
    light = cv2.GaussianBlur(shade, (0, 0), 90) * (1.02 - 0.28 * across / PHOTO_WIDTH - 0.12 * down / PHOTO_HEIGHT)
    layers = []
    for channel, (desk, tint) in enumerate(((62, 0.93), (88, 0.99), (122, 1.02))):
        layer = numpy.where(mask, paper[:, :, channel].astype(numpy.float32) * 0.93, desk + grain) * light * tint
        layer = cv2.GaussianBlur(layer, (0, 0), 1.2) + dice.normal(0, 6, layer.shape).astype(numpy.float32)
        layers.append(numpy.clip(layer, 0, 255).astype(numpy.uint8))
    return cv2.merge(layers)


def weakened(picture, dice):
    height, width = picture.shape[:2]
    pale = 163 + (picture.astype(numpy.float32) - 128) * 0.42
    turned = cv2.warpAffine(pale, cv2.getRotationMatrix2D((width / 2, height / 2), float(dice.uniform(-0.9, 0.9)), 1), (width, height), borderValue=(215, 215, 215))
    return numpy.clip(cv2.GaussianBlur(turned, (0, 0), 0.7) + dice.normal(0, 8, turned.shape), 0, 255).astype(numpy.uint8)


def write(page, variant, path, seed=0, dots=200):
    dice = numpy.random.default_rng(seed)
    if variant == 'photo':
        picture, quality = photographed(rendered(page, 200), dice), 82
    elif variant == 'weak':
        picture, quality = weakened(rendered(page, 100), dice), 30
    else:
        picture, quality = rendered(page, dots), 92
    with open(path, 'wb') as handle:
        handle.write(cv2.imencode('.jpg', picture, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes())
