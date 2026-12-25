import hashlib
import logging
import os
import shutil

from ..steps.units import Units

logger = logging.getLogger(__name__)

SCOPE = 'answers'


class Drafts:
    def __init__(self):
        self.folder = None

    def init_app(self, app):
        self.folder = os.path.join(str(app.config['DATA_FOLDER']), 'gathering')

    def of(self, study_id):
        return Units(os.path.join(self.folder, study_id))

    def drop(self, study_id):
        shutil.rmtree(os.path.join(self.folder, study_id), ignore_errors=True)

    def clean(self):
        from ..library import library
        if self.folder and os.path.isdir(self.folder):
            for study_id in os.listdir(self.folder):
                if not library.read('SELECT id FROM library_studies WHERE id = ?', study_id):
                    self.drop(study_id)


def key_of(*parts):
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()


drafts = Drafts()
