import json
import os
import secrets
import threading

CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
CODE_LENGTH = 8
RETENTION_CHOICES = (1, 6, 24, 72, 168)


def new_access_code():
    return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


class SettingsStore:
    def __init__(self):
        self.path = None
        self._lock = threading.Lock()
        self._values = {}

    def init_app(self, app):
        folder = str(app.config['DATA_FOLDER'])
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, 'settings.json')
        with self._lock:
            self._values = self._load()
            defaults = {
                'lan_access': False,
                'tailnet_access': True,
                'access_code': new_access_code(),
                'secret': secrets.token_hex(32),
            }
            missing = {key: value for key, value in defaults.items() if key not in self._values}
            if missing:
                self._values.update(missing)
                self._save()
        hours = self._values.get('retention_hours')
        if hours in RETENTION_CHOICES:
            app.config['RESULT_RETENTION_HOURS'] = float(hours)

    def _load(self):
        try:
            with open(self.path, encoding='utf-8') as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(self._values, handle, indent=2)
        os.replace(tmp, self.path)

    def get(self, key, default=None):
        with self._lock:
            return self._values.get(key, default)

    def update(self, **values):
        with self._lock:
            self._values.update(values)
            self._save()


settings = SettingsStore()
