import os
import tempfile

from ..services.sharepoint_downloader import MAX_COOKIE_FILE_BYTES, parse_cookie_file

HEADER = '# Netscape HTTP Cookie File\n'


def request_cookie_file(data):
    text = (data or {}).get('cookies')
    if not isinstance(text, str) or not text.strip() or len(text.encode('utf-8')) > MAX_COOKIE_FILE_BYTES:
        return None
    if not text.lstrip().startswith('# Netscape') and not text.lstrip().startswith('# HTTP Cookie File'):
        text = HEADER + text
    fd, path = tempfile.mkstemp(prefix='oc_cookies_', suffix='.txt')
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text if text.endswith('\n') else text + '\n')
    try:
        parse_cookie_file(path)
    except ValueError:
        remove_quietly(path)
        return None
    return path


def remove_quietly(path):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
