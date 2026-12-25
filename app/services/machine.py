import ctypes
import functools
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

from ..utils.graphics import NO_WINDOW, graphics_memory

DISPLAY_KEY = r'SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
VENDORS = {'10de': 'nvidia', '1002': 'amd', '8086': 'intel'}
MB = 1024 ** 2
FREE_SECONDS = 5
LOW_MEMORY = 1536
START_SECONDS = 60
LIVE = ('ram_free', 'lm_state', 'lm_models', 'lm_sight', 'packs')


@dataclass(frozen=True)
class Card:
    name: str
    vendor: str = ''
    memory: int = 0


@dataclass(frozen=True)
class Machine:
    ram_total: int = 0
    ram_free: int = 0
    disk_free: int = 0
    cards: tuple = ()
    cuda_free: int = 0
    office: tuple = ()
    libreoffice: bool = False
    ghostscript: bool = False
    ffmpeg: bool = True
    video_encoder: bool = False
    ocr: bool = True
    ocr_graphics: bool = False
    lm_state: str = 'offline'
    lm_models: frozenset = frozenset()
    lm_sight: frozenset = frozenset()
    packs: frozenset = frozenset()

    @property
    def card(self):
        return max(self.cards, key=lambda card: card.memory, default=None)

    @property
    def cuda_memory(self):
        return max((card.memory for card in self.cards if card.vendor == 'nvidia'), default=0)

    @property
    def card_gb(self):
        return round(self.card.memory / 1024) if self.card else 0

    @property
    def ram_gb(self):
        return round(self.ram_total / 1024)

    @property
    def low_memory(self):
        return 0 < self.ram_free < LOW_MEMORY


