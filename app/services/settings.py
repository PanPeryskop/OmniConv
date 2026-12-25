import filecmp
import json
import logging
import os
import secrets
import shutil
import threading

from ..utils.protect import read_protected, write_protected

logger = logging.getLogger(__name__)

CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
CODE_LENGTH = 8
RETENTION_CHOICES = (1, 6, 24, 72, 168, 0)
START_PAGES = ('/', '/compress', '/recordings', '/recipes', '/youtube', '/pdf', '/chat', '/anki', '/jobs')
SECRET_KEYS = ('access_code', 'secret')
DEFAULTS = {'lan_access': False, 'tailnet_access': False, 'extensions': [], 'night_hour': 23, 'watched': [], 'windows_menu': '', 'machine_level': 'auto'}


def new_access_code():
    return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def read_json(path):
    with open(path, encoding='utf-8') as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError('The settings are not an object')
    return data


class SettingsStore:
    def __init__(self):
        self.path = None
        self.secrets_path = None
        self._lock = threading.Lock()
        self._values = {}
        self._read_from = None
        self._known_secrets = {}

    def init_app(self, app):
        folder = str(app.config['DATA_FOLDER'])
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, 'settings.json')
        self.secrets_path = os.path.join(folder, 'secrets.bin')
        with self._lock:
            self._read_from = None
            loaded = self._load()
            self._known_secrets = self._load_secrets()
            stored = {**loaded, **self._known_secrets}
            fresh = {'access_code': new_access_code(), 'secret': secrets.token_hex(32)}
            self._values = {**DEFAULTS, **fresh, **stored}
            self._store_at_start(loaded)
        hours = self._values.get('retention_hours')
        if hours in RETENTION_CHOICES:
            app.config['RESULT_RETENTION_HOURS'] = float(hours)

    def _store_at_start(self, loaded):
        try:
            if any(self._values[key] != self._known_secrets.get(key) for key in SECRET_KEYS):
                self._save_secrets()
            if self._read_from != self.path or loaded != self._public_values():
                self._save()
            if any(key in loaded for key in SECRET_KEYS):
                self._save()
            if not self._same_copy():
                shutil.copyfile(self.path, self.path + '.bak')
        except OSError:
            logger.exception('The settings could not be saved')

    def _same_copy(self):
        try:
            return filecmp.cmp(self.path, self.path + '.bak', shallow=False)
        except FileNotFoundError:
            return False

    def _public_values(self):
        return {key: value for key, value in self._values.items() if key not in SECRET_KEYS}

    def _load(self):
        for path in (self.path, self.path + '.bak'):
            try:
                found = read_json(path)
                self._read_from = path
                return found
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as error:
                logger.error('The settings file %s is damaged and was set aside: %s', os.path.basename(path), error)
                self._set_aside(path)
        return {}

    @staticmethod
    def _set_aside(path):
        try:
            os.replace(path, path + '.broken')
        except OSError:
            logger.warning('The damaged file %s could not be moved', path)

    def _load_secrets(self):
        try:
            data = json.loads(read_protected(self.secrets_path))
            return {key: data[key] for key in SECRET_KEYS if isinstance(data.get(key), str) and data[key]}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as error:
            logger.error('The access code could not be read, so a new one was made: %s', error)
            return {}

    def _save(self):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(self._public_values(), handle, indent=2)
        if os.path.exists(self.path):
            os.replace(self.path, self.path + '.bak')
        os.replace(tmp, self.path)

    def _save_secrets(self):
        tmp = self.secrets_path + '.tmp'
        write_protected(tmp, json.dumps({key: self._values[key] for key in SECRET_KEYS}).encode())
        os.replace(tmp, self.secrets_path)

    def get(self, key, default=None):
        with self._lock:
            return self._values.get(key, default)

    def update(self, **values):
        with self._lock:
            self._values.update(values)
            self._save()
            if any(key in SECRET_KEYS for key in values):
                self._save_secrets()


settings = SettingsStore()
