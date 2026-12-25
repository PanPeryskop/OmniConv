import cv2
import numpy
from PIL import Image

from ...utils.exceptions import CodedError
from ..image import eight_bit, has_transparency, kept_exif, open_picture, upright

WORK_SIDE = 2048
PLACE = 0x8825
CAMERA = 0x8769
MAKER_NOTE = 0x927C
JPEG_QUALITY = 95
SMALLEST_SIDE = 16


class Photo:
    def __init__(self, path):
        with open_picture(path) as source:
            self.exif = exif_without_place(source)
            image = upright(source)
        self.profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
        if min(image.size) < SMALLEST_SIDE:
            raise CodedError('err_photo_small', 'The picture is too small')
        clear = has_transparency(image)
        pixels = numpy.asarray(eight_bit(image).convert('RGBA' if clear else 'RGB'))
        self.colors = pixels[:, :, :3]
        self.alpha = pixels[:, :, 3] if clear else None

    @property
    def size(self):
        return self.colors.shape[1], self.colors.shape[0]

    def saving(self):
        return {key: value for key, value in (('icc_profile', self.profile), ('exif', self.exif)) if value}


def exif_without_place(source):
    kept = kept_exif(source)
    if kept is None:
        return None
    if PLACE in kept:
        del kept[PLACE]
    camera = kept.get(CAMERA)
    if isinstance(camera, dict):
        kept[CAMERA] = {key: value for key, value in camera.items() if key != MAKER_NOTE}
    return kept if len(kept) else None


def work_size(size, side=WORK_SIDE):
    scale = min(1, side / max(size))
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


def smaller(pixels, size):
    return cv2.resize(pixels, size, interpolation=cv2.INTER_AREA) if size != pixels.shape[1::-1] else pixels


def save(pixels, path, saving):
    image = Image.fromarray(pixels)
    if path.lower().endswith('.jpg'):
        image.save(path, 'JPEG', quality=JPEG_QUALITY, subsampling=0, **saving)
    else:
        image.save(path, 'PNG', compress_level=3, **saving)


def read_gray(path, size=None):
    with Image.open(path, formats=('PNG',)) as image:
        if image.width * image.height > WORK_SIDE ** 2 or (size and image.size != size):
            raise CodedError('err_photo_mask', 'The marked area does not fit this picture')
        return numpy.asarray(image.convert('L'))
