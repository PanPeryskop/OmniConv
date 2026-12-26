import contextlib
import functools
import gc
import logging
import os
import re
import html
import importlib.util
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import numpy

from .. import pdf_health, pdf_text
from ..converter import BaseConverter
from ..image import ImageConverter, eight_bit, flatten, open_picture, open_upright
from ...utils.exceptions import OCRError
from ...utils.xml_lock import one_at_a_time
from ..llm import LLMService
from ..memory_gate import memory_gate
from . import strips
from .models import page_models
from .order import paragraphs, reading_order
from .prepare import Rendered, level_copy, line_pieces, prepared, turn_over

logger = logging.getLogger(__name__)

OCR_DPI = 200
RAPID_IDLE_SECONDS = 600
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}
PAGED_PICTURES = {'.tif', '.tiff'}
DAMAGED_PDF = {'FileDataError', 'EmptyFileError'}
CONVERTED_EXTENSIONS = {'.heic', '.heif', '.avif', '.psd', '.gif', '.ico', '.webp'}

RAPID_QUALITIES = {
    'fast': {'det': 'tiny', 'rec': 'tiny', 'dpi': 150, 'max_side': 2000},
    'standard': {'det': 'small', 'rec': 'small', 'dpi': 200, 'max_side': 2000},
    'accurate': {'det': 'small', 'rec': 'medium', 'dpi': 300, 'max_side': 2500},
}
DEFAULT_RAPID_QUALITY = 'accurate'
RAPID_SCRIPTS = ('latin', 'eslav', 'cyrillic', 'el', 'arabic', 'korean', 'th', 'devanagari', 'ta', 'te')
DEFAULT_RAPID_SCRIPT = 'latin'
LANG_TO_SCRIPT = {
    'ru': 'eslav', 'uk': 'eslav', 'be': 'eslav',
    'bg': 'cyrillic', 'sr': 'cyrillic', 'mk': 'cyrillic', 'kk': 'cyrillic', 'mn': 'cyrillic',
    'el': 'el', 'ar': 'arabic', 'fa': 'arabic', 'ur': 'arabic', 'ko': 'korean', 'th': 'th',
    'hi': 'devanagari', 'mr': 'devanagari', 'ne': 'devanagari', 'ta': 'ta', 'te': 'te',
}
DET_MIN_SIDE = 736


LAYOUT_QUALITY = 'standard'
SCRIPT_BLOCKS = (
    ('el', 0x0370, 0x03FF), ('cyr', 0x0400, 0x04FF), ('arabic', 0x0600, 0x06FF),
    ('devanagari', 0x0900, 0x097F), ('ta', 0x0B80, 0x0BFF), ('te', 0x0C00, 0x0C7F),
    ('th', 0x0E00, 0x0E7F), ('korean', 0xAC00, 0xD7AF),
)
MIN_ALIGN_RATIO = 0.4
RAPID_CARD_MEMORY = 2500
TURN_LINES = 9
BUILT_FORMATS = ('docx', 'html', 'md', 'txt', 'xlsx')


@functools.cache
def _paddle_gpu_available() -> bool:
    try:
        import paddle
        return bool(paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0)
    except Exception as e:
        logger.info("PaddlePaddle GPU is not available for OCR: %s", e)
        return False


@functools.cache
def _warn_gpu_missing():
    logger.warning("OCR_DEVICE=gpu, but PaddlePaddle with CUDA is not available; OCR runs on CPU")


@functools.cache
def _quiet_paddle():
    from rapidocr.inference_engine.paddle import main
    original = main.PaddleInferSession.init_predictor

    def init_predictor(self, infer_opts, ocr_version):
        infer_opts.disable_glog_info()
        return original(self, infer_opts, ocr_version)

    main.PaddleInferSession.init_predictor = init_predictor


def rapid_device() -> str:
    wanted = os.environ.get('OCR_DEVICE', 'auto').strip().lower()
    if wanted == 'cpu':
        return 'cpu'
    if _paddle_gpu_available():
        return 'gpu'
    if wanted == 'gpu':
        _warn_gpu_missing()
    return 'cpu'


class OcrPage:
    def __init__(self, text: str, lines: Optional[list] = None, layout: Optional[tuple] = None):
        self.text = text or ''
        self.lines = lines or []
        self.layout = layout


def _detect_script(text: str) -> str:
    counts: Dict[str, int] = {}
    for char in text:
        if not char.isalpha():
            continue
        code = ord(char)
        script = next((name for name, lo, hi in SCRIPT_BLOCKS if lo <= code <= hi), 'latin')
        counts[script] = counts.get(script, 0) + 1
    if not counts:
        return DEFAULT_RAPID_SCRIPT
    script = max(counts, key=counts.get)
    if script != 'cyr':
        return script
    lower = text.lower()
    if any(c in lower for c in 'ђјљњћџѓќѕ'):
        return 'cyrillic'
    if any(c in lower for c in 'ыэёіїєґў'):
        return 'eslav'
    return 'cyrillic' if 'ъ' in lower else 'eslav'


def _xy_cut(items) -> list:
    if len(items) <= 1:
        return list(items)
    best = None
    for lo, hi in ((1, 3), (0, 2)):
        ordered = sorted(items, key=lambda item: item[2][lo])
        reach = ordered[0][2][hi]
        for k in range(1, len(ordered)):
            gap = ordered[k][2][lo] - reach
            if gap > 0 and (best is None or gap > best[0]):
                best = (gap, ordered, k)
            reach = max(reach, ordered[k][2][hi])
    if best is None:
        return sorted(items, key=lambda item: (item[2][1], item[2][0]))
    _, ordered, k = best
    return _xy_cut(ordered[:k]) + _xy_cut(ordered[k:])


