import atexit
import os
import shutil
import tempfile
from pathlib import Path

os.environ['PYTHON_DOTENV_DISABLED'] = '1'
os.environ.setdefault('LMSTUDIO_API_URL', 'http://127.0.0.1:9/api/v1/chat')

from app.config import Config

FOLDER = Path(tempfile.mkdtemp(prefix='omniconv_tests_'))
Config.UPLOAD_FOLDER = FOLDER / 'uploads'
Config.OUTPUT_FOLDER = FOLDER / 'outputs'
Config.DATA_FOLDER = FOLDER / 'data'

atexit.register(shutil.rmtree, FOLDER, True)
