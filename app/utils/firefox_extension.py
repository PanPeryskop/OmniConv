import json
import logging
import re
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

SIGNATURE = 'META-INF/mozilla.rsa'
MIMETYPE = 'application/x-xpinstall'


def numbers(version):
    return tuple(int(part) for part in re.findall(r'\d+', version))


def signed_version(path):
    try:
        with zipfile.ZipFile(path) as archive:
            if SIGNATURE not in archive.namelist():
                return None
            return json.loads(archive.read('manifest.json'))['version']
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        logger.warning('The extension file %s could not be read', path.name)
        return None


def chrome_folder(root):
    places = (Path(root) / 'extension' / 'chrome', Path(root) / 'extensions' / 'build' / 'chrome')
    return next((str(place) for place in places if (place / 'manifest.json').is_file()), None)


def newest_signed(root):
    root = Path(root)
    files = [root / 'extension' / 'omniconv.xpi', *(root / 'extensions' / 'firefox' / 'web-ext-artifacts').glob('*.xpi')]
    found = [(version, path) for path in files if path.is_file() and (version := signed_version(path))]
    return max(found, key=lambda item: numbers(item[0]), default=(None, None))
