import logging
import glob
import io
import math
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

from PIL import Image, ImageOps, ImageSequence

from ..utils.processes import start_child, stop_tree
from . import ffmpeg
from .audio import CODECS as AUDIO_CODECS, cover_args
from .image import eight_bit, flatten, has_transparency, kept_exif, open_picture, open_upright
from .pdf_health import lost_pages
from .pdf_privacy import clear_metadata
from .video import MUXERS, PICTURE_SUBTITLES, kept_subtitles, subtitle_codecs

logger = logging.getLogger(__name__)

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
MEGABYTE = 1024 * 1024


class CompressionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class BaseCompressor:
    def __init__(self, progress_callback: Optional[Callable[[int], None]] = None):
        self.progress_callback = progress_callback
        self.is_cancelled = False
        self.info: Dict[str, Any] = {}
        self.notes: List[Dict[str, Any]] = []

    def note(self, code: str, count: int):
        if count > 0:
            self.notes.append({'code': code, 'count': count})

    def report_progress(self, progress: int):
        if self.progress_callback:
            self.progress_callback(min(100, max(0, progress)))

    def cancel(self):
        self.is_cancelled = True

    def keep_original(self, input_path: str, output_path: str, partial: Optional[str] = None) -> str:
        if partial:
            ffmpeg.remove_partial(partial)
        kept = os.path.splitext(output_path)[0] + os.path.splitext(input_path)[1].lower()
        shutil.copyfile(input_path, kept)
        self.info['kept_original'] = True
        self.report_progress(100)
        return kept


def _swap_extension(path: str, extension: str) -> str:
    return f'{os.path.splitext(path)[0]}.{extension}'


