import contextlib
import json
import logging
import os
import threading
import time

from ..utils.client import LOCAL_OWNER
from ..utils.exceptions import CodedError
from ..utils.file_handler import get_file_extension
from . import steps as engine
from .beside import put_beside
from .library import new_id
from .recipes import READY, recipes
from .settings import settings
from .step_jobs import step_jobs

logger = logging.getLogger(__name__)

CHECK_SECONDS = 4
SETTLE_SECONDS = 60
MAX_FOLDERS = 10
MAX_AT_ONCE = 3
STARTED = 'started'
SINGLE_STEPS = ('searchable', 'scan', 'compress', 'handwriting', 'transcript', 'subtitles', 'listen')


def steps_of(action):
    kind, _, name = action.partition(':')
    if kind == 'step' and name in SINGLE_STEPS:
        return engine.checked_steps([{'id': name, 'options': {}}])
    if kind == 'ready' and name in READY:
        return engine.checked_steps(READY[name])
    if kind == 'recipe':
        found = next((recipe for recipe in recipes.list(LOCAL_OWNER) if recipe['id'] == name), None)
        if found:
            return engine.checked_steps(found['steps'])
    raise CodedError('err_watched_action', 'Choose what to do with the files')


def label_of(action, steps):
    kind, _, name = action.partition(':')
    if kind == 'recipe':
        return next((f'recipe:{recipe["title"]}' for recipe in recipes.list(LOCAL_OWNER) if recipe['id'] == name), f'many:{len(steps)}')
    return name if kind == 'step' else f'many:{len(steps)}'


