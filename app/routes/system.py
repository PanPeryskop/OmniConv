import logging
import os
import subprocess
import sys

from flask import Blueprint, abort, current_app, redirect, render_template, request, send_file

from ..services import model_plan
from ..services.job_registry import registry
from ..services.ownership import adopt_all, other_data
from ..services.settings import RETENTION_CHOICES, START_PAGES, new_access_code, settings
from ..utils.client import LOCAL_OWNER, move_cookie_files
from ..utils.firefox_extension import MIMETYPE, chrome_folder, newest_signed
from ..utils.local import is_local_request, local_only
from ..utils.network import ACCESS_COOKIE, ACCESS_MAX_AGE, access, extensions, get_local_ip, is_encrypted, lan_server, refresh_tailnet_access, tailnet_address, tailnet_sites
from .api_common import api_response, json_body

logger = logging.getLogger(__name__)

system_bp = Blueprint('system', __name__)


def safe_next(value):
    if not value or not value.startswith('/') or value.startswith(('//', '/\\', '/connect')) or any(ord(c) < 32 for c in value):
        return '/'
    return value


@system_bp.route('/connect', methods=['GET', 'POST'])
def connect():
    target = safe_next(request.values.get('next'))
    address = request.environ.get('omniconv.client') or request.remote_addr
    if is_local_request() or request.environ.get('omniconv.tailnet'):
        return redirect(target)
    code = request.form.get('code')
    if access.check_cookie(request.cookies.get(ACCESS_COOKIE)):
        return redirect(target)
    if not settings.get('lan_access') or not code:
        return render_template('connect.html', target=target, enabled=bool(settings.get('lan_access')), error=None)
    if access.check_code(code, address):
        response = redirect(target)
        response.set_cookie(ACCESS_COOKIE, access.token(), max_age=ACCESS_MAX_AGE, httponly=True, samesite='Lax', secure=is_encrypted(request.environ))
        return response
    blocked = access.blocked(address)
    page = render_template('connect.html', target=target, enabled=True, error='connect_blocked' if blocked else 'connect_wrong_code')
    return page, 429 if blocked else 401


def server_port():
    return int(request.environ.get('SERVER_PORT') or current_app.config['PORT'])


def tailnet_state():
    address = tailnet_address.get()
    if not address or not is_local_request():
        return None
    enabled = bool(settings.get('tailnet_access'))
    return {'enabled': enabled, 'url': f'http://{address}:{server_port()}' if enabled else None}


def install_url():
    return tailnet_sites.get().get(server_port()) if settings.get('tailnet_access') else None


def network_state(private=False):
    enabled = bool(settings.get('lan_access'))
    if enabled and is_local_request() and lan_server.address != get_local_ip():
        lan_server.start(current_app._get_current_object(), server_port())
    local = is_local_request()
    url = f'http://{lan_server.address}:{lan_server.port}' if private and enabled and lan_server.running else None
    return {
        'local': local,
        'enabled': enabled,
        'running': lan_server.running,
        'url': url,
        'code': settings.get('access_code') if private and enabled else None,
        'tailnet': tailnet_state(),
        'install_url': install_url(),
    }


@system_bp.route('/api/network', methods=['GET'])
def get_network():
    return api_response(data=network_state())


@system_bp.route('/api/network', methods=['POST'])
@local_only
def update_network():
    data = json_body()
    if data.get('rotate') is True:
        settings.update(access_code=new_access_code())
    if isinstance(data.get('tailnet'), bool):
        settings.update(tailnet_access=data['tailnet'])
        refresh_tailnet_access(current_app._get_current_object(), server_port())
    if isinstance(data.get('enabled'), bool):
        settings.update(lan_access=data['enabled'])
        if not data['enabled']:
            lan_server.stop()
        elif not lan_server.start(current_app._get_current_object(), server_port()):
            settings.update(lan_access=False)
            error = {'type': 'NetworkError', 'code': 'err_network_start', 'message': 'Network access could not be started'}
            return api_response(error=error, success=False), 503
    return api_response(data=network_state(private=True))


