from typing import Any, Dict, Optional

from PIL import Image, ImageOps

from .converter import BaseConverter
from .formats import INPUTS, canonical
from ..utils.exceptions import ConversionError, UnsupportedFormatError

MAX_SIDE = 16384
MAX_PIXELS = 120_000_000
OPAQUE_FORMATS = {'jpg', 'bmp', 'pdf'}
PILLOW_NAMES = {'jpg': 'JPEG', 'tiff': 'TIFF'}
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
READABLE_FORMATS = ('JPEG', 'PNG', 'WEBP', 'GIF', 'BMP', 'TIFF', 'ICO', 'HEIF', 'AVIF', 'JPEG2000')
OUTPUT_FORMATS = {'jpg', 'png', 'webp', 'pdf', 'gif', 'bmp', 'tiff', 'ico'}


def register_heif_support():
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass


def has_transparency(image: Image.Image) -> bool:
    if image.mode in ('RGBA', 'LA', 'PA'):
        return image.getchannel('A').getextrema()[0] < 255
    return 'transparency' in image.info


def open_picture(source) -> Image.Image:
    register_heif_support()
    return Image.open(source, formats=READABLE_FORMATS)


def open_upright(path: str) -> Image.Image:
    with open_picture(path) as source:
        if source.width * source.height > MAX_PIXELS:
            raise ConversionError('The image is too large')
        source.load()
        return ImageOps.exif_transpose(source)


def eight_bit(image: Image.Image) -> Image.Image:
    if not image.mode.startswith(('I', 'F')):
        return image
    high = image.getextrema()[1]
    if image.mode.startswith('I;16') or 255 < high <= 65535:
        scale = 1 / 257
    elif image.mode == 'F' and 0 < high <= 1:
        scale = 255
    else:
        scale = 255 / high if high > 255 else 1
    values = image if image.mode == 'F' else image.convert('I').convert('F')
    result = values.point(lambda value: value * scale + 0.5).convert('L')
    result.info.pop('transparency', None)
    return result


def flatten(image: Image.Image) -> Image.Image:
    image = eight_bit(image)
    if image.mode in ('RGBA', 'LA', 'PA', 'P') or 'transparency' in image.info:
        image = image.convert('RGBA')
        background = Image.new('RGB', image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel('A'))
        return background
    return image if image.mode == 'RGB' else image.convert('RGB')


class ImageConverter(BaseConverter):
    DEFAULT_QUALITY = 90

    def convert(self, input_path: str, output_path: str, output_format: str,
                options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        options = options or {}
        output_format = canonical(output_format)
        if output_format not in OUTPUT_FORMATS:
            raise UnsupportedFormatError(output_format, sorted(OUTPUT_FORMATS))
        try:
            self.report_progress(10)
            image = open_upright(input_path)
            self.report_progress(40)
            if self.is_cancelled:
                return None
            profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
            image = self._prepare(self._apply_options(image, options), output_format)
            self.report_progress(70)
            if output_format == 'ico':
                self._save_ico(image, output_path)
            else:
                image.save(output_path, **self._save_options(output_format, options, profile))
            self.report_progress(100)
            return output_path
        except ConversionError:
            raise
        except Exception as e:
            raise ConversionError(f'Image conversion failed: {e}')

    @staticmethod
    def _side(options: Dict[str, Any], key: str) -> Optional[int]:
        value = options.get(key)
        if value in (None, ''):
            return None
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ConversionError(f'Invalid value for {key}')
        if not 1 <= value <= MAX_SIDE:
            raise ConversionError(f'{key} must be between 1 and {MAX_SIDE}')
        return value

    def _apply_options(self, image: Image.Image, options: Dict[str, Any]) -> Image.Image:
        width, height, limit = (self._side(options, key) for key in ('width', 'height', 'max_dimension'))
        size = image.size
        if width and height:
            size = (width, height)
        elif width:
            size = (width, max(1, round(image.height * width / image.width)))
        elif height:
            size = (max(1, round(image.width * height / image.height)), height)
        if limit and max(size) > limit:
            ratio = limit / max(size)
            size = (max(1, round(size[0] * ratio)), max(1, round(size[1] * ratio)))
        if size[0] * size[1] > MAX_PIXELS:
            raise ConversionError('The requested size is too large')
        if size != image.size:
            if image.mode == 'P':
                image = image.convert('RGBA')
            image = image.resize(size, Image.Resampling.LANCZOS)
        if options.get('rotate'):
            try:
                angle = float(options['rotate']) % 360
            except (TypeError, ValueError):
                raise ConversionError('Invalid value for rotate')
            image = image.rotate(angle, expand=True)
        return image

    @staticmethod
    def _prepare(image: Image.Image, output_format: str) -> Image.Image:
        if output_format in OPAQUE_FORMATS:
            return flatten(image)
        if output_format == 'ico':
            return eight_bit(image).convert('RGBA')
        if output_format in ('webp', 'gif') or output_format == 'png' and image.mode == 'F':
            image = eight_bit(image)
        if output_format != 'tiff' and image.mode in ('CMYK', 'YCbCr', 'LAB', 'HSV'):
            return image.convert('RGB')
        if output_format in ('webp', 'gif') and image.mode not in ('RGB', 'RGBA', 'P', 'L'):
            return image.convert('RGBA' if has_transparency(image) else 'RGB')
        return image

    def _save_options(self, output_format: str, options: Dict[str, Any], profile) -> Dict[str, Any]:
        save_options: Dict[str, Any] = {'format': PILLOW_NAMES.get(output_format, output_format.upper())}
        if output_format in ('jpg', 'webp'):
            try:
                quality = int(options.get('quality') or self.DEFAULT_QUALITY)
            except (TypeError, ValueError):
                raise ConversionError('Invalid value for quality')
            save_options['quality'] = min(100, max(1, quality))
        if output_format == 'webp':
            save_options['method'] = 4
        if output_format in ('png', 'gif'):
            save_options['optimize'] = True
        if profile and output_format in ('jpg', 'png', 'webp', 'tiff'):
            save_options['icc_profile'] = profile
        return save_options

    @staticmethod
    def _save_ico(image: Image.Image, output_path: str) -> None:
        side = min(256, max(image.size))
        scaled = ImageOps.contain(image, (side, side), Image.Resampling.LANCZOS)
        square = Image.new('RGBA', (side, side), (0, 0, 0, 0))
        square.paste(scaled, ((side - scaled.width) // 2, (side - scaled.height) // 2))
        sizes = [size for size in ICO_SIZES if size[0] <= side] or [(side, side)]
        square.save(output_path, format='ICO', sizes=sizes)

    @staticmethod
    def get_supported_input_formats() -> set:
        return set(INPUTS['image'])

    @staticmethod
    def get_supported_output_formats() -> set:
        return set(OUTPUT_FORMATS)
