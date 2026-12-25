import json
import os
from pathlib import Path

CATALOG = json.loads((Path(__file__).parents[1] / 'model_catalog.json').read_text(encoding='utf-8'))['models']
LEVELS = ('saving', 'middle', 'best')
LEVEL_CHOICES = ('auto', *LEVELS)
ENV_KEYS = {'main': 'LLM_MODEL', 'ocr': 'LLM_OCR_MODEL'}


def of_role(role):
    return [model for model in CATALOG if model['role'] == role]


DEFAULT_MODEL = of_role('main')[0]['key']
DEFAULT_OCR_MODEL = of_role('ocr')[0]['key']


def short(key):
    return key.split('/')[-1].lower()


def known(key):
    return next((model for model in CATALOG if key and short(model['key']) == short(key)), None)


def among(key, keys):
    return bool(key) and short(key) in {short(other) for other in keys or ()}


def fits(model, card, ram):
    return any(card >= rule.get('card', 0) and ram >= rule.get('ram', 0) for rule in model['fits'])


def options(role, card, ram, level='auto'):
    fitting = [model for model in of_role(role) if fits(model, card, ram)]
    if level not in LEVELS:
        return fitting
    allowed = [model for model in fitting if LEVELS.index(model['level']) <= LEVELS.index(level)]
    if any(model['level'] == level for model in allowed):
        return allowed
    return [model for model in of_role(role) if model['level'] == level][::-1] + allowed


def pick(role, card, ram, installed, level='auto'):
    found = options(role, card, ram, level)
    fresh = [model for model in found if not model.get('retired')]
    return next((model for model in found if among(model['key'], installed)), None) or next(iter(fresh), None)


def setup_plan(card, ram, installed, env):
    plan = {}
    for role in ('main', 'ocr'):
        if env.get(ENV_KEYS[role]):
            plan[role] = {'key': env[ENV_KEYS[role]], 'state': 'env'}
            continue
        model = pick(role, card, ram, installed)
        have = model is not None and among(model['key'], installed)
        main = known(plan['main']['key']) if role == 'ocr' and 'main' in plan else None
        if main and main['sight'] and not have:
            plan[role] = {'key': plan['main']['key'], 'state': 'main'}
        elif model:
            plan[role] = {'key': model['key'], 'state': 'have' if have else 'get'}
    return plan


def main_model(card, ram, installed, level='auto'):
    if level == 'auto' and among(DEFAULT_MODEL, installed):
        return DEFAULT_MODEL
    model = pick('main', card, ram, installed, level)
    if model and among(model['key'], installed):
        return model['key']
    have = next((other for other in of_role('main') if among(other['key'], installed)), None)
    found = have or model
    return found and found['key']


def text_model(setting, card, ram, installed, level='auto'):
    return (setting and os.environ.get(setting)) or os.environ.get('LLM_MODEL') or main_model(card, ram, installed, level)


def sight_model(main, card, ram, installed, seers, level='auto'):
    if os.environ.get('LLM_OCR_MODEL'):
        return os.environ['LLM_OCR_MODEL']
    have = next((model for model in of_role('ocr') if among(model['key'], installed)), None)
    if have:
        return have['key']
    if among(main, installed):
        if among(main, seers):
            return main
    elif known(main) and known(main)['sight']:
        return main
    model = pick('ocr', card, ram, installed, level)
    return model and model['key']
