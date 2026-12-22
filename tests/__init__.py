import atexit
import gc
import os
import shutil
import tempfile
import time
from pathlib import Path

os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ['OMNICONV_ALLOWED_HOSTS'] = 'phone.test'
os.environ.setdefault('LMSTUDIO_API_URL', 'http://127.0.0.1:9/api/v1/chat')

from flask.testing import FlaskClient

from app.config import Config

FOLDER = Path(tempfile.mkdtemp(prefix='omniconv_tests_'))
tempfile.tempdir = str(FOLDER)
Config.UPLOAD_FOLDER = FOLDER / 'uploads'
Config.OUTPUT_FOLDER = FOLDER / 'outputs'
Config.DATA_FOLDER = FOLDER / 'data'


def remove_folder():
    from app.utils.doc_cache import previews
    previews.release()
    for _attempt in range(20):
        gc.collect()
        shutil.rmtree(FOLDER, ignore_errors=True)
        if not FOLDER.exists():
            return
        time.sleep(0.25)


atexit.register(remove_folder)


class PhoneClient(FlaskClient):
    def open(self, *args, **kwargs):
        from app.services.settings import settings
        kwargs['base_url'] = 'http://phone.test'
        kwargs['environ_overrides'] = {'REMOTE_ADDR': '192.168.1.50', 'HTTP_X_OMNICONV_CODE': settings.get('access_code'), **kwargs.get('environ_overrides', {})}
        return super().open(*args, **kwargs)


def other_browser(app):
    return PhoneClient(app, app.response_class, use_cookies=True)
