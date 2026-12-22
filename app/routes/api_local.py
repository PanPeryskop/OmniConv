import os
import subprocess
import sys
import threading

from flask import Blueprint

from ..services import steps as engine
from ..services import watched, windows_menu
from ..services.beside import put_beside
from ..services.job_registry import registry
from ..services.recipes import READY, recipes
from ..services.settings import settings
from ..services.step_jobs import night_start, step_jobs
from ..services.watched import watched_folders
from ..utils.client import client_id
from ..utils.exceptions import CodedError
from ..utils.file_handler import generate_file_id
from ..utils.local import local_only
from .api_anki import handle_anki_error
from .api_common import api_response, json_body, text_field
from .api_steps import check_needs, ui_language

local_bp = Blueprint('local', __name__)
local_bp.register_error_handler(CodedError, handle_anki_error)

PICKER = (
    'import ctypes, sys, tkinter; from tkinter import filedialog; sys.platform == "win32" and ctypes.windll.shcore.SetProcessDpiAwareness(1); root = tkinter.Tk(); root.withdraw(); root.attributes("-topmost", True); '
    'sys.stdout.reconfigure(encoding="utf-8"); print(filedialog.askdirectory(parent=root, mustexist=True))'
)
PICK_SECONDS = 600
picking = threading.Lock()


def automation():
    return {
        'folders': watched_folders.describe(), 'actions': [*(f'step:{name}' for name in watched.SINGLE_STEPS), *(f'ready:{name}' for name in READY)],
        'recipes': [{'action': f'recipe:{recipe["id"]}', 'title': recipe['title']} for recipe in recipes.list(client_id())],
        'menu': {'supported': windows_menu.SUPPORTED, 'on': windows_menu.enabled()},
        'night_hour': settings.get('night_hour'), 'night_starts_at': night_start(),
    }


@local_bp.route('/local/automation', methods=['GET'])
@local_only
def get_automation():
    return api_response(data=automation())


@local_bp.route('/local/automation', methods=['POST'])
@local_only
def update_automation():
    data = json_body()
    if 'night_hour' in data:
        hour = data['night_hour']
        if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise CodedError('err_generic', 'The hour must be between 0 and 23')
        settings.update(night_hour=hour)
    if isinstance(data.get('menu'), bool):
        windows_menu.turn(data['menu'], ui_language(data))
    return api_response(data=automation())


@local_bp.route('/local/pick-folder', methods=['POST'])
@local_only
def pick_folder():
    if not picking.acquire(blocking=False):
        raise CodedError('err_watched_picking', 'The folder window is already open')
    try:
        found = subprocess.run([sys.executable, '-c', PICKER], capture_output=True, text=True, encoding='utf-8', timeout=PICK_SECONDS, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise CodedError('err_watched_picker', 'The folder window could not be opened') from error
    finally:
        picking.release()
    return api_response(data={'path': os.path.normpath(found) if found else ''})


@local_bp.route('/local/folders', methods=['POST'])
@local_only
def add_folder():
    data = json_body()
    watched_folders.add(text_field(data, 'path', 1000), text_field(data, 'action', 100), ui_language(data))
    return api_response(data=automation())


@local_bp.route('/local/folders/<folder_id>', methods=['PUT'])
@local_only
def change_folder(folder_id):
    watched_folders.change(folder_id, text_field(json_body(), 'action', 100))
    return api_response(data=automation())


@local_bp.route('/local/folders/<folder_id>', methods=['DELETE'])
@local_only
def remove_folder(folder_id):
    watched_folders.remove(folder_id)
    return api_response(data=automation())


@local_bp.route('/local/send', methods=['POST'])
@local_only
def send_file():
    data = json_body()
    action, path = text_field(data, 'action', 40), text_field(data, 'path', 2000)
    if action not in windows_menu.ACTIONS:
        raise CodedError('err_steps_unknown', 'Unknown action')
    if not os.path.isabs(path) or not os.path.isfile(path):
        raise CodedError('err_file_missing', 'File not found')
    name, folder = os.path.basename(path), os.path.dirname(path)
    steps = engine.checked_steps(windows_menu.ACTIONS[action])
    try:
        engine.expected_types(steps, [os.path.splitext(name)[1].lstrip('.').lower()])
        check_needs(steps)
    except CodedError as error:
        job_id = generate_file_id()
        registry.start(job_id, client_id(), 'steps', name, src=os.path.splitext(name)[1].lstrip('.').lower(), dst=steps[0]['id'])
        registry.fail(job_id, str(error), error.code)
        step_jobs.announce('failed', name)
        raise

    def deliver(made):
        placed = put_beside(made, folder)
        step_jobs.announce('ready', ', '.join(placed))

    label = 'convert:pdf' if action == 'pdf' else steps[0]['id']
    language = settings.get('windows_menu') or 'en'
    job_id = step_jobs.launch(client_id(), steps, [(path, name)], language, label=label, on_done=deliver, on_fail=lambda: step_jobs.announce('failed', name))
    return api_response(data={'job_id': job_id})
