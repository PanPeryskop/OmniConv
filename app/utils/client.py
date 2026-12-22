import os
import re
import uuid

from flask import current_app, g, request

COOKIE_NAME = 'oc_client'
COOKIE_MAX_AGE = 400 * 24 * 3600
VALID_ID = re.compile(r'^[0-9a-f]{32}$')
LOCAL_OWNER = 'local'


def visitor():
    if request.environ.get('omniconv.local'):
        return LOCAL_OWNER
    value = request.cookies.get(COOKIE_NAME, '')
    return value if VALID_ID.match(value) else None


def move_cookie_files(owner):
    folder = os.path.join(str(current_app.config['DATA_FOLDER']), 'cookies')
    for extension in ('.bin', '.json'):
        source, target = (os.path.join(folder, name + extension) for name in (owner, LOCAL_OWNER))
        if os.path.exists(source) and not os.path.exists(target):
            os.replace(source, target)


def take_over(owner):
    from ..services.ownership import adopt
    adopt(owner, LOCAL_OWNER)
    move_cookie_files(owner)


def init_client_id(app):
    @app.before_request
    def load_client_id():
        known = visitor()
        g.client_id = known or uuid.uuid4().hex
        g.client_id_is_new = known is None
        old = request.cookies.get(COOKIE_NAME, '')
        g.old_client_id = old if known == LOCAL_OWNER and VALID_ID.match(old) else None
        if g.old_client_id:
            take_over(old)

    @app.after_request
    def store_client_id(response):
        if getattr(g, 'old_client_id', None):
            response.delete_cookie(COOKIE_NAME, httponly=True, samesite='Lax')
        elif getattr(g, 'client_id', LOCAL_OWNER) != LOCAL_OWNER and (g.client_id_is_new or response.mimetype == 'text/html'):
            response.set_cookie(COOKIE_NAME, g.client_id, max_age=COOKIE_MAX_AGE, httponly=True, samesite='Lax')
        return response


def client_id():
    return getattr(g, 'client_id', None) or 'anonymous'