@system_bp.route('/api/access', methods=['POST'])
def check_access():
    return api_response(data={'allowed': True})


def settings_state():
    return {
        'local': is_local_request(),
        'port': server_port(),
        'retention_hours': current_app.config['RESULT_RETENTION_HOURS'],
        'start_page': settings.get('start_page', '/'),
        'machine_level': settings.get('machine_level', 'auto'),
        'retention_choices': list(RETENTION_CHOICES),
        'results_folder': str(current_app.config['OUTPUT_FOLDER']) if is_local_request() else None,
        'extensions': extensions.state() if is_local_request() else None,
        'other_data': other_data(LOCAL_OWNER) if is_local_request() else None,
        'extension_version': newest_signed(current_app.config['BASE_DIR'])[0],
        'chrome_folder': chrome_folder(current_app.config['BASE_DIR']) if is_local_request() else None,
    }


@system_bp.route('/api/settings/models', methods=['GET'])
@local_only
def get_models():
    from ..services.llm import LLMService
    service = LLMService()
    models = {}
    for role, model in service.roles().items():
        models.setdefault(model, []).append(role)
    return api_response(data={
        'online': service.available_models(max_age=5) is not None,
        'models': [{'roles': roles, 'model': model, 'status': service.model_status(model)} for model, roles in models.items()],
    })


@system_bp.route('/api/settings', methods=['GET'])
def get_settings():
    return api_response(data=settings_state())


@system_bp.route('/api/settings', methods=['POST'])
@local_only
def update_settings():
    data = json_body()
    if 'start_page' in data:
        if data['start_page'] not in START_PAGES:
            return api_response(error={'type': 'InvalidRequestError', 'message': 'Unknown start page'}, success=False), 400
        settings.update(start_page=data['start_page'])
        return api_response(data=settings_state())
    if 'machine_level' in data:
        if data['machine_level'] not in model_plan.LEVEL_CHOICES:
            return api_response(error={'type': 'InvalidRequestError', 'message': 'Unknown level'}, success=False), 400
        settings.update(machine_level=data['machine_level'])
        return api_response(data=settings_state())
    hours = data.get('retention_hours')
    if isinstance(hours, bool) or hours not in RETENTION_CHOICES:
        choices = ', '.join(str(choice) for choice in RETENTION_CHOICES)
        error = {'type': 'InvalidRequestError', 'message': f'retention_hours must be one of: {choices}'}
        return api_response(error=error, success=False), 400
    settings.update(retention_hours=hours)
    current_app.config['RESULT_RETENTION_HOURS'] = float(hours)
    registry.set_retention(hours)
    return api_response(data=settings_state())


@system_bp.route('/api/settings/adopt', methods=['POST'])
@local_only
def adopt_other_data():
    for owner in adopt_all(LOCAL_OWNER):
        move_cookie_files(owner)
    return api_response(data=settings_state())


@system_bp.route('/api/settings/extensions', methods=['GET'])
def get_extensions():
    return api_response(data=extensions.state() if is_local_request() else {'allowed': 0, 'waiting': False})


@system_bp.route('/api/settings/extensions', methods=['POST'])
@local_only
def update_extensions():
    data = json_body()
    if data.get('allow') is True:
        extensions.allow_waiting()
    elif data.get('allow') is False:
        extensions.refuse_waiting()
    else:
        extensions.forget()
    return api_response(data=settings_state())


@system_bp.route('/omniconv.xpi', methods=['GET'])
def firefox_extension():
    _version, path = newest_signed(current_app.config['BASE_DIR'])
    if not path:
        abort(404)
    return send_file(path, mimetype=MIMETYPE, max_age=0)


@system_bp.route('/api/settings/open-results', methods=['POST'])
@local_only
def open_results():
    folder = str(current_app.config['OUTPUT_FOLDER'])
    try:
        if sys.platform == 'win32':
            os.startfile(folder)
        else:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', folder])
    except OSError as e:
        logger.warning('Could not open the results folder: %s', e)
        return api_response(error={'type': 'SystemError', 'message': 'The folder could not be opened'}, success=False), 500
    return api_response(data={'opened': True})
