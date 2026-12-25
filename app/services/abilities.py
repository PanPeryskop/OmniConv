from dataclasses import dataclass, field

from ..utils.exceptions import CodedError
from . import machine, model_plan
from .search_models import search_models
from .settings import settings
from .sound_models import SOUND_PACKS
from .speech import speech_models

READY, DOWNLOAD, START_LM, LIMITED, UNAVAILABLE = STATES = ('ready', 'download', 'start_lm', 'limited', 'unavailable')
USABLE = (READY, LIMITED)
OFFERS = ('start_lm', 'install_lm', 'get_model', 'download', 'install_office')
LM_STUDIO_URL = 'https://lmstudio.ai/download'
MODEL_URL = 'https://lmstudio.ai/models/{}'
LIBREOFFICE_URL = 'https://www.libreoffice.org/download/download-libreoffice/'
PACK_SIZES = {
    'speech': lambda: speech_models.status()['size'],
    'search': lambda: search_models.status()['size'],
    **{name: lambda pack=pack: pack.status()['size'] for name, pack in SOUND_PACKS.items()},
}
PACK_REASONS = tuple(f'{name}_missing' for name in PACK_SIZES)
NEED_ERRORS = {'lm_offline': 'err_need_lm_offline', 'lm_missing': 'err_need_lm_missing', 'model_missing': 'err_need_model_missing', 'weak': 'err_need_weak'}
ABILITIES = {}


@dataclass(frozen=True)
class Block:
    reason: str
    state: str = UNAVAILABLE
    offer: dict = None
    details: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Variant:
    id: str
    blocked: object = lambda _computer: None
    state: str = READY
    details: object = lambda _computer: {}


@dataclass(frozen=True)
class Ability:
    id: str
    variants: tuple
    lm: bool = False


def add(ability_id, *variants, lm=False):
    ABILITIES[ability_id] = Ability(ability_id, variants, lm)


def answer(ability, state, text, variant=None, reason=None, offer=None, details=None):
    return {'id': ability.id, 'state': state, 'variant': variant, 'reason': reason, 'offer': offer, 'details': details or {}, 'text': text}


def choose(ability_id, computer=None):
    ability, computer = ABILITIES[ability_id], computer or machine.now()
    blocks = []
    for variant in ability.variants:
        block = variant.blocked(computer)
        if not block:
            better = next((found for found in blocks if found.offer), None) if variant.state == LIMITED else None
            return answer(
                ability, variant.state, f'ability_{ability.id}_{variant.id}', variant.id,
                better and better.reason, better and better.offer, {**(better.details if better else {}), **variant.details(computer)},
            )
        blocks.append(block)
    block = next((found for found in blocks if found.offer), blocks[0])
    return answer(ability, block.state, f'ability_why_{block.reason}', None, block.reason, block.offer, block.details)


def check(names):
    if not names:
        return []
    computer = machine.now(deep=False, lm=any(ABILITIES[name].lm for name in names))
    return [choose(name, computer) for name in names]


def ready(names):
    return all(found['state'] in USABLE for found in check(names))


def as_need(found, local):
    ready = found['state'] in USABLE
    return {'name': found['id'], 'ready': ready, 'blocks': not ready and found['reason'] not in PACK_REASONS, **for_client(found, local)}


def require(names):
    blocked = [found for found in check(names) if found['state'] not in USABLE]
    if blocked:
        first = min(blocked, key=lambda found: found['reason'] in PACK_REASONS)
        code = f'err_{first["id"]}_model_missing' if first['reason'] in PACK_REASONS else NEED_ERRORS[first['reason']]
        raise CodedError(code, 'A part that this step needs is not ready', **first['details'])


def for_client(found, local):
    return found if local else {**found, 'offer': None}


def level_now(computer):
    fitting = model_plan.options('main', computer.card_gb, computer.ram_gb)
    return fitting[0]['level'] if fitting else model_plan.LEVELS[0]


