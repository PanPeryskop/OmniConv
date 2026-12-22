import logging
import os
import subprocess
import sys

from ..utils.exceptions import CodedError
from . import steps as engine
from .settings import settings

if sys.platform == 'win32':
    import winreg

logger = logging.getLogger(__name__)

SUPPORTED = sys.platform == 'win32'
ROOT = r'Software\Classes\SystemFileAssociations'
KEY = 'OmniConv'
APP_FOLDER = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SENDER = os.path.join(APP_FOLDER, 'app', 'workers', 'send.py')
ICON = os.path.join(APP_FOLDER, 'app', 'static', 'ico.ico')
ACTIONS = {
    'smaller': [{'id': 'compress', 'options': {}}],
    'pdf': [{'id': 'convert', 'options': {'format': 'pdf'}}],
    'searchable': [{'id': 'searchable', 'options': {}}],
    'transcript': [{'id': 'transcript', 'options': {}}],
}
TEXTS = {
    'en': {'smaller': 'Make smaller', 'pdf': 'Change to PDF', 'searchable': 'Recognize text (searchable PDF)', 'transcript': 'Write down what is said'},
    'pl': {'smaller': 'Zmniejsz', 'pdf': 'Zamień na PDF', 'searchable': 'Rozpoznaj tekst (PDF z wyszukiwaniem)', 'transcript': 'Spisz, co mówią'},
    'de': {'smaller': 'Verkleinern', 'pdf': 'In PDF umwandeln', 'searchable': 'Text erkennen (durchsuchbares PDF)', 'transcript': 'Gesprochenes aufschreiben'},
    'es': {'smaller': 'Reducir', 'pdf': 'Convertir a PDF', 'searchable': 'Reconocer texto (PDF con búsqueda)', 'transcript': 'Escribir lo que se dice'},
}


def fits(action, extension):
    steps = engine.checked_steps(ACTIONS[action])
    if action == 'pdf' and extension == 'pdf':
        return False
    try:
        engine.expected_types(steps, [extension])
        return True
    except CodedError:
        return False


def actions_by_type():
    types = {extension for steps in ACTIONS.values() for extension in engine.STEPS[steps[0]['id']].accepts}
    found = {extension: [action for action in ACTIONS if fits(action, extension)] for extension in sorted(types)}
    return {extension: actions for extension, actions in found.items() if actions}


def interpreter():
    quiet = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    return quiet if os.path.isfile(quiet) else sys.executable


def command(action):
    port = os.environ.get('OMNICONV_PORT', '5000')
    return subprocess.list2cmdline([interpreter(), SENDER, action, port]) + ' "%1"'


def delete_tree(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                delete_tree(f'{path}\\{child}')
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def write(path, **values):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        for name, value in values.items():
            winreg.SetValueEx(key, '' if name == 'default' else name, 0, winreg.REG_SZ, value)


def install(language):
    texts = TEXTS.get(language, TEXTS['en'])
    for extension, actions in actions_by_type().items():
        base = rf'{ROOT}\.{extension}\shell\{KEY}'
        delete_tree(base)
        write(base, MUIVerb='OmniConv', Icon=ICON, SubCommands='')
        for number, action in enumerate(actions, 1):
            entry = rf'{base}\shell\{number}{action}'
            write(entry, MUIVerb=texts[action])
            write(rf'{entry}\command', default=command(action))


def remove():
    for extension in actions_by_type():
        delete_tree(rf'{ROOT}\.{extension}\shell\{KEY}')


def installed_command():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf'{ROOT}\.pdf\shell\{KEY}\shell\1smaller\command') as key:
            return winreg.QueryValueEx(key, '')[0]
    except OSError:
        return None


def enabled():
    return SUPPORTED and bool(settings.get('windows_menu'))


def turn(on, language):
    if not SUPPORTED:
        raise CodedError('err_menu_failed', 'This works only on Windows')
    try:
        if on:
            install(language)
        else:
            remove()
    except OSError as error:
        raise CodedError('err_menu_failed', 'The Windows menu could not be changed') from error
    settings.update(windows_menu=language if on else '')


def refresh():
    if enabled() and installed_command() != command('smaller'):
        try:
            install(settings.get('windows_menu'))
        except OSError:
            logger.warning('The Windows menu could not be refreshed', exc_info=True)
