import os
from typing import Any, Dict, Iterator, Optional

from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
from PIL.TiffImagePlugin import AppendingTiffWriter

from . import image_pdf
from .converter import BaseConverter
from .formats import INPUTS, canonical
from ..utils.exceptions import ConversionError, UnsupportedFormatError

MAX_SIDE = 16384
MAX_PIXELS = 120_000_000
OPAQUE_FORMATS = {'jpg', 'bmp'}
PILLOW_NAMES = {'jpg': 'JPEG', 'tiff': 'TIFF'}
MAX_ANIMATION_PIXELS = 250_000_000
MAX_PAGES = 2000
KEPT_TAGS = (270, 271, 272, 305, 306, 315, 33432)
KEPT_FOLDERS = (0x8769, 0x8825)
SIZE_TAGS = (0xA002, 0xA003)
ORIENTATION = 0x0112
PSD_VERSION = 1057
EXIF_FORMATS = {'jpg', 'png', 'webp', 'tiff'}
PAGED_SOURCES = {'TIFF', 'HEIF'}
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
READABLE_FORMATS = ('JPEG', 'PNG', 'WEBP', 'GIF', 'BMP', 'TIFF', 'ICO', 'HEIF', 'AVIF', 'JPEG2000', 'PSD')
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
    try:
        picture = Image.open(source, formats=READABLE_FORMATS)
    except UnidentifiedImageError:
        if not is_layered(source):
            raise
        return deep_layers(source)
    return whole_layers(picture) if picture.format == 'PSD' else picture


def is_layered(source) -> bool:
    if hasattr(source, 'getvalue'):
        return source.getvalue()[:4] == b'8BPS'
    if not isinstance(source, (str, os.PathLike)):
        return False
    with open(source, 'rb') as handle:
        head = handle.read(26)
    return head[:4] == b'8BPS' and int.from_bytes(head[14:18], 'big') * int.from_bytes(head[18:22], 'big') <= MAX_PIXELS


def deep_layers(source) -> Image.Image:
    import pymupdf
    try:
        pixels = pymupdf.Pixmap(source if isinstance(source, (str, os.PathLike)) else source.getvalue())
        if pixels.colorspace.n != 3:
            pixels = pymupdf.Pixmap(pymupdf.csRGB, pixels)
    except Exception as error:
        raise UnidentifiedImageError('The image could not be read') from error
    whole = Image.frombytes('RGBA' if pixels.alpha else 'RGB', (pixels.width, pixels.height), pixels.samples)
    whole.format, whole.filename = 'PSD', source if isinstance(source, str) else ''
    return whole


def whole_layers(source: Image.Image) -> Image.Image:
    made = dict((number, data) for number, _name, data in getattr(source, 'resources', []) if isinstance(data, bytes)).get(PSD_VERSION, b'')
    if len(made) > 4 and not made[4]:
        source.close()
        raise ConversionError('The file has only layers', code='err_psd_layers')
    if source.width * source.height > MAX_PIXELS:
        source.close()
        raise ConversionError('The image is too large')
    with source:
        whole = source.copy()
    whole.format, whole.filename = 'PSD', getattr(source, 'filename', '')
    return whole


def upright(source: Image.Image) -> Image.Image:
    if source.width * source.height > MAX_PIXELS:
        raise ConversionError('The image is too large')
    source.load()
    return ImageOps.exif_transpose(source)


def open_upright(path: str) -> Image.Image:
    with open_picture(path) as source:
        return upright(source)


def kept_exif(source: Image.Image) -> Optional[Image.Exif]:
    found, kept = source.getexif(), Image.Exif()
    for tag in KEPT_TAGS:
        if found.get(tag):
            kept[tag] = found[tag]
    for folder in KEPT_FOLDERS:
        values = {key: value for key, value in found.get_ifd(folder).items() if value not in (None, b'', '') and key not in SIZE_TAGS}
        if values:
            kept[folder] = values
    return kept if len(kept) else None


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