class VideoCompressor(BaseCompressor):
    SUPPORTED_FORMATS = {'mp4', 'avi', 'mkv', 'mov', 'webm', 'wmv', 'flv', 'm4v', '3gp', 'mpeg', 'mpg', 'ts', 'mts', 'vob'}
    WIDTHS = (1920, 1600, 1280, 960, 854, 640, 480, 360)
    BITS_PER_PIXEL = 0.045
    CONTAINER_SHARE = 0.985
    MIN_VIDEO_BITRATE = 60_000
    SUBTITLE_SHARE = 0.1
    CONTAINERS = {'m4v': 'mp4'}

    def compress(self, input_path: str, output_path: str, target_size_mb: float,
                 options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        target = target_size_mb * MEGABYTE
        original = os.path.getsize(input_path)
        self.report_progress(3)
        if original <= target:
            return self.keep_original(input_path, output_path)
        try:
            media = ffmpeg.probe(input_path)
        except ffmpeg.FFmpegError as e:
            raise CompressionError('err_compress_failed', f'Video compression failed: {e}')
        if not media['video'] or media['duration'] <= 0:
            raise CompressionError('err_compress_failed', 'The video could not be read')

        duration = media['duration']
        extension = os.path.splitext(output_path)[1].lstrip('.').lower()
        container = self.CONTAINERS.get(extension, extension)
        fitting = kept_subtitles(media['subtitles'], container)

        with tempfile.TemporaryDirectory(prefix='omniconv_video_') as tmp:
            subtitles, subtitle_size = self._subtitles(input_path, fitting, container, target, tmp)
            if self.is_cancelled:
                return None
            total = (target * self.CONTAINER_SHARE - subtitle_size) * 8 / duration
            audio_rate = self._audio_rate(media['audio'], total)
            video_rate = max(self.MIN_VIDEO_BITRATE, total - audio_rate)
            log = os.path.join(tmp, 'pass')
            first = self._video_args(input_path, media, video_rate, log, 1)
            if not self._run([*first, '-an', '-f', 'null', os.devnull], duration, 5, 40, output_path):
                return None
            span = (40, 92)
            for attempt in range(2):
                args = self._video_args(input_path, media, video_rate, log, 2)
                args += ['-map', '0:a:0?', '-c:a', 'aac', '-b:a', str(int(audio_rate or 64_000))]
                if audio_rate < 64_000:
                    args += ['-ac', '1']
                args += self._subtitle_args(subtitles, container)
                if output_path.lower().endswith(('.mp4', '.m4v', '.mov')):
                    args += ['-movflags', '+faststart']
                if not self._run([*args, output_path], duration, *span, output_path):
                    return None
                size = os.path.getsize(output_path)
                if size <= target or video_rate <= self.MIN_VIDEO_BITRATE:
                    break
                video_rate = max(self.MIN_VIDEO_BITRATE, video_rate * target / size * 0.97)
                span = (60, 97)

        if os.path.getsize(output_path) >= original:
            return self.keep_original(input_path, output_path, output_path)
        self.info['target_reached'] = os.path.getsize(output_path) <= target * 1.01
        self.note('note_audio_tracks_small', len(media['audios']) - 1)
        self.note('note_subtitles', len(media['subtitles']) - len(fitting))
        self.note('note_subtitles_big', len(fitting) - len(subtitles))
        self.report_progress(100)
        return output_path

    @staticmethod
    def _subtitle_args(tracks, container) -> List[str]:
        chosen = [part for track in tracks for part in ('-map', f"0:{track['index']}")]
        return [*chosen, *subtitle_codecs(tracks, container)]

    def _subtitles(self, input_path, fitting, container, target, folder):
        written = [track for track in fitting if track['codec'] not in PICTURE_SUBTITLES]
        for tracks in (fitting, written) if len(written) < len(fitting) else (fitting,):
            if not tracks or self.is_cancelled:
                break
            sample = os.path.join(folder, 'subtitles')
            try:
                ffmpeg.run(['-i', input_path, *self._subtitle_args(tracks, container), '-f', MUXERS[container], sample], is_cancelled=lambda: self.is_cancelled)
            except ffmpeg.FFmpegError:
                continue
            if os.path.exists(sample) and os.path.getsize(sample) <= target * self.SUBTITLE_SHARE:
                return tracks, os.path.getsize(sample)
        return [], 0

    @staticmethod
    def _audio_rate(audio, total: float) -> float:
        if not audio:
            return 0
        ceiling = min(128_000, audio['bitrate'] or 128_000)
        return max(24_000, min(ceiling, total * 0.15))

    def _video_args(self, input_path, media, video_rate, log, number) -> List[str]:
        rate = int(video_rate)
        return ['-i', input_path, '-map', '0:V:0', '-vf', self._scale(media['video'], video_rate), '-pix_fmt', 'yuv420p',
                '-c:v', 'libx264', '-preset', 'medium', '-b:v', str(rate), '-maxrate', str(int(rate * 1.5)),
                '-bufsize', str(rate * 2), '-pass', str(number), '-passlogfile', log]

    def _scale(self, video, video_rate: float) -> str:
        width, height = video['width'], video['height']
        if not width or not height:
            return 'scale=trunc(iw/2)*2:trunc(ih/2)*2'
        pixels = video_rate / (min(video['fps'], 60) * self.BITS_PER_PIXEL)
        ideal = math.sqrt(pixels * width / height)
        if ideal >= width * 0.9:
            return 'scale=trunc(iw/2)*2:trunc(ih/2)*2'
        chosen = next((candidate for candidate in self.WIDTHS if candidate <= max(ideal, self.WIDTHS[-1])), self.WIDTHS[-1])
        return f"scale='min({chosen},iw)':-2"

    def _run(self, args, duration, start, end, output_path) -> bool:
        try:
            done = ffmpeg.run(args, duration, lambda share: self.report_progress(int(start + share * (end - start))),
                              lambda: self.is_cancelled)
        except ffmpeg.FFmpegError as e:
            ffmpeg.remove_partial(output_path)
            raise CompressionError('err_compress_failed', f'Video compression failed: {e}')
        if not done:
            ffmpeg.remove_partial(output_path)
        return done

    @staticmethod
    def get_supported_formats() -> set:
        return VideoCompressor.SUPPORTED_FORMATS


class AudioCompressor(BaseCompressor):
    SUPPORTED_FORMATS = {'mp3', 'wav', 'ogg', 'flac', 'm4a', 'aac', 'wma', 'opus', 'aiff', 'ac3'}
    BITRATE_STEPS = (320, 256, 224, 192, 160, 128, 112, 96, 80, 64, 48, 32)
    MONO_BELOW = 64

    def compress(self, input_path: str, output_path: str, target_size_mb: float,
                 options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        target = target_size_mb * MEGABYTE
        original = os.path.getsize(input_path)
        self.report_progress(5)
        if original <= target:
            return self.keep_original(input_path, output_path)
        try:
            media = ffmpeg.probe(input_path)
            if not media['audio'] or media['duration'] <= 0:
                raise CompressionError('err_compress_failed', 'The audio could not be read')
            wanted = target * 8 * 0.98 / media['duration'] / 1000
            bitrate = next((step for step in self.BITRATE_STEPS if step <= wanted), self.BITRATE_STEPS[-1])
            container, codec = AUDIO_CODECS.get(os.path.splitext(output_path)[1].lstrip('.').lower(), AUDIO_CODECS['mp3'])
            args = ['-i', input_path, '-map', '0:a:0', *cover_args(container, media), '-map_metadata', '0', '-c:a', codec, '-b:a', f'{bitrate}k']
            if bitrate < self.MONO_BELOW:
                args += ['-ac', '1', '-ar', '22050']
            done = ffmpeg.run([*args, '-f', container, output_path], media['duration'],
                              lambda share: self.report_progress(8 + int(share * 90)), lambda: self.is_cancelled)
        except ffmpeg.FFmpegError as e:
            ffmpeg.remove_partial(output_path)
            raise CompressionError('err_compress_failed', f'Audio compression failed: {e}')
        if not done:
            ffmpeg.remove_partial(output_path)
            return None
        size = os.path.getsize(output_path)
        if size >= original:
            return self.keep_original(input_path, output_path, output_path)
        self.info['target_reached'] = size <= target * 1.01
        self.report_progress(100)
        return output_path

    @staticmethod
    def get_supported_formats() -> set:
        return AudioCompressor.SUPPORTED_FORMATS


class ScaledFrames:
    def __init__(self, source, scale: float, is_cancelled):
        self.source = source
        self.size = (max(1, int(source.width * scale)), max(1, int(source.height * scale)))
        self.is_cancelled = is_cancelled
        self.n_frames = source.n_frames - 1
        self.frame = None

    def first(self):
        self.seek(-1)
        return self.frame

    def seek(self, index: int) -> None:
        if self.is_cancelled():
            raise InterruptedError
        self.source.seek(index + 1)
        frame = self.source.convert('RGBA')
        self.frame = frame if frame.size == self.size else ImageOps.contain(frame, self.size)

    def __getattr__(self, name):
        return getattr(self.frame, name)


SCALE_RESERVE = 1.2
CLOSE_ENOUGH = 0.95


class ImageCompressor(BaseCompressor):
    SUPPORTED_FORMATS = {'jpg', 'jpeg', 'png', 'gif', 'bmp', 'tiff', 'tif', 'webp', 'ico', 'heic', 'heif', 'avif', 'psd'}
    FORMATS = {'auto', 'jpg', 'png', 'webp'}
    MIN_QUALITY = 40
    MAX_QUALITY = 95
    SCALES = (1.0, 0.85, 0.7, 0.55, 0.45, 0.35, 0.25, 0.18, 0.12)
    PNG_COLORS = (256, 128, 64, 32)

    def compress(self, input_path: str, output_path: str, target_size_mb: float,
                 options: Optional[Dict[str, Any]] = None) -> Optional[str]:
        target = target_size_mb * MEGABYTE
        original = os.path.getsize(input_path)
        wanted = (options or {}).get('image_format') or 'auto'
        if wanted not in self.FORMATS:
            wanted = 'auto'
        source_format = {'.jpeg': 'jpg'}.get(os.path.splitext(input_path)[1].lower(), os.path.splitext(input_path)[1].lower().lstrip('.'))
        self.report_progress(10)
        self.exif = None
        if original <= target and wanted in ('auto', source_format):
            return self.keep_original(input_path, output_path)

        with open_picture(input_path) as probe:
            frames = getattr(probe, 'n_frames', 1) if probe.format in ('GIF', 'WEBP', 'PNG') else 1
        if frames > 1 and wanted in ('auto', 'webp'):
            result = self._compress_animation(input_path, _swap_extension(output_path, 'webp'), target)
        else:
            with open_picture(input_path) as source:
                self.exif = kept_exif(source)
            image = eight_bit(open_upright(input_path))
            transparent = has_transparency(image)
            if wanted == 'auto':
                wanted = 'webp' if transparent or source_format == 'webp' else 'jpg'
            result = self._compress_still(image, transparent, wanted, _swap_extension(output_path, wanted), target)
        if not result:
            return None
        size = os.path.getsize(result)
        if size >= original and os.path.splitext(result)[1].lstrip('.') == source_format:
            return self.keep_original(input_path, output_path, result)
        self.info['target_reached'] = size <= target
        self.report_progress(100)
        return result

    def _compress_still(self, image, transparent, fmt, path, target) -> Optional[str]:
        profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
        base = flatten(image) if fmt == 'jpg' or not transparent else image.convert('RGBA')
        extra = {'icc_profile': profile} if profile else {}
        if self.exif is not None:
            extra['exif'] = self.exif
        smallest = None
        fitting = 1.0
        for step, scale in enumerate(self.SCALES):
            if self.is_cancelled:
                return None
            if scale > fitting and scale != self.SCALES[-1]:
                continue
            picture = base if scale == 1.0 else base.resize(
                (max(1, int(base.width * scale)), max(1, int(base.height * scale))), Image.Resampling.LANCZOS)
            data = self._best_png(picture, target, extra) if fmt == 'png' else self._best_lossy(picture, fmt, target, extra)
            if smallest is None or len(data) < len(smallest):
                smallest = data
            fitting = scale * (target / len(data)) ** 0.5 * SCALE_RESERVE
            self.report_progress(20 + int((step + 1) / len(self.SCALES) * 75))
            if len(smallest) <= target:
                break
        with open(path, 'wb') as handle:
            handle.write(smallest)
        return path

    def _best_lossy(self, image, fmt, target, extra) -> bytes:
        low, high = self.MIN_QUALITY, self.MAX_QUALITY
        fitting = None
        smallest = self._encode(image, fmt, low, extra)
        if len(smallest) > target:
            return smallest
        while low <= high and not self.is_cancelled:
            middle = (low + high) // 2
            data = self._encode(image, fmt, middle, extra)
            if len(data) <= target:
                fitting, low = data, middle + 1
                if len(data) >= target * CLOSE_ENOUGH:
                    break
            else:
                high = middle - 1
        return fitting or smallest

    @staticmethod
    def _encode(image, fmt, quality, extra) -> bytes:
        buffer = io.BytesIO()
        if fmt == 'webp':
            image.save(buffer, 'WEBP', quality=quality, method=4, **extra)
        else:
            image.save(buffer, 'JPEG', quality=quality, optimize=True, progressive=True, **extra)
        return buffer.getvalue()

    def _best_png(self, image, target, extra) -> bytes:
        data = b''
        variants = [image] + [None] * len(self.PNG_COLORS)
        for index, variant in enumerate(variants):
            if variant is None:
                method = Image.Quantize.FASTOCTREE if image.mode == 'RGBA' else Image.Quantize.MEDIANCUT
                variant = image.quantize(self.PNG_COLORS[index - 1], method=method)
            buffer = io.BytesIO()
            variant.save(buffer, 'PNG', optimize=True, **extra)
            if not data or len(buffer.getvalue()) < len(data):
                data = buffer.getvalue()
            if len(data) <= target or self.is_cancelled:
                break
        return data

    def _compress_animation(self, input_path, path, target) -> Optional[str]:
        steps = [(1.0, 80), (1.0, 60), (0.8, 55), (0.6, 50), (0.45, 45), (0.3, 40)]
        with open_picture(input_path) as source:
            durations = [frame.info.get('duration', 100) for frame in ImageSequence.Iterator(source)]
            loop = source.info.get('loop', 0)
            for step, (scale, quality) in enumerate(steps):
                frames = ScaledFrames(source, scale, lambda: self.is_cancelled)
                try:
                    frames.first().save(path, 'WEBP', save_all=True, append_images=[frames], duration=durations,
                                        loop=loop, quality=quality, method=4)
                except InterruptedError:
                    ffmpeg.remove_partial(path)
                    return None
                self.report_progress(20 + int((step + 1) / len(steps) * 75))
                if os.path.getsize(path) <= target:
                    break
        return path

    @staticmethod
    def get_supported_formats() -> set:
        return ImageCompressor.SUPPORTED_FORMATS


class PdfCompressor(BaseCompressor):
    SUPPORTED_FORMATS = {'pdf'}

    PRESETS = {
        'lossless': None,
        'balanced': (150, 80),
        'strong': (110, 65),
        'extreme': (72, 45),
    }
    TARGET_LADDER = [
        (220, 85), (150, 80), (130, 72), (110, 65),
        (96, 55), (72, 45), (60, 35), (50, 25),
    ]
    GS_TIMEOUT = 900
    ROOM_LEFT = 0.8
    AIMED_SHARE = 0.86
    SHARPEST = 300
    FINEST = 92
    QUALITY_STEP = 14

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.info: Dict[str, Any] = {}

    @staticmethod
    def find_ghostscript() -> Optional[str]:
        for name in ('gswin64c', 'gswin32c', 'gs'):
            path = shutil.which(name)
            if path:
                return path
        if os.name == 'nt':
            for pattern in (r'C:\Program Files\gs\gs*\bin\gswin64c.exe',
                            r'C:\Program Files (x86)\gs\gs*\bin\gswin32c.exe'):
                matches = sorted(glob.glob(pattern))
                if matches:
                    return matches[-1]
        return None

    def compress(
        self,
        input_path: str,
        output_path: str,
        target_size_mb: float,
        options: Optional[Dict[str, Any]] = None
    ) -> str:
        import pymupdf

        options = options or {}
        mode = options.get('mode', 'balanced')
        if mode not in self.PRESETS and mode != 'target':
            mode = 'balanced'
        grayscale = bool(options.get('grayscale'))
        strip_metadata = bool(options.get('strip_metadata'))
        must_change = grayscale or strip_metadata

        original_size = os.path.getsize(input_path)
        target_bytes = target_size_mb * 1024 * 1024 if mode == 'target' else None

        with pymupdf.open(input_path) as doc:
            if not doc.is_pdf:
                raise CompressionError('err_pdf_not_pdf', 'This file is not a PDF')
            if doc.needs_pass:
                raise CompressionError('err_pdf_password', "PDF is password protected - remove the password first")
            page_count = doc.page_count
            has_forms = bool(doc.is_form_pdf)
            self.note('note_pdf_damaged', lost_pages(doc))

        gs_path = None if has_forms else self.find_ghostscript()
        self.info = {
            'mode': mode,
            'engines': ['mupdf'] + (['ghostscript'] if gs_path else []),
            'pages': page_count,
        }
        self.report_progress(5)

        with tempfile.TemporaryDirectory(prefix='omniconv_pdf_') as tmp:
            best_path, best_size = None, float('inf') if must_change else original_size

            def consider(path: Optional[str], label: str, fuller: bool = False):
                nonlocal best_path, best_size
                if not path or not os.path.exists(path):
                    return
                if not self._is_valid(path, page_count):
                    return
                size = os.path.getsize(path)
                if fuller and size <= target_bytes:
                    better = best_size > target_bytes or size > best_size
                else:
                    better = size < best_size
                if better:
                    best_path, best_size = path, size
                    self.info['engine'] = label

            def with_ghostscript(dpi: int, quality: int):
                found = self._ghostscript(gs_path, input_path, os.path.join(tmp, f'gs_{dpi}_{quality}.pdf'), dpi, quality, grayscale)
                if found:
                    consider(self._structural(found, os.path.join(tmp, f'gs_{dpi}_{quality}_s.pdf'),
                                              strip_metadata=strip_metadata, subset=False, original=input_path),
                             f'ghostscript {dpi} dpi / q{quality}', fuller=bool(target_bytes))

            def with_mupdf(dpi: int, quality: int):
                consider(self._mupdf_images(input_path, os.path.join(tmp, f'mu_{dpi}_{quality}.pdf'),
                                            dpi, quality, grayscale, strip_metadata),
                         f'mupdf {dpi} dpi / q{quality}', fuller=bool(target_bytes))

            if not grayscale:
                consider(self._structural(input_path, os.path.join(tmp, 'lossless.pdf'),
                                          strip_metadata=strip_metadata, subset=True),
                         'mupdf-lossless')
            self.report_progress(15)

            if mode == 'target':
                levels = self.TARGET_LADDER
            elif self.PRESETS[mode] is None:
                levels = []
            else:
                levels = [self.PRESETS[mode]]

            if not levels and grayscale:
                levels = [(300, 90)]

            for i, (dpi, quality) in enumerate(levels):
                if self.is_cancelled:
                    return None
                if target_bytes and best_size <= target_bytes:
                    break

                span = 80 / max(1, len(levels))
                base = 15 + i * span

                if gs_path:
                    with_ghostscript(dpi, quality)
                self.report_progress(int(base + span / 2))

                if self.is_cancelled:
                    return None

                with_mupdf(dpi, quality)
                self.report_progress(int(base + span))

                if target_bytes and best_size <= target_bytes * self.ROOM_LEFT and not self.is_cancelled:
                    sharpest = levels[i - 1][0] if i else self.SHARPEST
                    sharper = min(sharpest, int(dpi * math.sqrt(target_bytes * self.AIMED_SHARE / best_size)))
                    if not gs_path:
                        with_mupdf(dpi, min(self.FINEST, quality + self.QUALITY_STEP))
                    elif sharper > dpi * 1.05:
                        with_ghostscript(sharper, quality)

            if best_path:
                shutil.copyfile(best_path, output_path)
                self.info['kept_original'] = False
            elif must_change:
                raise CompressionError('err_compress_failed', 'The file could not be changed')
            else:
                shutil.copyfile(input_path, output_path)
                self.info['kept_original'] = True
                self.info['engine'] = 'original'

        if target_bytes is not None:
            self.info['target_reached'] = os.path.getsize(output_path) <= target_bytes

        self.report_progress(100)
        return output_path

    @staticmethod
    def _is_valid(path: str, page_count: int) -> bool:
        import pymupdf
        try:
            with pymupdf.open(path) as doc:
                if doc.page_count != page_count:
                    return False
                doc[0].get_pixmap(matrix=pymupdf.Matrix(0.2, 0.2))
            return True
        except Exception:
            return False

    @staticmethod
    def _save_structural(doc, out_path: str, strip_metadata: bool):
        if strip_metadata:
            clear_metadata(doc)
        doc.save(
            out_path,
            garbage=4,
            deflate=True,
            deflate_images=True,
            deflate_fonts=True,
            use_objstms=1,
        )

    def _structural(self, in_path: str, out_path: str, strip_metadata: bool,
                    subset: bool, original: Optional[str] = None) -> Optional[str]:
        import pymupdf
        from .pdf_extras import Extras, forget_files, keep_files, keep_language
        try:
            with pymupdf.open(in_path) as doc:
                if subset:
                    try:
                        doc.subset_fonts()
                    except Exception:
                        logger.debug('Font subsetting failed', exc_info=True)
                if original:
                    with pymupdf.open(original) as source:
                        extras = Extras(source)
                        forget_files(doc)
                        keep_files(doc, extras)
                        keep_language(doc, [extras])
                self._save_structural(doc, out_path, strip_metadata)
            return out_path
        except Exception:
            return None

    def _mupdf_images(self, in_path: str, out_path: str, dpi: int, quality: int,
                      grayscale: bool, strip_metadata: bool) -> Optional[str]:
        import pymupdf
        try:
            with pymupdf.open(in_path) as doc:
                doc.rewrite_images(
                    dpi_threshold=int(dpi * 1.1),
                    dpi_target=dpi,
                    quality=quality,
                    set_to_gray=grayscale,
                )
                if grayscale:
                    doc.recolor(1)
                try:
                    doc.subset_fonts()
                except Exception:
                    logger.debug('Font subsetting failed', exc_info=True)
                self._save_structural(doc, out_path, strip_metadata)
            return out_path
        except Exception:
            return None

    @staticmethod
    def _qfactor(quality: int) -> float:
        quality = max(1, min(100, quality))
        scale = 5000 / quality if quality < 50 else 200 - 2 * quality
        return round(max(0.05, scale / 100), 3)

    def _ghostscript(self, gs_path: str, in_path: str, out_path: str,
                     dpi: int, quality: int, grayscale: bool) -> Optional[str]:
        qf = self._qfactor(quality)
        chroma = '[1 1 1 1]' if quality >= 80 else '[2 1 1 2]'
        mono_dpi = 300 if dpi >= 100 else 200
        cmd: List[str] = [
            gs_path, '-q', '-dNOPAUSE', '-dBATCH', '-dSAFER',
            '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.7',
            '-dDetectDuplicateImages=true', '-dCompressFonts=true',
            '-dSubsetFonts=true', '-dEmbedAllFonts=true',
            '-dPrinted=false', '-dPreserveAnnots=true',
            f'-dPassThroughJPEGImages={"true" if quality >= 80 else "false"}',
            '-dDownsampleColorImages=true', '-dColorImageDownsampleType=/Bicubic',
            f'-dColorImageResolution={dpi}', '-dColorImageDownsampleThreshold=1.1',
            '-dAutoFilterColorImages=false', '-dColorImageFilter=/DCTEncode',
            '-dDownsampleGrayImages=true', '-dGrayImageDownsampleType=/Bicubic',
            f'-dGrayImageResolution={dpi}', '-dGrayImageDownsampleThreshold=1.1',
            '-dAutoFilterGrayImages=false', '-dGrayImageFilter=/DCTEncode',
            '-dDownsampleMonoImages=true', '-dMonoImageDownsampleType=/Subsample',
            f'-dMonoImageResolution={mono_dpi}', '-dMonoImageDownsampleThreshold=1.5',
        ]
        if grayscale:
            cmd += ['-sColorConversionStrategy=Gray', '-dProcessColorModel=/DeviceGray']
        cmd += [
            f'-sOutputFile={out_path}',
            '-c',
            f'<< /ColorImageDict << /QFactor {qf} /Blend 1 /HSamples {chroma} /VSamples {chroma} >> '
            f'/GrayImageDict << /QFactor {qf} /Blend 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> '
            '>> setdistillerparams',
            '-f', in_path,
        ]
        return out_path if self._finished(cmd) and os.path.exists(out_path) else None

    def _finished(self, command: List[str]) -> bool:
        deadline = time.monotonic() + self.GS_TIMEOUT
        try:
            process = start_child(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW
            )
        except OSError:
            return False
        try:
            while not self.is_cancelled and time.monotonic() < deadline:
                try:
                    return process.wait(0.3) == 0
                except subprocess.TimeoutExpired:
                    continue
            return False
        finally:
            stop_tree(process)

    @staticmethod
    def get_supported_formats() -> set:
        return PdfCompressor.SUPPORTED_FORMATS