def _row_order(items) -> list:
    return sorted(items, key=lambda item: (round(item[2][1] / 10), item[2][0]))


def _clean_llm_text(text: str) -> str:
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'^\s{0,3}#{1,6}\s+', '', text, flags=re.M)
    text = re.sub(r'^[\s|:\-]*-{3,}[\s|:\-]*$', '', text, flags=re.M)
    return text.replace('**', '').replace('|', ' ')


def _matcher_key(text: str) -> str:
    return ''.join(' ' if c.isspace() else (c.lower() if len(c.lower()) == 1 else c) for c in text)


def _target_order(items, key: str, gram: int = 4, max_hits: int = 12) -> list:
    from collections import Counter
    index: Dict[str, List[int]] = {}
    for j in range(len(key) - gram + 1):
        index.setdefault(key[j:j + gram], []).append(j)
    ordered = _xy_cut(items)
    estimates = []
    previous = 0.0
    for n, item in enumerate(ordered):
        line = _matcher_key(item[0])
        votes = Counter()
        grams = 0
        for i in range(len(line) - gram + 1):
            hits = index.get(line[i:i + gram], ())
            if 0 < len(hits) <= max_hits:
                grams += 1
                for j in hits:
                    votes[(j - i) // gram] += 1
        stripped = line.strip()
        if votes:
            offset, count = votes.most_common(1)[0]
            if count >= max(1 if grams <= 2 else 2, grams * 0.25):
                previous = offset * gram
                votes = None
        if votes is not None and stripped and key.count(stripped) == 1:
            previous = key.find(stripped)
        estimates.append((previous, n))
    return [ordered[n] for _, n in sorted(estimates)]


def _snap_cut(target: str, cut: int, window: int = 12) -> int:
    if cut <= 0 or cut >= len(target) or target[cut - 1].isspace() or target[cut].isspace():
        return cut
    for distance in range(1, window + 1):
        for candidate in (cut - distance, cut + distance):
            if 0 < candidate < len(target) and target[candidate].isspace():
                return candidate
    return cut


def _align_items(items, text: str):
    from difflib import SequenceMatcher
    target = _clean_llm_text(text)
    key = _matcher_key(target)
    best = None
    for ordered in (_target_order(items, key), _row_order(items), _xy_cut(items)):
        source = ' '.join(item[0] for item in ordered)
        matcher = SequenceMatcher(None, _matcher_key(source), key, autojunk=False)
        matched = sum(block.size for block in matcher.get_matching_blocks())
        ratio = 2 * matched / max(1, len(source) + len(key))
        if best is None or ratio > best[0]:
            best = (ratio, ordered, matcher.get_opcodes())
    ratio, ordered, opcodes = best
    if ratio < MIN_ALIGN_RATIO:
        return None

    def to_target(pos: int) -> int:
        for tag, i1, i2, j1, j2 in opcodes:
            if i1 <= pos < i2:
                if tag == 'equal':
                    return j1 + pos - i1
                return j1 + round((pos - i1) * (j2 - j1) / (i2 - i1))
        return len(target)

    cuts = [0]
    position = 0
    for item in ordered[:-1]:
        position += len(item[0])
        cuts.append(max(cuts[-1], _snap_cut(target, to_target(position))))
        position += 1
    cuts.append(len(target))

    aligned = []
    for n, item in enumerate(ordered):
        segment = ' '.join(target[cuts[n]:cuts[n + 1]].split())
        aligned.append((segment or item[0], item[1], item[2]))
    return aligned


class OCRService(BaseConverter):
    ENGINES = ('rapid', 'qwen')
    DEFAULT_ENGINE = 'rapid'

    RAPID_CACHE_SIZE = 2

    _rapid_engines = OrderedDict()
    _rapid_used = 0.0
    _rapid_lock = threading.Lock()
    _gpu_run_lock = threading.Lock()
    _status_cache = {'at': 0.0, 'data': None}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.llm = LLMService(stopped=lambda: self.is_cancelled)
        self.info: Dict[str, Any] = {}
        self.correction_failures = 0
        self.rapid_quality = DEFAULT_RAPID_QUALITY
        self.rapid_script = DEFAULT_RAPID_SCRIPT

    @classmethod
    def engine_status(cls, max_age: float = 20.0) -> Dict[str, Dict[str, Any]]:
        cache = cls._status_cache
        if cache['data'] is not None and time.time() - cache['at'] < max_age:
            return cache['data']

        llm = LLMService()
        status = {}

        installed = importlib.util.find_spec('rapidocr') is not None
        status['rapid'] = {'available': installed, 'reason': None if installed else 'missing_rapidocr'}

        ocr_model = llm.ocr_model()
        qwen = llm.model_status(ocr_model)
        status['qwen'] = {'available': qwen == 'ok', 'reason': None if qwen == 'ok' else qwen, 'model': ocr_model}


        formatting_model = llm.formatting_model()
        correction = llm.model_status(formatting_model)
        status['correction'] = {'available': correction == 'ok', 'reason': None if correction == 'ok' else correction, 'model': formatting_model}


        cache['at'], cache['data'] = time.time(), status
        return status

    def _resolve_engine(self, options: Dict[str, Any]) -> Tuple[str, bool]:
        engine = options.get('ocr_engine') or self.DEFAULT_ENGINE
        if engine not in self.ENGINES:
            raise OCRError(f"Unknown OCR engine: {engine}", code='err_ocr_engine')
        status = self.engine_status()
        info = status[engine]
        if not info['available']:
            raise OCRError(f"OCR engine '{engine}' is not available ({info['reason']})", code=f"err_ocr_{info['reason']}")
        correct = engine == 'rapid' and bool(options.get('use_llm'))
        if correct and not status['correction']['available']:
            raise OCRError("AI text correction is not available", code=f"err_ocr_{status['correction']['reason']}")
        quality = options.get('ocr_quality')
        self.rapid_quality = quality if quality in RAPID_QUALITIES else DEFAULT_RAPID_QUALITY
        script = options.get('ocr_script')
        self.rapid_script = script if script in RAPID_SCRIPTS else DEFAULT_RAPID_SCRIPT
        return engine, correct

    @staticmethod
    def _rapid_params(quality: str, script: str, device: str = 'cpu') -> Dict[str, Any]:
        from rapidocr import EngineType, ModelType, OCRVersion, LangDet, LangRec
        profile = RAPID_QUALITIES[quality]
        params = {'Global.log_level': 'error', 'Global.max_side_len': profile['max_side']}
        if script == 'latin':
            params.update({
                'Det.ocr_version': OCRVersion.PPOCRV6, 'Det.model_type': ModelType(profile['det']),
                'Rec.ocr_version': OCRVersion.PPOCRV6, 'Rec.model_type': ModelType(profile['rec']),
            })
        else:
            params.update({
                'Det.ocr_version': OCRVersion.PPOCRV5, 'Det.lang_type': LangDet.MULTI,
                'Det.model_type': ModelType.SERVER if quality == 'accurate' else ModelType.MOBILE,
                'Rec.ocr_version': OCRVersion.PPOCRV5, 'Rec.model_type': ModelType.MOBILE,
                'Rec.lang_type': LangRec(script),
            })
        if device == 'gpu':
            params.update({f'{stage}.engine_type': EngineType.PADDLE for stage in ('Det', 'Cls', 'Rec')})
            params['EngineConfig.paddle.use_cuda'] = True
        return params

    @classmethod
    def _get_rapid(cls, quality: str = DEFAULT_RAPID_QUALITY, script: str = DEFAULT_RAPID_SCRIPT):
        device = rapid_device()
        if device == 'gpu' and (quality, script, device) not in cls._rapid_engines and memory_gate.card_is_short(RAPID_CARD_MEMORY):
            device = 'cpu'
        key = (quality, script, device)
        with cls._rapid_lock:
            cls._rapid_used = time.monotonic()
            engine = cls._rapid_engines.get(key)
            if engine is not None:
                cls._rapid_engines.move_to_end(key)
                return engine
            while len(cls._rapid_engines) >= cls.RAPID_CACHE_SIZE:
                cls._rapid_engines.popitem(last=False)
                gc.collect()
            engine = cls._create_rapid(quality, script, device)
            cls._rapid_engines[key] = engine
            return engine

    @classmethod
    def _create_rapid(cls, quality: str, script: str, device: str):
        from .engine import RapidOCR
        if device == 'gpu':
            _quiet_paddle()
            try:
                engine = RapidOCR(params=cls._rapid_params(quality, script, 'gpu'))
                logger.info("RapidOCR %s/%s runs on GPU (PaddlePaddle CUDA)", quality, script)
                return engine
            except Exception as e:
                logger.warning("RapidOCR GPU engine failed for %s/%s, falling back to CPU: %s", quality, script, e)
        return RapidOCR(params=cls._rapid_params(quality, script))

    @classmethod
    def rapid_guard(cls):
        return cls._gpu_run_lock if rapid_device() == 'gpu' else contextlib.nullcontext()

    @classmethod
    def release_idle_rapid(cls, idle_seconds: float = RAPID_IDLE_SECONDS) -> bool:
        with cls._rapid_lock:
            if not cls._rapid_engines or time.monotonic() - cls._rapid_used < idle_seconds:
                return False
            cls._rapid_engines.clear()
            gc.collect()
            return True

    @property
    def rapid_dpi(self) -> int:
        return RAPID_QUALITIES[self.rapid_quality]['dpi']

    @property
    def rapid_side(self) -> int:
        return RAPID_QUALITIES[self.rapid_quality]['max_side']

    def _page_zoom(self, page) -> float:
        zoom, short, long = self.rapid_dpi / 72.0, min(page.rect.width, page.rect.height), max(page.rect.width, page.rect.height)
        return min(zoom, self.rapid_side / short) if strips.is_long(short * zoom, long * zoom, self.rapid_side) else zoom

    @staticmethod
    def _opened_image(image_path: str):
        with open_picture(image_path) as source:
            return eight_bit(source).convert('RGB')

    @classmethod
    def _padded_image(cls, image_path: str):
        return cls._padded(cls._opened_image(image_path))

    @staticmethod
    def _padded(image):
        from PIL import Image
        width, height = image.size
        if min(width, height) >= DET_MIN_SIDE:
            return image
        canvas = Image.new('RGB', (max(width, DET_MIN_SIDE), max(height, DET_MIN_SIDE)), image.getpixel((0, 0)))
        canvas.paste(image, (0, 0))
        return canvas

    def _rapid_raw(self, image_path: str, quality: Optional[str] = None, script: Optional[str] = None):
        engine = self._get_rapid(quality or self.rapid_quality, script or self.rapid_script)
        image = self._opened_image(image_path)
        if not strips.is_long(*image.size, engine.max_side_len):
            return self._rapid_items(engine, image)
        parts, down = strips.strips_of(numpy.asarray(image)[:, :, ::-1], engine.max_side_len)
        if not parts:
            return self._rapid_items(engine, image)
        found = []
        for part in parts:
            if self.is_cancelled:
                break
            found.append(self._rapid_items(engine, image.crop((0, part.start, image.width, part.end) if down else (part.start, 0, part.end, image.height))))
        return strips.joined_items(found, parts, down)

    def _rapid_items(self, engine, image) -> list:
        image = self._padded(image)
        with self.rapid_guard():
            result = engine(image)
        boxes = result.boxes if result.boxes is not None else []
        items = []
        for box, text, score in zip(boxes, result.txts or [], result.scores or []):
            text = (text or '').strip()
            if not text:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            items.append((text, float(score), (min(xs), min(ys), max(xs), max(ys))))
        return items

    def _text_boxes(self, picture) -> list:
        engine = self._get_rapid(self.rapid_quality, self.rapid_script)
        parts, down = strips.strips_of(picture, engine.max_side_len)
        if not parts:
            return self._boxes_in(engine, picture)
        found = [[('', 1.0, box) for box in self._boxes_in(engine, strips.piece_of(picture, part, down))] for part in parts]
        return [box for _, _, box in strips.joined_items(found, parts, down)]

    def _boxes_in(self, engine, picture) -> list:
        from rapidocr.main import RapidOCRError
        from rapidocr.utils.process_img import map_boxes_to_original
        height, width = picture.shape[:2]
        image, record = engine.preprocess_img(picture)
        try:
            with self.rapid_guard():
                _, found = engine.detect_and_crop(image, record)
        except RapidOCRError:
            return []
        boxes = map_boxes_to_original(found.boxes, dict(record), height, width)
        return [(float(box[:, 0].min()), float(box[:, 1].min()), float(box[:, 0].max()), float(box[:, 1].max())) for box in boxes]

    def _upside_down(self, path: str, items) -> bool:
        with self._rapid_lock:
            engine = self._rapid_engines.get((self.rapid_quality, self.rapid_script, rapid_device()))
        chosen = sorted(items, key=lambda item: item[2][0] - item[2][2])[:TURN_LINES]
        if engine is None or len(chosen) < 3:
            return False
        crops = [piece for piece in line_pieces(path, [item[2] for item in chosen]) if min(piece.shape[:2]) >= 4]
        if len(crops) < 3:
            return False
        with self.rapid_guard():
            found = engine._load_cls_model()(crops).cls_res
        return sum(label == '180' and score > 0.9 for label, score in found) > len(found) * 0.7

    def piece_reader(self):
        with self._rapid_lock:
            engine = self._rapid_engines.get((self.rapid_quality, self.rapid_script, rapid_device()))

        def read(crops):
            with self.rapid_guard():
                found = engine.recognize_txt(crops)
            return list(zip(found.txts, found.scores))

        return read if engine is not None and self.rapid_script == DEFAULT_RAPID_SCRIPT else None

    def _turned_over(self, path: str, items) -> Optional[tuple]:
        if not self._upside_down(path, items):
            return None
        target = f'{os.path.splitext(path)[0]}-over.png'
        width, height = turn_over(path, target)
        turned = [(text, score, (width - x1, height - y1, width - x0, height - y0)) for text, score, (x0, y0, x1, y1) in items]
        return target, turned, (width, height)

    def read_boxes(self, image_path: str) -> list:
        return self._rapid_raw(image_path, LAYOUT_QUALITY)

    @staticmethod
    def _orientation_quality(items) -> Tuple[float, float]:
        if not items:
            return 0.0, 0.0
        vertical = sum(1 for _, _, (x0, y0, x1, y1) in items if (y1 - y0) > (x1 - x0) * 1.5)
        quality = sum(len(text) * score for text, score, (x0, y0, x1, y1) in items if (x1 - x0) >= (y1 - y0))
        return quality, vertical / len(items)

    def _recognize_rapid(self, image_path: str) -> OcrPage:
        items = self._rapid_raw(image_path)
        return OcrPage(paragraphs(items), [])

    @staticmethod
    def _page_lines(items, to_page, offset, zoom) -> list:
        import pymupdf
        lines = []
        for text, _, (x0, y0, x1, y1) in items:
            height = y1 - y0
            baseline = y1 - height * 0.18
            start = (pymupdf.Point(x0, baseline) + offset) * to_page
            end = (pymupdf.Point(x1, baseline) + offset) * to_page
            lines.append((text, start, end, height / zoom))
        return lines

    def _layout_items(self, image_path: str, text: str) -> list:
        script = _detect_script(text)
        try:
            return self._rapid_raw(image_path, LAYOUT_QUALITY if script == 'latin' else 'accurate', script)
        except Exception as e:
            logger.warning("OCR layout detection failed: %s", e)
            return []

    def _read_level(self, path: str, back) -> tuple:
        import pymupdf
        spare = f'{os.path.splitext(path)[0]}-level.png'
        found = level_copy(path, spare)
        if found is None:
            return self._rapid_raw(path), path, back
        return self._rapid_raw(spare), spare, pymupdf.Matrix(*found) * back

    def _read_turned(self, page, zoom: float, temp_path: str, source=None) -> tuple:
        import pymupdf
        if source is not None:
            _, (left, top, right, bottom) = source.sheet()
            back = pymupdf.Matrix((right - left) / source.width, 0, 0, (bottom - top) / source.height, left, top)
            items, path, back = self._read_level(source.path, back)
            if items and self._orientation_quality(items)[1] < 0.3:
                return *self._upright(items, path, back), source.height / (bottom - top)
        best = None
        for angle in (0, 90, 270):
            matrix = pymupdf.Matrix(zoom, zoom).prerotate(angle)
            pix = page.get_pixmap(matrix=matrix)
            path = f'{os.path.splitext(temp_path)[0]}-{angle}.png'
            pix.save(path)
            items, path, back = self._read_level(path, pymupdf.Matrix(1, 0, 0, 1, pix.x, pix.y) * ~matrix)
            quality, vertical_ratio = self._orientation_quality(items)
            if best is None or quality > best[0]:
                best = (quality, items, path, back)
            if angle == 0 and (not items or vertical_ratio < 0.3):
                break
        return *self._upright(*best[1:]), zoom

    def _upright(self, items, path: str, back) -> tuple:
        import pymupdf
        over = self._turned_over(path, items)
        if not over:
            return items, path, back
        path, items, (width, height) = over
        return items, path, pymupdf.Matrix(-1, 0, 0, -1, width, height) * back

    def _ocr_pdf_page(self, page, engine: str, output_format: str, options: Dict[str, Any], temp_path: str, with_layout: bool = False, source=None) -> OcrPage:
        import pymupdf
        zoom = self._page_zoom(page) if engine == 'rapid' else OCR_DPI / 72.0
        if engine != 'rapid':
            matrix = pymupdf.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=matrix)
            pix.save(temp_path)
            result = self.recognize(temp_path, engine, output_format, options)
            if with_layout and result.text.strip():
                items = self._layout_items(temp_path, result.text)
                if items:
                    result.layout = (items, ~matrix * page.derotation_matrix, pymupdf.Point(pix.x, pix.y), zoom)
            return result

        items, _, back, zoom = self._read_turned(page, zoom, temp_path, source)
        layout = (items, back * page.derotation_matrix, pymupdf.Point(0, 0), zoom)
        return OcrPage(paragraphs(items), self._page_lines(reading_order(items), *layout[1:]), layout if items else None)

    def _recognize_llm(self, image_path: str, output_format: str, options: Dict[str, Any]) -> OcrPage:
        prompt = (
            "Transcribe the text from this image exactly as it appears. "
            "Output ONLY plain text. Do NOT use Markdown formatting, do NOT use HTML tags. "
            "Keep paragraphs separated by blank lines."
        )
        if output_format == 'md':
            prompt = (
                "Transcribe the content of this image into well-formatted Markdown. "
                "Use # and ## for headings, - for bullet lists, 1. for numbered lists, **bold**, "
                "| tables | with | pipes | and > for quotes. Output ONLY the raw markdown, no code fences."
            )
        elif output_format == 'html':
            theme = 'a DARK theme (background #1a1a1a, text #e0e0e0)' if options.get('ocr_theme') == 'dark' else 'a LIGHT theme (white background, dark text)'
            prompt = (
                "Transcribe the content of this image into clean, semantic HTML5 (h1, h2, p, ul, table...). "
                f"Add one small <style> block for {theme}. "
                "Do not embed images. Output ONLY the raw HTML."
            )
        try:
            text = self.llm.generate_from_image(image_path, prompt)
        except Exception as e:
            raise OCRError(str(e), code='err_ocr_llm_offline')
        return OcrPage(self._strip_fences(text))


    def recognize(self, image_path: str, engine: str, output_format: str = 'txt', options: Optional[Dict[str, Any]] = None) -> OcrPage:
        options = options or {}
        if engine == 'rapid':
            return self._recognize_rapid(image_path)
        return self._recognize_llm(image_path, output_format, options)

    @staticmethod
    def _strip_fences(text: str) -> str:
        text = (text or '').strip()
        text = re.sub(r'^```[a-zA-Z]*\s*\n?', '', text)
        text = re.sub(r'\n?```\s*$', '', text)
        return text.strip()

    def _iter_ocr_pages(self, input_path: str, engine: str, output_format: str, options: Dict[str, Any], temp_dir: str, pages: Optional[set] = None):
        if Path(input_path).suffix.lower() in IMAGE_EXTENSIONS:
            yield 0, 1, self.recognize(self._prepared(input_path, temp_dir).path, engine, output_format, options)
            return
        with self._opened_pdf(input_path) as doc:
            total = doc.page_count
            for i, page in enumerate(doc):
                if self.is_cancelled:
                    return
                if pages is not None and i not in pages:
                    continue
                yield i, total, self._ocr_pdf_page(page, engine, output_format, options, os.path.join(temp_dir, f'page_{i}.png'))

    def read_pages(self, input_path: str, temp_dir: str):
        self._resolve_engine({})
        with self._readable_input(input_path) as path:
            yield from self._read_pages(path, temp_dir)

    def _read_pages(self, input_path: str, temp_dir: str, pages: Optional[set] = None):
        if Path(input_path).suffix.lower() in IMAGE_EXTENSIONS:
            picture = self._prepared(input_path, temp_dir)
            items = self._rapid_raw(picture.path)
            over = self._turned_over(picture.path, items)
            if over:
                path, items, _ = over
                picture = picture.turned_over(path)
            yield 0, 1, picture, items
            return
        with self._opened_pdf(input_path) as doc:
            for i, page in enumerate(doc):
                if self.is_cancelled:
                    return
                if pages is not None and i not in pages:
                    continue
                items, path, back, zoom = self._read_turned(page, self._page_zoom(page), os.path.join(temp_dir, 'page.png'))
                with open_picture(path) as picture:
                    width, height = picture.size
                yield i, doc.page_count, Rendered(path, width, height, zoom, tuple(back)), items

    @staticmethod
    def _built_page(index: int, frame, items: list, store, unread=(), side: int = RAPID_QUALITIES[DEFAULT_RAPID_QUALITY]['max_side'], read=None, drawn=False):
        from .. import scan_photo
        from . import build, doubts, tables, weight
        from .equations import Equations
        picture = scan_photo.load(frame.path)
        regions = strips.regions_of(page_models.layout(), picture, side, bool(read)) if items and page_models.ready() else []
        page = build.build_page(index + 1, [*items, *build.unread_lines(items, unread, regions)], regions, picture, frame, store, tables.read_table, equations=Equations(picture, frame, read) if read else None, drawn=drawn)
        weight.mark_bold(page, picture, frame)
        doubts.mended(page, picture, frame.in_picture)
        return page

    def read_page(self, input_path: str, index: int, folder: str, store, language: str = '') -> Optional[tuple]:
        from .. import scan_photo
        self._resolve_engine({'ocr_script': LANG_TO_SCRIPT.get(language, DEFAULT_RAPID_SCRIPT)})
        found = next(self._read_pages(input_path, folder, {index}), None)
        if found is None:
            return None
        frame, items = found[2:]
        return self._built_page(index, frame, items, store, self._text_boxes(scan_photo.load(frame.path)), self.rapid_side), frame

    def _build_document(self, input_path: str, folder: str):
        from ..pages import Document, DocumentStore
        from . import build
        document, store = Document(source_name=Path(input_path).name), DocumentStore(os.path.join(folder, 'document'))
        try:
            for i, total, frame, items in self._read_pages(input_path, folder):
                document.pages.append(self._built_page(i, frame, items, store, side=self.rapid_side, read=self.piece_reader(), drawn=True))
                self.report_progress(5 + int((i + 1) / total * 85))
                if self.is_cancelled:
                    break
        finally:
            page_models.release()
        build.heading_levels(document)
        return document, store

    def _convert_built(self, input_path: str, output_path: str, output_format: str, options: Dict[str, Any]) -> Optional[str]:
        from . import doubts
        with tempfile.TemporaryDirectory(prefix='ocr_', ignore_cleanup_errors=True) as folder:
            document, store = self._build_document(input_path, folder)
            if self.is_cancelled:
                return None
            self.info = {'engine': 'rapid', 'correction': False, 'pages': len(document.pages), 'quality': self.rapid_quality, 'script': self.rapid_script}
            if not any(block.text.strip() for _, block in document.blocks()):
                raise OCRError("No text was recognized", code='err_ocr_no_text')
            self.note('note_ocr_poor', doubts.poor_pages(document))
            self.write_built(document, store, output_path, output_format, options)
        return output_path

    def write_built(self, document, store, output_path: str, output_format: str, options: Dict[str, Any]):
        from ..pages import text
        from ..pages.write_docx import write_docx
        from ..pages.write_xlsx import write_xlsx
        if output_format == 'docx':
            write_docx(document, store, output_path)
        elif output_format == 'xlsx':
            if not write_xlsx(document, output_path):
                raise OCRError("No tables were found", code='err_ocr_no_tables')
        elif output_format == 'html':
            Path(output_path).write_text(self._html_shell(text.as_html(document, store), options), encoding='utf-8')
        else:
            pages = text.as_markdown(document) if output_format == 'md' else text.as_text(document)
            self._write_text(pages, output_path, output_format)
            self.note('note_images', sum(1 for _, block in document.blocks() if block.picture and block.kind != 'formula'))

    @staticmethod
    def _write_text(pages: List[str], output_path: str, output_format: str):
        Path(output_path).write_text(('\n\n---\n\n' if output_format == 'md' else '\n\n').join(pages), encoding='utf-8')

    def _correct_pages(self, texts: List[str], output_format: str, start: int, end: int) -> List[str]:
        corrected = []
        self.correction_failures = 0
        for i, text in enumerate(texts):
            if self.is_cancelled:
                return []
            fixed = self.llm.correct_text(text, output_format) if text.strip() else text
            if fixed is None:
                self.correction_failures += 1
            if output_format == 'html':
                corrected.append(self._plain_fragment(text) if fixed is None else self._strip_fences(fixed))
            else:
                corrected.append(text if fixed is None else fixed)
            self.report_progress(start + int((i + 1) / len(texts) * (end - start)))
        return corrected

    def _report_correction(self, requested: bool, pages: int):
        if requested and self.correction_failures:
            self.info['correction_failed'] = self.correction_failures
            if self.correction_failures >= pages:
                self.info['correction'] = False

    def _recognize_document(self, input_path: str, output_format: str, options: Dict[str, Any]) -> List[str]:
        engine, correct = self._resolve_engine(options)
        ocr_end = 60 if correct else 90
        temp_dir = tempfile.mkdtemp(prefix='ocr_')
        texts = []
        try:
            for i, total, page in self._iter_ocr_pages(input_path, engine, output_format, options, temp_dir):
                if self.is_cancelled:
                    return []
                texts.append(page.text)
                self.report_progress(5 + int((i + 1) / total * (ocr_end - 5)))
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        if correct and texts:
            texts = self._correct_pages(texts, output_format, ocr_end, 90)
            if self.is_cancelled:
                return []
        self.info = {'engine': engine, 'correction': correct, 'pages': len(texts)}
        self._report_correction(correct, len(texts))
        if engine == 'rapid':
            self.info.update({'quality': self.rapid_quality, 'script': self.rapid_script})
        if not any(t.strip() for t in texts):
            raise OCRError("No text was recognized", code='err_ocr_no_text')
        return texts

    def _prepared(self, input_path: str, folder: str, level: bool = True):
        return prepared(input_path, folder, self._text_boxes, level)

    @staticmethod
    def _frames(input_path: str) -> int:
        with open_picture(input_path) as picture:
            return getattr(picture, 'n_frames', 1)

    def _opened_pdf(self, input_path: str):
        import pymupdf
        try:
            doc = pymupdf.open(input_path)
        except Exception as error:
            if type(error).__name__ in DAMAGED_PDF:
                raise OCRError("The PDF could not be opened", code='err_pdf_damaged') from error
            raise
        if doc.needs_pass:
            doc.close()
            raise OCRError("PDF is password protected", code='err_pdf_password')
        if not doc.page_count:
            doc.close()
            raise OCRError("The PDF has no pages", code='err_pdf_damaged')
        return doc

    def note_damage(self, input_path: str):
        if Path(input_path).suffix.lower() not in IMAGE_EXTENSIONS:
            with self._opened_pdf(input_path) as doc:
                self.note('note_pdf_damaged', pdf_health.lost_pages(doc))

    @contextlib.contextmanager
    def _readable_input(self, input_path: str):
        suffix = Path(input_path).suffix.lower()
        if suffix in PAGED_PICTURES and self._frames(input_path) > 1:
            with tempfile.TemporaryDirectory(prefix='ocr_frames_', ignore_cleanup_errors=True) as folder:
                yield ImageConverter().convert(input_path, os.path.join(folder, 'frames.pdf'), 'pdf')
            return
        if suffix not in CONVERTED_EXTENSIONS:
            yield input_path
            return
        fd, path = tempfile.mkstemp(prefix='ocr_input_', suffix='.png')
        os.close(fd)
        try:
            flatten(open_upright(input_path)).save(path)
            yield path
        finally:
            os.remove(path)

    def get_text_from_image(self, input_path: str, lang: Optional[str] = None, options: Optional[Dict[str, Any]] = None) -> str:
        options = dict(options or {})
        if lang and 'ocr_script' not in options:
            options['ocr_script'] = LANG_TO_SCRIPT.get(lang.lower().split('-')[0], DEFAULT_RAPID_SCRIPT)
        with self._readable_input(input_path) as path:
            return '\n\n'.join(self._recognize_document(path, 'txt', options))

    def recognize_pages(self, input_path: str, options: Optional[Dict[str, Any]] = None, pages: Optional[List[int]] = None) -> List[Tuple[int, str]]:
        options = options or {}
        engine, _ = self._resolve_engine(options)
        wanted = None if pages is None else set(pages)
        temp_dir = tempfile.mkdtemp(prefix='ocr_')
        found = []
        try:
            for done, (i, total, page) in enumerate(self._iter_ocr_pages(input_path, engine, 'txt', options, temp_dir, wanted), 1):
                found.append((i, page.text))
                self.report_progress(int(done / max(1, total if wanted is None else len(wanted)) * 100))
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return found

    @staticmethod
    def _safe_fragment(content: str) -> str:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(content, 'html.parser')
        for tag in soup.find_all(['script', 'iframe', 'object', 'embed', 'link', 'meta', 'base', 'form', 'svg']):
            tag.decompose()
        for tag in soup.find_all(True):
            for name, value in list(tag.attrs.items()):
                if name.lower().startswith('on') or name.lower() in ('src', 'srcset', 'href', 'background') and not re.match(r'(https?:|mailto:|#)', str(value).strip(), re.I):
                    del tag[name]
        return str(soup)

    @staticmethod
    def _plain_fragment(text: str) -> str:
        return ''.join(f'<p>{html.escape(p).replace(chr(10), "<br>")}</p>' for p in text.split('\n\n') if p.strip())

    def _html_document(self, pages: List[str], options: Dict[str, Any], engine_html: bool) -> str:
        if engine_html:
            styles = []
            bodies = []
            for page in pages:
                styles.extend(re.findall(r'<style[^>]*>(.*?)</style>', page, flags=re.S | re.I))
                body = re.search(r'<body[^>]*>(.*?)</body>', page, flags=re.S | re.I)
                content = body.group(1) if body else re.sub(r'</?(html|head|body)[^>]*>|<!DOCTYPE[^>]*>|<style[^>]*>.*?</style>|<title>.*?</title>|<meta[^>]*>', '', page, flags=re.S | re.I)
                content = self._safe_fragment(content)
                bodies.append(content.strip())
            style = styles[0] if styles else ''
        else:
            bodies = []
            for page in pages:
                bodies.append(self._plain_fragment(page))
            style = ''
        return self._html_shell(bodies, options, style)

    @staticmethod
    def _html_shell(bodies: List[str], options: Dict[str, Any], style: str = '') -> str:
        dark = options.get('ocr_theme') == 'dark'
        base_style = (
            f"body{{font-family:system-ui,sans-serif;max-width:820px;margin:40px auto;padding:0 20px;line-height:1.6;"
            f"background:{'#1a1a1a' if dark else '#fff'};color:{'#e0e0e0' if dark else '#1a1a1a'}}}"
            f".page+.page{{border-top:1px solid {'#333' if dark else '#ddd'};margin-top:32px;padding-top:32px}}"
            f"img{{max-width:100%;height:auto}}table{{border-collapse:collapse;display:block;overflow-x:auto}}td,th{{border:1px solid {'#444' if dark else '#ccc'};padding:4px 8px;text-align:left}}"
        )
        sections = ''.join(f'<section class="page">{body}</section>' for body in bodies)
        return (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><title>OCR</title>'
            f'<style>{base_style}{style}</style></head><body>{sections}</body></html>'
        )

    @one_at_a_time
    def _write_docx(self, pages: List[str], output_path: str):
        from docx import Document
        from docx.enum.text import WD_BREAK
        document = Document()
        for n, page in enumerate(pages):
            for paragraph in page.split('\n\n'):
                if paragraph.strip():
                    document.add_paragraph(paragraph.strip())
            if n < len(pages) - 1:
                document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        document.save(output_path)

    def _open_for_text(self, input_path: str, folder: str):
        import pymupdf
        if Path(input_path).suffix.lower() not in IMAGE_EXTENSIONS:
            return self._opened_pdf(input_path), None
        picture = self._prepared(input_path, folder, level=False)
        made = ImageConverter().convert(picture.path, os.path.join(folder, 'picture.pdf'), 'pdf')
        return pymupdf.open(made), picture

    def _make_searchable_pdf(self, input_path: str, output_path: str, options: Dict[str, Any]) -> str:
        import pymupdf
        engine, correct = self._resolve_engine(options)
        force = bool(options.get('ocr_force'))
        font = pymupdf.Font('helv')
        temp_dir = tempfile.mkdtemp(prefix='ocr_pdf_')
        try:
            doc, picture = self._open_for_text(input_path, temp_dir)
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
        recognized = skipped = 0
        blocks = []
        try:
            total = doc.page_count
            ocr_end = 60 if correct else 95
            for i, page in enumerate(doc):
                if self.is_cancelled:
                    return None
                if not force and page.get_text().strip():
                    skipped += 1
                    self.report_progress(5 + int((i + 1) / total * (ocr_end - 5)))
                    continue
                result = self._ocr_pdf_page(page, engine, 'txt', options, os.path.join(temp_dir, f'page_{i}.png'), with_layout=True, source=picture)
                if result.lines and not correct:
                    self._place_lines(page, result.lines, font)
                elif result.text.strip():
                    blocks.append((i, result.text, result.layout))
                recognized += 1
                self.report_progress(5 + int((i + 1) / total * (ocr_end - 5)))
            texts = [text for _, text, _ in blocks]
            if correct and texts:
                texts = self._correct_pages(texts, 'txt', ocr_end, 95)
                if self.is_cancelled:
                    return None
            positioned = 0
            for (index, _, layout), text in zip(blocks, texts):
                aligned = _align_items(layout[0], text) if layout else None
                if aligned:
                    self._place_lines(doc[index], self._page_lines(aligned, *layout[1:]), font)
                    positioned += 1
                else:
                    self._place_block(doc[index], text, font)
            doc.save(output_path, garbage=3, deflate=True)
        finally:
            doc.close()
            shutil.rmtree(temp_dir, ignore_errors=True)
        self.info = {'engine': engine, 'pages_ocr': recognized, 'pages_skipped': skipped}
        self._report_correction(correct, len(blocks))
        if blocks:
            self.info['pages_positioned'] = positioned
        if engine == 'rapid':
            self.info.update({'quality': self.rapid_quality, 'script': self.rapid_script})
        return output_path

    @staticmethod
    def _place_lines(page, lines, font):
        import math
        import pymupdf
        for text, start, end, height in lines:
            dx, dy = end.x - start.x, end.y - start.y
            width = math.hypot(dx, dy)
            if width <= 0 or height <= 0:
                continue
            fontsize = height * 0.85
            length = font.text_length(text, fontsize=fontsize)
            if length > 0:
                fontsize = max(height * 0.4, min(height * 1.3, fontsize * width / length))
            angle = math.degrees(math.atan2(dy, dx))
            writer = pymupdf.TextWriter(page.rect)
            writer.append(start, text, font=font, fontsize=fontsize)
            morph = (start, pymupdf.Matrix(-angle)) if abs(angle) > 0.5 else None
            pdf_text.write(writer, page, font, render_mode=3, morph=morph)

    @staticmethod
    def _place_block(page, text, font):
        import pymupdf
        rect = pymupdf.Rect(page.rect * page.derotation_matrix).normalize() + (24, 24, -24, -24)
        for fontsize in (10, 8, 6, 4, 3):
            writer = pymupdf.TextWriter(page.rect)
            overflow = writer.fill_textbox(rect, text, font=font, fontsize=fontsize)
            if not overflow or fontsize == 3:
                pdf_text.write(writer, page, font, render_mode=3)
                return

    def convert(self, input_path: str, output_path: str, output_format: str, options: Optional[Dict[str, Any]] = None) -> str:
        with self._readable_input(input_path) as path:
            self.note_damage(path)
            return self._convert(path, output_path, output_format, options or {})

    def _convert(self, input_path: str, output_path: str, output_format: str, options: Dict[str, Any]) -> str:
        output_format = output_format.lower()
        if output_format.startswith('ocr-'):
            output_format = output_format[4:]
        if output_format == 'pdf_ocr':
            output_format = 'pdf'

        self.report_progress(3)
        if output_format == 'pdf':
            result = self._make_searchable_pdf(input_path, output_path, options)
            self.report_progress(100)
            return result

        if output_format == 'xlsx':
            options = {**options, 'ocr_engine': 'rapid', 'use_llm': False}
            if not page_models.reads_tables():
                raise OCRError("The models that read tables are missing", code='err_ocr_tables_missing')
        engine, correct = self._resolve_engine(options)
        if engine == 'rapid' and not correct and output_format in BUILT_FORMATS:
            result = self._convert_built(input_path, output_path, output_format, options)
            if result:
                self.report_progress(100)
            return result

        pages = self._recognize_document(input_path, output_format, options)
        if self.is_cancelled:
            return None
        engine, requested = self.info.get('engine'), bool(options.get('use_llm'))

        if output_format == 'docx':
            self._write_docx(pages, output_path)
        elif output_format == 'html':
            content = self._html_document(pages, options, engine_html=engine == 'qwen' or requested)
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(content)
        else:
            self._write_text(pages, output_path, output_format)

        self.report_progress(100)
        return output_path

    @staticmethod
    def get_supported_input_formats() -> set:
        return {ext.lstrip('.') for ext in IMAGE_EXTENSIONS | CONVERTED_EXTENSIONS} | {'pdf'}

    @staticmethod
    def get_supported_output_formats() -> set:
        return {'txt', 'md', 'html', 'ocr-txt', 'ocr-md', 'ocr-html', 'docx', 'ocr-docx', 'pdf', 'ocr-pdf', 'xlsx', 'ocr-xlsx'}
