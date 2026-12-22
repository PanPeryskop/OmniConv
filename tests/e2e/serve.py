import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings('ignore')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import tests
from app import create_app
from app.services.settings import settings
from app.services.speech import speech_models

app = create_app()
if os.environ.get('E2E_ACCESS_CODE'):
    settings.update(access_code=os.environ['E2E_ACCESS_CODE'])
if os.environ.get('E2E_SPEECH') == 'fake':
    from tests.fakes import fake_speech
    fake_speech.install()
elif os.environ.get('E2E_SPEECH'):
    speech_models.folder = Path(os.environ['E2E_SPEECH'])
app.run(host='127.0.0.1', port=int(sys.argv[1]), debug=False, use_reloader=False, load_dotenv=False)
