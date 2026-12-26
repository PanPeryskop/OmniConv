import json
import os
import re
from pathlib import Path

from .model import DocumentError, as_dict, from_dict

CONTENT = 'document.json'
PICTURES = 'pictures'
SAFE_NAME = re.compile(r'[\w-]+\.(?:png|jpg)')


class DocumentStore:
    def __init__(self, folder):
        self.folder = Path(folder)

    def picture_path(self, name):
        if not SAFE_NAME.fullmatch(name or ''):
            raise DocumentError('err_document_damaged', 'Wrong name of a picture')
        return self.folder / PICTURES / name

    def add_picture(self, name, data):
        path = self.picture_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return name

    def picture(self, name):
        path = self.picture_path(name)
        return path.read_bytes() if path.is_file() else b''

    def save(self, document):
        self.folder.mkdir(parents=True, exist_ok=True)
        draft = self.folder / f'{CONTENT}.part'
        draft.write_text(json.dumps(as_dict(document), ensure_ascii=False), encoding='utf-8')
        os.replace(draft, self.folder / CONTENT)

    def load(self):
        try:
            content = json.loads((self.folder / CONTENT).read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise DocumentError('err_document_damaged', 'The saved document cannot be read') from error
        return from_dict(content)