def pack(name):
    def blocked(computer):
        if name in computer.packs:
            return None
        size = PACK_SIZES[name]()
        return Block(f'{name}_missing', DOWNLOAD, {'kind': 'download', 'name': name, 'size': size}, {'size': size})
    return blocked


def model(find):
    def blocked(computer):
        key = find(computer)
        if computer.lm_state == 'online':
            if model_plan.among(key, computer.lm_models):
                return None
            if not key:
                return Block('weak')
            info = model_plan.known(key)
            details = {'model': key, **({'gb': info['gb']} if info else {})}
            offer = {'kind': 'get_model', 'url': MODEL_URL.format(key), **details} if '/' in key else None
            return Block('model_missing', DOWNLOAD, offer, details)
        if computer.lm_state == 'missing':
            return Block('lm_missing', DOWNLOAD, {'kind': 'install_lm', 'url': LM_STUDIO_URL}) if key else Block('weak')
        return Block('lm_offline', START_LM, {'kind': 'start_lm'})
    return blocked


def on_card(find):
    def blocked(computer):
        info = model_plan.known(find(computer))
        return Block('slow') if info and info['gb'] > computer.card_gb else None
    return blocked


def all_of(*checks):
    return lambda computer: next((block for block in (check(computer) for check in checks) if block), None)


def needs(name, reason):
    return lambda computer: None if getattr(computer, name) else Block(reason)


def language_model(computer):
    return model_plan.text_model('LLM_ANKI_MODEL', computer.card_gb, computer.ram_gb, computer.lm_models, settings.get('machine_level', 'auto'))


def translation_model(computer):
    return model_plan.text_model('LLM_TEXT_MODEL', computer.card_gb, computer.ram_gb, computer.lm_models, settings.get('machine_level', 'auto'))


def picture_model(computer):
    level = settings.get('machine_level', 'auto')
    main = model_plan.text_model(None, computer.card_gb, computer.ram_gb, computer.lm_models, level)
    return model_plan.sight_model(main, computer.card_gb, computer.ram_gb, computer.lm_models, computer.lm_sight, level)


def add_model(ability_id, find):
    def named(computer):
        return {'model': find(computer)}
    ready = model(find)
    add(ability_id, Variant('card', all_of(ready, on_card(find)), details=named), Variant('slow', ready, LIMITED, named), lm=True)


def has_office(computer):
    return {'word', 'powerpoint'} <= set(computer.office)


def office_missing(computer):
    if has_office(computer) or computer.libreoffice:
        return None
    return Block('office_missing', DOWNLOAD, {'kind': 'install_office', 'url': LIBREOFFICE_URL})


ON_GRAPHICS = needs('cuda_memory', 'no_card')
OCR_READY = needs('ocr', 'ocr_missing')
VIDEO_READY = needs('ffmpeg', 'ffmpeg_missing')

add('ocr', Variant('card', all_of(OCR_READY, needs('ocr_graphics', 'no_card'))), Variant('cpu', OCR_READY))
add_model('model', language_model)
add_model('translate', translation_model)
add_model('sight', picture_model)
add('forms', Variant('full', model(language_model)), Variant('simple', state=LIMITED), lm=True)
add('speech', Variant('card', all_of(pack('speech'), ON_GRAPHICS)), Variant('cpu', pack('speech')))
add('speakers', Variant('ready', pack('speakers')))
add('voice', Variant('ready', pack('voice')))
add('unbend', Variant('ready', pack('unbend')))
add('background', Variant('ready', pack('background')))
add('erase', Variant('ready', pack('erase')))
add('clean', Variant('ready', all_of(VIDEO_READY, pack('clean'))))
add('search', Variant('ready', pack('search')), Variant('simple', state=LIMITED))
add('office', Variant('office', lambda computer: None if has_office(computer) else Block('office_missing')), Variant('libreoffice', office_missing), Variant('simple', state=LIMITED))
add('video', Variant('card', all_of(VIDEO_READY, needs('video_encoder', 'no_card'))), Variant('cpu', VIDEO_READY))
add('compress', Variant('full', needs('ghostscript', 'ghostscript_missing')), Variant('simple', state=LIMITED))