class MemoryStatus(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('load', ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ('total', 'free', 'page_total', 'page_free', 'virtual_total', 'virtual_free', 'extended')
    ]


class DisplayDevice(ctypes.Structure):
    _fields_ = [
        ('size', ctypes.c_uint32), ('device', ctypes.c_wchar * 32), ('name', ctypes.c_wchar * 128),
        ('flags', ctypes.c_uint32), ('id', ctypes.c_wchar * 128), ('key', ctypes.c_wchar * 128),
    ]


def memory():
    try:
        if sys.platform == 'win32':
            status = MemoryStatus(size=ctypes.sizeof(MemoryStatus))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return 0, 0
            return status.total // MB, status.free // MB
        found = dict(re.findall(r'^(MemTotal|MemAvailable):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M))
        return int(found.get('MemTotal', 0)) // 1024, int(found.get('MemAvailable', 0)) // 1024
    except (OSError, ValueError, AttributeError):
        return 0, 0


def shown_cards():
    names, number = set(), 0
    while True:
        device = DisplayDevice(size=ctypes.sizeof(DisplayDevice))
        if not ctypes.windll.user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
            return names
        names.add(device.name)
        number += 1


def card_from_driver(key):
    import winreg

    def value(name):
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    size = value('HardwareInformation.qwMemorySize')
    if isinstance(size, bytes):
        size = int.from_bytes(size[:8], 'little')
    vendor = re.search(r'ven_([0-9a-f]{4})', str(value('MatchingDeviceId') or ''), re.I)
    return Card(str(value('DriverDesc') or ''), VENDORS.get(vendor[1].lower(), '') if vendor else '', (size or 0) // MB)


def windows_cards():
    import winreg
    cards, shown = [], shown_cards()
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_KEY) as drivers:
        for number in range(winreg.QueryInfoKey(drivers)[0]):
            try:
                with winreg.OpenKey(drivers, winreg.EnumKey(drivers, number)) as key:
                    card = card_from_driver(key)
            except OSError:
                continue
            if card.vendor and card.name in shown:
                cards.append(card)
    return cards


def linux_cards():
    cards = []
    for folder in sorted(Path('/sys/class/drm').glob('card[0-9]*/device')):
        try:
            vendor = VENDORS.get((folder / 'vendor').read_text().strip().removeprefix('0x'), '')
            size = folder / 'mem_info_vram_total'
            cards.append(Card(vendor.upper(), vendor, int(size.read_text()) // MB if size.is_file() else 0))
        except (OSError, ValueError):
            continue
    return list(dict.fromkeys(cards))


def cards():
    try:
        found = windows_cards() if sys.platform == 'win32' else linux_cards()
    except (OSError, AttributeError):
        found = []
    if not any(card.vendor == 'nvidia' and card.memory for card in found):
        total = graphics_memory()[0]
        if total:
            found = [card for card in found if card.vendor != 'nvidia'] + [Card('NVIDIA', 'nvidia', total)]
    return tuple(found)


def ocr_graphics(found):
    if os.environ.get('OCR_DEVICE', 'auto').strip().lower() == 'cpu' or not any(card.vendor == 'nvidia' for card in found):
        return False
    try:
        return bool(importlib.metadata.version('paddlepaddle-gpu'))
    except importlib.metadata.PackageNotFoundError:
        return False


def find_lms():
    local = Path.home() / '.lmstudio' / 'bin' / ('lms.exe' if sys.platform == 'win32' else 'lms')
    return str(local) if local.is_file() else shutil.which('lms')


def has_lm_studio():
    folder = os.environ.get('LOCALAPPDATA')
    return bool(find_lms() or (folder and Path(folder, 'Programs', 'LM Studio', 'LM Studio.exe').is_file()))


def lm_is_here():
    from .llm import LLMService
    return urlsplit(LLMService().api_url).hostname in ('127.0.0.1', 'localhost', '::1')


def start_lm_studio():
    from .llm import LLMService
    lms = find_lms()
    if not lms or not lm_is_here():
        return False
    try:
        subprocess.run([lms, 'server', 'start'], capture_output=True, timeout=START_SECONDS, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    return LLMService().available_models(max_age=0) is not None


def lm_facts():
    from .llm import LLMService
    service = LLMService()
    keys = service.available_models(max_age=2)
    if keys is None:
        return {'lm_state': 'offline' if has_lm_studio() or not lm_is_here() else 'missing'}
    return {'lm_state': 'online', 'lm_models': frozenset(keys), 'lm_sight': frozenset(service.seers())}


def ready_packs():
    from .search_models import search_models
    from .sound_models import SOUND_PACKS
    from .speech import speech_models
    packs = {name for name, pack in SOUND_PACKS.items() if pack.ready()}
    if speech_models.folder and speech_models.usable():
        packs.add('speech')
    if search_models.ready():
        packs.add('search')
    return frozenset(packs)


def has_ffmpeg():
    from . import ffmpeg
    try:
        return bool(ffmpeg.ffmpeg_path())
    except ffmpeg.FFmpegError:
        return False


def disk_free():
    from ..config import Config
    try:
        return shutil.disk_usage(Config.BASE_DIR).free // MB
    except OSError:
        return 0


@functools.lru_cache(maxsize=1)
def real_hardware():
    from . import office
    from .compressor import PdfCompressor
    found = cards()
    return Machine(
        ram_total=memory()[0], cards=found, ocr=importlib.util.find_spec('rapidocr') is not None, ocr_graphics=ocr_graphics(found),
        office=tuple(name for name in office.PROGRAM_IDS if office.has_program(name)), libreoffice=bool(office.libreoffice_path()),
        ghostscript=bool(PdfCompressor.find_ghostscript()), ffmpeg=has_ffmpeg(),
    )


@functools.lru_cache(maxsize=32)
def described(path):
    facts = json.loads(Path(path).read_text(encoding='utf-8'))
    facts['cards'] = tuple(Card(**card) for card in facts.get('cards', ()))
    facts['office'] = tuple(facts.get('office', ()))
    facts.update({name: frozenset(facts[name]) for name in ('lm_models', 'lm_sight', 'packs') if name in facts})
    return Machine(**facts), frozenset(facts)


def hardware():
    path = os.environ.get('OMNICONV_MACHINE')
    return described(path)[0] if path else real_hardware()


_free = {'at': None, 'cuda': 0}
_free_lock = threading.Lock()


def cuda_free():
    with _free_lock:
        if _free['at'] is None or time.monotonic() - _free['at'] > FREE_SECONDS:
            _free.update(at=time.monotonic(), cuda=graphics_memory()[1])
        return _free['cuda']


def now(deep=True, lm=True):
    from . import ffmpeg
    path = os.environ.get('OMNICONV_MACHINE')
    fixed = hardware()
    given = described(path)[1] if path else frozenset()
    live = {'ram_free': memory()[1], **(lm_facts() if lm else {}), 'packs': ready_packs()} if set(LIVE) - given else {}
    live = {name: value for name, value in live.items() if name not in given}
    if deep and not path:
        live.update(disk_free=disk_free(), cuda_free=cuda_free() if fixed.cuda_memory else 0, video_encoder=ffmpeg.has_graphics_encoder())
    return replace(fixed, **live)


def look_again():
    from . import ffmpeg, office
    from .llm import LLMService
    for cached in (real_hardware, described, office.libreoffice_path, ffmpeg.ffmpeg_path, ffmpeg.has_graphics_encoder):
        cached.cache_clear()
    with _free_lock:
        _free['at'] = None
    LLMService().available_models(max_age=0)
