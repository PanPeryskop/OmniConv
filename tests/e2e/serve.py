import os
import sys
import warnings

warnings.filterwarnings('ignore')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import tests
from app import create_app
from app.services.settings import settings

app = create_app()
if os.environ.get('E2E_ACCESS_CODE'):
    settings.update(access_code=os.environ['E2E_ACCESS_CODE'])
app.run(host='127.0.0.1', port=int(sys.argv[1]), debug=False, use_reloader=False, load_dotenv=False)