class WatchedFolders:
    def __init__(self):
        self.path = None
        self.own_folders = []
        self.known = {}
        self.seen = {}
        self.states = {}
        self.running = {}
        self.again = set()
        self.lost = set()
        self.started_over = set()
        self.lock = threading.RLock()
        self.generation = 0

    def init_app(self, app):
        self.path = os.path.join(str(app.config['DATA_FOLDER']), 'watched.json')
        self.own_folders = [os.path.normcase(os.path.realpath(str(app.config[name]))) for name in ('DATA_FOLDER', 'UPLOAD_FOLDER', 'OUTPUT_FOLDER')]
        self.again = set()
        self.known = self.load()
        self.lost = {folder['id'] for folder in self.folders()} - set(self.known)
        self.started_over = set()
        if self.lost:
            logger.warning('The list of known files is lost for %s watched folders, so files already there are left alone', len(self.lost))
        self.seen, self.states, self.running = {}, {}, {}
        self.generation += 1
        threading.Thread(target=self.watch, args=(app, self.generation), daemon=True, name='watched-folders').start()

    def load(self):
        try:
            with open(self.path, encoding='utf-8') as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            with contextlib.suppress(OSError):
                os.replace(self.path, f'{self.path}.broken')
            return {}
        data = {folder_id: files for folder_id, files in data.items() if self.readable(files)}
        for folder_id, files in data.items():
            for name in [name for name, stamp in files.items() if len(stamp) > 3]:
                self.again.add((folder_id, name))
                del files[name]
        return data

    @staticmethod
    def readable(files):
        return isinstance(files, dict) and all(isinstance(stamp, list) and len(stamp) > 2 for stamp in files.values())

    def save(self):
        draft = f'{self.path}.tmp'
        with open(draft, 'w', encoding='utf-8') as handle:
            json.dump(self.known, handle, ensure_ascii=False)
        os.replace(draft, self.path)

    @staticmethod
    def folders():
        return settings.get('watched') or []

    def describe(self):
        return [{**folder, 'state': self.states.get(folder['id'], 'ok')} for folder in self.folders()]

    @staticmethod
    def files_in(path):
        with os.scandir(path) as entries:
            found = {}
            for entry in entries:
                if entry.is_file() and not entry.name.startswith(('.', '~$')):
                    stat = entry.stat()
                    found[entry.name] = [stat.st_size, stat.st_mtime_ns]
            return found

    def add(self, path, action, language):
        path = os.path.normpath(os.path.expandvars(path.strip().strip('"')))
        if not os.path.isabs(path) or not os.path.isdir(path):
            raise CodedError('err_watched_missing', 'This folder does not exist')
        real = os.path.normcase(os.path.realpath(path))
        if any(real == own or real.startswith(own + os.sep) for own in self.own_folders):
            raise CodedError('err_watched_own', 'OmniConv keeps its own files there')
        if any(os.path.normcase(os.path.realpath(folder['path'])) == real for folder in self.folders()):
            raise CodedError('err_watched_twice', 'This folder is already on the list')
        if len(self.folders()) >= MAX_FOLDERS:
            raise CodedError('err_watched_many', 'Too many folders', max=MAX_FOLDERS)
        steps_of(action)
        folder = {'id': new_id(), 'path': path, 'action': action, 'language': language}
        self.accept_present(folder['id'], path)
        settings.update(watched=[*self.folders(), folder])

    def accept_present(self, folder_id, path):
        with self.lock:
            known = self.known.setdefault(folder_id, {})
            for name, stamp in self.files_in(path).items():
                known.setdefault(name, [*stamp, False])
            self.save()

    def change(self, folder_id, action):
        steps_of(action)
        folder = next((folder for folder in self.folders() if folder['id'] == folder_id), None)
        if folder and folder['action'] != action and os.path.isdir(folder['path']):
            self.accept_present(folder_id, folder['path'])
        settings.update(watched=[{**folder, 'action': action} if folder['id'] == folder_id else folder for folder in self.folders()])

    def remove(self, folder_id):
        settings.update(watched=[folder for folder in self.folders() if folder['id'] != folder_id])
        with self.lock:
            self.known.pop(folder_id, None)
            self.states.pop(folder_id, None)
            self.save()

    def watch(self, app, generation):
        while generation == self.generation:
            for folder in self.folders():
                try:
                    with app.app_context():
                        self.states[folder['id']] = self.check(folder)
                except Exception:
                    logger.exception('A watched folder could not be checked')
            time.sleep(CHECK_SECONDS)

    def check(self, folder):
        folder_id, path = folder['id'], folder['path']
        try:
            present = self.files_in(path)
        except OSError:
            return 'missing'
        try:
            steps = steps_of(folder['action'])
        except CodedError:
            return 'no_action'
        if folder_id in self.lost:
            self.accept_present(folder_id, path)
            self.lost.discard(folder_id)
            self.started_over.add(folder_id)
        self.busy(folder_id)
        accepted = engine.STEPS[steps[0]['id']].accepts
        with self.lock:
            known = self.known.setdefault(folder_id, {})
            gone = [name for name, stamp in known.items() if name not in present and not (stamp[2] and time.time() - stamp[0] < SETTLE_SECONDS)]
            for name in gone:
                del known[name]
            fresh = [name for name, stamp in present.items() if name not in known or (known[name][:2] != stamp and not known[name][2])]
            before, self.seen[folder_id] = self.seen.get(folder_id, {}), {name: present[name] for name in fresh}
            ready = [name for name in fresh if before.get(name) == present[name] and present[name][0] and get_file_extension(name).lower() in accepted]
            if gone:
                self.save()
        calm = 'started_over' if folder_id in self.started_over else 'ok'
        if not ready:
            return calm
        if not self.parts_ready(steps):
            return 'no_model'
        for name in sorted(ready):
            if len(self.busy(folder_id)) >= MAX_AT_ONCE:
                break
            self.start(folder, steps, name, present[name])
        return calm

    def busy(self, folder_id):
        from ..routes.api_common import conversion_jobs
        jobs = self.running.get(folder_id, {})
        waiting = {job_id: name for job_id, name in jobs.items() if (conversion_jobs.get(job_id) or {}).get('status') == 'processing'}
        self.settle(folder_id, set(jobs.values()) - set(waiting.values()))
        self.running[folder_id] = waiting
        return waiting

    def settle(self, folder_id, names):
        with self.lock:
            known = self.known.get(folder_id, {})
            started = [name for name in names if len(known.get(name, ())) > 3]
            for name in started:
                known[name] = known[name][:3]
            if started:
                self.save()

    @staticmethod
    def parts_ready(steps):
        from ..routes.api_steps import model_ready
        return all(model_ready(name) for name in engine.missing_parts(steps))

    def start(self, folder, steps, name, stamp):
        source = os.path.join(folder['path'], name)
        try:
            with open(source, 'rb') as handle:
                handle.read(1)
        except OSError:
            return
        with self.lock:
            tried = (folder['id'], name) in self.again
            self.again.discard((folder['id'], name))
            self.known.setdefault(folder['id'], {})[name] = [*stamp, False, *([] if tried else [STARTED])]
            self.save()
        try:
            job_id = step_jobs.launch(LOCAL_OWNER, steps, [(source, name)], folder['language'], label=label_of(folder['action'], steps), on_done=lambda made: self.deliver(folder, made, name), on_fail=lambda: step_jobs.announce('failed', name))
        except OSError:
            logger.exception('A file from a watched folder could not be copied')
            self.settle(folder['id'], [name])
            step_jobs.announce('failed', name)
            return
        self.running.setdefault(folder['id'], {})[job_id] = name

    def deliver(self, folder, made, source=None):
        def remember(name):
            with self.lock:
                self.known.setdefault(folder['id'], {})[name] = [time.time(), 0, True]
                self.save()
        put_beside(made, folder['path'], remember)
        self.settle(folder['id'], [source])


watched_folders = WatchedFolders()
