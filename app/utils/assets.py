import gzip
import os
import threading
from collections import OrderedDict

from flask import current_app, request

YEAR = 365 * 24 * 3600
MONTH = 30 * 24 * 3600
MIN_SIZE = 1024
KEPT_FILES = 300
TEXT_TYPES = ('text/', 'application/json', 'application/javascript', 'application/manifest+json', 'image/svg+xml')

packed = OrderedDict()
lock = threading.Lock()


def stamp(filename):
    try:
        info = os.stat(os.path.join(current_app.static_folder, filename))
    except (OSError, ValueError):
        return None
    return f'{info.st_mtime_ns:x}{info.st_size:x}'


def add_version(endpoint, values):
    if endpoint == 'static' and values.get('filename') and 'v' not in values:
        version = stamp(values['filename'])
        if version:
            values['v'] = version


def set_cache(response):
    if request.endpoint != 'static' or response.status_code not in (200, 304):
        return
    filename = (request.view_args or {}).get('filename', '')
    if request.args.get('v') and request.args['v'] == stamp(filename):
        response.headers['Cache-Control'] = f'public, max-age={YEAR}, immutable'
    elif filename.endswith(('.woff2', '.woff')):
        response.headers['Cache-Control'] = f'public, max-age={MONTH}'


def pack(response):
    key = (request.view_args['filename'], stamp(request.view_args['filename'])) if request.endpoint == 'static' else None
    with lock:
        if key in packed:
            packed.move_to_end(key)
            return packed[key]
    data = gzip.compress(response.get_data(), 6, mtime=0)
    if key:
        with lock:
            packed[key] = data
            while len(packed) > KEPT_FILES:
                packed.popitem(last=False)
    return data


def compress(response):
    if not response.mimetype.startswith(TEXT_TYPES) or response.mimetype == 'text/event-stream':
        return
    static = request.endpoint == 'static'
    response.vary.add('Accept-Encoding')
    if (
        request.method != 'GET' or response.status_code != 200 or 'gzip' not in request.accept_encodings
        or 'Content-Encoding' in response.headers or 'Content-Disposition' in response.headers and not static
        or response.is_streamed and not static or (response.content_length or 0) < MIN_SIZE
    ):
        return
    body = response.response
    response.direct_passthrough = False
    response.set_data(pack(response))
    if hasattr(body, 'close'):
        body.close()
    response.headers['Content-Encoding'] = 'gzip'
    etag, _weak = response.get_etag()
    if etag:
        response.set_etag(etag, weak=True)


def finish(response):
    set_cache(response)
    compress(response)
    return response


def init_assets(app):
    app.url_defaults(add_version)
    app.after_request(finish)
