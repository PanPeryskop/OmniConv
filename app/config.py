import os
from pathlib import Path


class Config:
    BASE_DIR = Path(__file__).parent.parent
    UPLOAD_FOLDER = BASE_DIR / 'uploads'
    OUTPUT_FOLDER = BASE_DIR / 'outputs'
    DATA_FOLDER = BASE_DIR / 'data'

    SECRET_KEY = os.environ.get('SECRET_KEY')
    MAX_CONTENT_LENGTH = int(float(os.environ.get('OMNICONV_MAX_UPLOAD_MB', '10240')) * 1024 * 1024)
    PORT = int(os.environ.get('OMNICONV_PORT', '5000'))

    UPLOAD_HOURS = 24
    MEDIA_UPLOAD_HOURS = 1
    RESULT_RETENTION_HOURS = float(os.environ.get('OMNICONV_RETENTION_HOURS', '24'))