class LaterFrames:
    def __init__(self, converter, source, options, count):
        self.converter = converter
        self.source = source
        self.options = options
        self.count = count
        self.n_frames = count - 1
        self.frame = None

    def seek(self, index: int) -> None:
        if self.converter.is_cancelled:
            raise InterruptedError
        self.source.seek(index + 1)
        self.frame, _ = self.converter._ready(upright(self.source).convert('RGBA'), 'webp', self.options)
        self.converter.report_progress(10 + int((index + 2) / self.count * 85))

    def __getattr__(self, name):
        return getattr(self.frame, name)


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
            with open_picture(input_path) as source:
                done = self._save(source, output_path, output_format, options)
            if not done:
                return None
            self.report_progress(100)
            return output_path
        except ConversionError:
            raise
        except Exception as e:
            damaged = isinstance(e, (UnidentifiedImageError, SyntaxError)) or 'truncated' in str(e) or 'broken data stream' in str(e)
            raise ConversionError(f'Image conversion failed: {e}', code='err_image_damaged' if damaged else None)

    def _save(self, source, output_path, output_format, options) -> bool:
        frames = min(getattr(source, 'n_frames', 1), MAX_PAGES)
        paged = source.format in PAGED_SOURCES
        exif = kept_exif(source)
        if exif is not None and output_format not in EXIF_FORMATS:
            self.note('note_metadata')
        if frames > 1 and paged and output_format == 'tiff':
            return self._save_pages(source, frames, output_path, options)
        if frames > 1 and not paged and output_format in ('gif', 'webp') and source.width * source.height * frames <= MAX_ANIMATION_PIXELS:
            return self._save_animation(source, output_path, output_format, options)
        if output_format == 'pdf' and paged:
            return self._save_pdf(source, frames, output_path, options)
        if frames > 1:
            self.note('note_pages' if paged else 'note_frames', frames - 1)
        if output_format == 'pdf':
            return self._save_pdf(source, 1, output_path, options)
        image = upright(source)
        self.report_progress(40)
        if self.is_cancelled:
            return False
        image, saving = self._ready(image, output_format, options)
        self.report_progress(70)
        if output_format == 'ico':
            self._save_ico(image, output_path)
            return True
        if exif is not None and output_format in EXIF_FORMATS:
            saving['exif'] = exif
        image.save(output_path, **saving)
        return True

    def _ready(self, image, output_format, options):
        profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
        return self._prepare(self._apply_options(image, options), output_format), self._save_options(output_format, options, profile)

    def _frames(self, source, frames) -> Iterator[Image.Image]:
        for number, frame in enumerate(ImageSequence.Iterator(source)):
            if number == frames or self.is_cancelled:
                return
            yield upright(frame)
            self.report_progress(10 + int((number + 1) / frames * 85))

    def _save_pages(self, source, frames, output_path, options) -> bool:
        with open(output_path, 'w+b') as handle:
            self._write_tiff(handle, self._frames(source, frames), options)
        return not self.is_cancelled

    def _save_pdf(self, source, frames, output_path, options) -> bool:
        import pymupdf
        path, source_format = source.filename, source.format
        orientation = source.getexif().get(ORIENTATION, 1)
        budget = os.path.getsize(path) / frames
        with pymupdf.open() as doc:
            for page in self._frames(source, frames):
                image = self._apply_options(page, options)
                data = image_pdf.original(path, source, orientation) if image is page and frames == 1 else None
                if data:
                    image_pdf.add_page(doc, data, image.size, image_pdf.TURNS[orientation])
                else:
                    plain = image if image.mode in ('1', 'L') and 'transparency' not in image.info else flatten(image)
                    profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
                    image_pdf.add_page(doc, image_pdf.packed(plain, source_format, budget, profile), plain.size)
            if self.is_cancelled:
                return False
            doc.set_metadata({'title': os.path.splitext(os.path.basename(output_path))[0]})
            doc.save(output_path, garbage=1, deflate=True)
        return True

    def _write_tiff(self, handle, pages, options) -> None:
        with AppendingTiffWriter(handle) as target:
            for page in pages:
                image, saving = self._ready(page, 'tiff', options)
                image.save(target, **saving)
                target.newFrame()

    def _save_animation(self, source, output_path, output_format, options) -> bool:
        if output_format == 'webp':
            return self._save_long_animation(source, output_path, options)
        images, times, saving = [], [], {}
        loop = source.info.get('loop', None if output_format == 'gif' else 1)
        for frame in self._frames(source, source.n_frames):
            times.append(int(frame.info.get('duration') or 100))
            image, saving = self._ready(frame.convert('RGBA'), output_format, options)
            images.append(image)
        if self.is_cancelled:
            return False
        extra = {'loop': loop} if loop is not None else {}
        if output_format == 'gif':
            extra['disposal'] = 2
        images[0].save(output_path, save_all=True, append_images=images[1:], duration=times, **extra, **saving)
        return True

    def _save_long_animation(self, source, output_path, options) -> bool:
        times = [int(frame.info.get('duration') or 100) for frame in ImageSequence.Iterator(source)]
        source.seek(0)
        first, saving = self._ready(upright(source).convert('RGBA'), 'webp', options)
        rest = LaterFrames(self, source, options, len(times))
        try:
            first.save(output_path, save_all=True, append_images=[rest], duration=times, loop=source.info.get('loop', 1), **saving)
        except InterruptedError:
            return False
        return True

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
