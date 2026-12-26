import contextlib
import ctypes
import json
import logging
import os
import shutil
import sqlite3
import sys
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta

from ..utils.disk import DiskFullError, check_room_for_copies, check_room_for_work
from ..utils.exceptions import CodedError, error_code_of, public_message, shortage_code
from ..utils.file_handler import clean_filename, generate_file_id
from ..utils.slots import JobSlots, heavy_slots
from . import steps as engine
from .database import database
from .job_registry import registry
from .saved_files import keep_copy
from .settings import settings
from .steps.units import Units

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS night_jobs (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    label TEXT NOT NULL,
    steps TEXT NOT NULL,
    files TEXT NOT NULL,
    language TEXT NOT NULL,
    starts_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);
"""
KEPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS kept_jobs (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    label TEXT NOT NULL,
    steps TEXT NOT NULL,
    files TEXT NOT NULL,
    language TEXT NOT NULL,
    stopped INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    total INTEGER,
    size INTEGER NOT NULL DEFAULT 0
);
"""
KEPT_COLUMNS = 'id, owner, title, label, steps, files, language'
NIGHT_HOUR = 23
NIGHT_LENGTH = 7
CHECK_SECONDS = 20
MAX_ATTEMPTS = 2
STAY_AWAKE = 0x80000000 | 0x00000001
LET_SLEEP = 0x80000000


def night_start(now=None, hour=None):
    now = now or datetime.now()
    hour = settings.get('night_hour', NIGHT_HOUR) if hour is None else hour
    begin = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if begin > now:
        begin -= timedelta(days=1)
    return now.timestamp() if now < begin + timedelta(hours=NIGHT_LENGTH) else (begin + timedelta(days=1)).timestamp()


def keep_awake(wanted):
    if sys.platform == 'win32':
        ctypes.windll.kernel32.SetThreadExecutionState(STAY_AWAKE if wanted else LET_SLEEP)


def folder_size(folder):
    total = 0
    for place, _folders, names in os.walk(folder):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(place, name))
    return total


def converts(steps, label):
    return len(steps) == 1 and steps[0]['id'] == 'convert_fully' and steps[0]['options']['format'] == label


class StepJobs:
    def __init__(self):
        self.path = None
        self.folder = None
        self.outputs = None
        self.night_slots = JobSlots(1)
        self.generation = 0
        self.lock = threading.RLock()
        self.announce = lambda kind, name: None

    def init_app(self, app):
        data = str(app.config['DATA_FOLDER'])
        self.path = os.path.join(data, 'omniconv.db')
        self.folder = os.path.join(data, 'steps')
        self.outputs = str(app.config['OUTPUT_FOLDER'])
        os.makedirs(self.folder, exist_ok=True)
        self.query(SCHEMA)
        self.query(KEPT_SCHEMA)
        try:
            if 'attempts' not in {row['name'] for row in self.query('PRAGMA table_info(night_jobs)')}:
                self.query('ALTER TABLE night_jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0')
        except sqlite3.OperationalError:
            logger.exception('The list of night jobs could not be updated')
        self.generation += 1
        waiting = self.query('SELECT * FROM night_jobs')
        kept = self.query('SELECT id FROM kept_jobs')
        known = {row['id'] for row in [*waiting, *kept]}
        for name in os.listdir(self.folder):
            if name not in known and database.replaced:
                database.set_aside(os.path.join(self.folder, name))
            elif name not in known:
                shutil.rmtree(os.path.join(self.folder, name), ignore_errors=True)
        for row in kept:
            self.stop(row['id'], 'err_job_interrupted')
        for row in waiting:
            try:
                self.restore(row)
            except Exception:
                logger.exception('A job set for the night could not be read')
        threading.Thread(target=self.watch_night, args=(self.generation,), daemon=True, name='night-queue').start()

    def query(self, sql, *params):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, params).fetchall()]

    def launch(self, owner, steps, files, language='en', title=None, label='', tonight=False, on_done=None, on_fail=None):
        from ..routes.api_common import conversion_jobs
        job_id = generate_file_id()
        folder = os.path.join(self.folder, job_id, 'in')
        os.makedirs(folder)
        items = []
        try:
            check_room_for_copies(self.folder, [path for path, _name in files])
            for number, (path, name) in enumerate(files):
                name = clean_filename(name)
                target = os.path.join(folder, f'{number}_{name}')
                keep_copy(path, target)
                items.append({'path': target, 'name': name})
        except OSError as error:
            shutil.rmtree(os.path.dirname(folder), ignore_errors=True)
            if shortage_code(error) == 'err_disk_full':
                raise DiskFullError() from error
            raise
        title = title or (files[0][1] if len(files) == 1 else f'{files[0][1]} +{len(files) - 1}')
        job = self.new_job(job_id, owner, title, items)
        job.update(on_done=on_done, on_fail=on_fail)
        conversion_jobs[job_id] = job
        starts_at = night_start() if tonight else None
        self.announce_start(job, steps, label)
        if tonight:
            job.update(starts_at=starts_at, night='waiting')
            self.query('INSERT INTO night_jobs (id, owner, title, label, steps, files, language, starts_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       job_id, owner, title, label, json.dumps(steps), json.dumps(items), language, starts_at)
            job['durable'] = True
        elif not on_done and not on_fail:
            try:
                self.query(f'INSERT INTO kept_jobs ({KEPT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)',
                           job_id, owner, title, label, json.dumps(steps), json.dumps(items), language)
                job['durable'] = True
            except sqlite3.Error:
                logger.warning('This job could not be saved, so it will not come back after a restart', exc_info=True)
        self.start(job, steps, language)
        return job_id

    @staticmethod
    def announce_start(job, steps, label):
        kind = 'convert' if converts(steps, label) else 'steps'
        registry.start(job['job_id'], job['owner'], kind, job['original_filename'], src=job['items'][0]['name'].rsplit('.', 1)[-1].lower(), dst=label or steps[0]['id'])

    def move_owner(self, owner, target):
        from ..routes.api_common import conversion_jobs
        for table in ('night_jobs', 'kept_jobs'):
            self.query(f'UPDATE {table} SET owner = ? WHERE owner = ?', target, owner)
        for job in list(conversion_jobs.values()):
            if job.get('file_type') == 'steps' and job.get('owner') == owner:
                job['owner'] = target

    def other_owners(self, target):
        return {row['owner'] for table in ('night_jobs', 'kept_jobs') for row in self.query(f'SELECT DISTINCT owner FROM {table} WHERE owner != ?', target)}

    @staticmethod
    def new_job(job_id, owner, title, items):
        return {
            'status': 'processing', 'job_id': job_id, 'owner': owner, 'progress': 0, 'original_filename': title, 'file_type': 'steps',
            'items': items, 'input_path': items[0]['path'],
        }

    def restore(self, row):
        from ..routes.api_common import conversion_jobs
        items = json.loads(row['files'])
        if not all(os.path.isfile(item['path']) for item in items):
            self.forget(row['id'])
            return
        steps = json.loads(row['steps'])
        self.announce_start(self.new_job(row['id'], row['owner'], row['title'], items), steps, row['label'])
        if row['attempts'] >= MAX_ATTEMPTS:
            self.stop(row['id'], 'err_steps_crashed')
            return
        registry.interrupted.pop(row['id'], None)
        job = self.new_job(row['id'], row['owner'], row['title'], items)
        job.update(starts_at=row['starts_at'], night='waiting', durable=True)
        conversion_jobs[row['id']] = job
        self.start(job, steps, row['language'])

    def forget(self, job_id):
        for table in ('night_jobs', 'kept_jobs'):
            self.query(f'DELETE FROM {table} WHERE id = ?', job_id)
        shutil.rmtree(os.path.join(self.folder, job_id), ignore_errors=True)

    def units(self, job_id):
        return Units(os.path.join(self.folder, job_id))

    def stop(self, job_id, code=None):
        try:
            with self.lock:
                self.query(f'INSERT OR IGNORE INTO kept_jobs ({KEPT_COLUMNS}) SELECT {KEPT_COLUMNS} FROM night_jobs WHERE id = ?', job_id)
                self.query('DELETE FROM night_jobs WHERE id = ?', job_id)
                folder = os.path.join(self.folder, job_id)
                shutil.rmtree(os.path.join(folder, 'work'), ignore_errors=True)
                done, total = self.units(job_id).count()
                self.query('UPDATE kept_jobs SET stopped = 1, done = ?, total = ?, size = ? WHERE id = ?', done, total, folder_size(folder), job_id)
                registry.interrupt(job_id, code)
        except (OSError, sqlite3.Error):
            logger.exception('An interrupted job could not be put on the list')

    def stopped(self, owner):
        return {row['id']: row for row in self.query('SELECT * FROM kept_jobs WHERE owner = ? AND stopped = 1', owner)}

    def resume(self, job_id, owner):
        from ..routes.api_common import conversion_jobs
        with self.lock:
            row = self.stopped(owner).get(job_id)
            if not row:
                raise CodedError('err_job_gone', 'Job not found')
            steps, items = json.loads(row['steps']), json.loads(row['files'])
            if not all(os.path.isfile(item['path']) for item in items):
                raise CodedError('err_file_missing', 'File not found')
            self.query('UPDATE kept_jobs SET stopped = 0 WHERE id = ?', job_id)
            registry.resume(job_id)
            job = self.new_job(job_id, owner, row['title'], items)
            job.update(durable=True, resumed=True)
            conversion_jobs[job_id] = job
        self.start(job, steps, row['language'])

    def drop(self, job_id, owner):
        with self.lock:
            if job_id not in self.stopped(owner):
                return False
            self.forget(job_id)
            return True

    def drop_all(self, owner):
        return sum(self.drop(job_id, owner) for job_id in self.stopped(owner))

    def clean(self):
        with self.lock:
            listed = registry.known_ids()
            for row in self.query('SELECT id FROM kept_jobs WHERE stopped = 1'):
                if row['id'] not in listed:
                    self.forget(row['id'])

    def start(self, job, steps, language):
        threading.Thread(target=self.work, args=(job, steps, language), daemon=True, name='steps').start()

    @staticmethod
    def wait_for_night(job):
        while job.get('starts_at') and time.time() < job['starts_at']:
            if job.get('cancel_requested') or job.get('kept'):
                return False
            time.sleep(min(1, max(0.05, job['starts_at'] - time.time())))
        return not job.get('cancel_requested')

    def begin(self, job):
        with self.lock:
            if job.get('kept'):
                return False
            if job.get('night'):
                self.query('UPDATE night_jobs SET attempts = attempts + 1 WHERE id = ?', job['job_id'])
                job['night'] = 'started'
            return True

    def keep_unfinished(self):
        from ..routes.api_common import conversion_jobs
        with self.lock:
            for job in list(conversion_jobs.values()):
                if job.get('durable') and job.get('status') == 'processing':
                    job['kept'] = True
                    if job.get('night') == 'started':
                        with contextlib.suppress(sqlite3.Error):
                            self.query('UPDATE night_jobs SET attempts = MAX(0, attempts - 1) WHERE id = ?', job['job_id'])

    def work(self, job, steps, language):
        entered = []
        try:
            ready = self.wait_for_night(job)
            job.pop('starts_at', None)
            for slots in ((self.night_slots, heavy_slots) if job.get('night') else (heavy_slots,)):
                if not ready or not slots.enter(lambda: bool(job.get('cancel_requested') or job.get('kept')), lambda position: job.update(waiting=position)):
                    ready = False
                    break
                entered.append(slots)
            job.pop('waiting', None)
            if not ready or not self.begin(job):
                raise engine.StepsStopped()
            self.run(job, steps, language)
        except engine.StepsStopped:
            if not job.get('kept'):
                self.finish(job, 'cancelled', 'err_cancelled')
        except Exception as error:
            if job.get('kept'):
                return
            code = 'err_cancelled' if job.get('cancel_requested') else error_code_of(error, 'err_conversion_failed' if steps[0]['id'] == 'convert_fully' else 'err_steps_failed')
            if not getattr(error, 'code', None):
                logger.exception('Steps failed')
            self.finish(job, 'cancelled' if code == 'err_cancelled' else 'failed', code, public_message(error), getattr(error, 'details', {}))
        finally:
            for slots in reversed(entered):
                slots.leave()
            job.pop('_worker', None)
            if job.get('kept') and job['status'] != 'completed':
                job['status'] = 'cancelled'
                if job.get('night'):
                    registry.fail(job['job_id'], error_code='err_cancelled', cancelled=True)
                else:
                    self.stop(job['job_id'])
            elif job['status'] != 'failed' or not self.can_go_on(job):
                self.forget(job['job_id'])

    def can_go_on(self, job):
        return job.get('durable') and (job.get('resumed') or self.units(job['job_id']).any())

    def finish(self, job, status, code, message=None, details=None):
        from ..routes.websocket import emit_error
        registry.fail(job['job_id'], message, code, cancelled=status == 'cancelled')
        if status == 'failed' and self.can_go_on(job):
            self.stop(job['job_id'], code)
        job.update(status=status, error=message or ('Cancelled' if status == 'cancelled' else code), error_code=code, error_details=details or {})
        emit_error(job['job_id'], job['error'])
        if job.get('on_fail') and status == 'failed':
            job['on_fail']()

    def run(self, job, steps, language):
        from ..routes.api_common import output_name, register_result_file
        from ..routes.websocket import emit_complete, emit_progress

        def report(progress, phase=None):
            job['progress'] = min(99, progress)
            if phase:
                job['phase'] = phase
            registry.progress(job['job_id'], job['progress'])
            emit_progress(job['job_id'], job['progress'], status='processing')

        folder = os.path.join(self.folder, job['job_id'], 'work')
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
        context = engine.Context(folder, language, job['owner'], report, self.units(job['job_id']) if job.get('durable') else None)
        context.job_id = job['job_id']
        context.trial = steps[0].get('trial', 0)
        job['_worker'] = context
        if job.get('cancel_requested'):
            context.cancel()
        items = [engine.Item(item['path'], item['name']) for item in job['items']]
        if any(not os.path.getsize(item.path) for item in items):
            from ..utils.exceptions import ConversionError
            raise ConversionError('The file is empty', code='err_file_empty')
        for place in (self.outputs, self.folder):
            check_room_for_work(place, [item.path for item in items])
        made = engine.run_steps(steps, items, context)
        path = self.keep(made, items[0].stem) if made else None
        if job.get('on_done'):
            job['on_done']([(item.path, item.name) for item in made])
        job.update(
            output_path=path, result_names=[item.name for item in made], notes=[note for note in context.notes if note['count']],
            input_size=sum(os.path.getsize(item.path) for item in items), output_size=os.path.getsize(path) if path else None,
        )
        if context.info:
            job['ocr_info'] = context.info
        if (registry.get(job['job_id'], job['owner']) or {}).get('kind') == 'convert':
            job['output_format'] = steps[0]['options']['format']
            if path and path.lower().endswith('.pdf'):
                job['result_file_id'] = register_result_file(path, output_name(path, 'convert', items[0].name), owner=job['owner'])
        registry.complete(job['job_id'], path, job['input_size'], job['output_size'])
        job.update(progress=100, status='completed')
        emit_complete(job['job_id'], os.path.basename(path or ''))

    def keep(self, made, stem):
        from ..routes.api_common import unique_output_base
        if len(made) == 1:
            base, extension = os.path.splitext(clean_filename(made[0].name))
            target = unique_output_base(self.outputs, base, '', (extension,)) + extension
            shutil.move(made[0].path, target)
            made[0].path = target
            return target
        target = unique_output_base(self.outputs, clean_filename(stem), 'OmniConv', ('.zip',)) + '.zip'
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as archive:
            for item in made:
                archive.write(item.path, item.name)
        return target

    def watch_night(self, generation):
        from .shutdown import needs_computer
        awake = False
        while generation == self.generation:
            try:
                wanted = needs_computer() or bool(os.path.exists(self.path) and self.query('SELECT id FROM night_jobs LIMIT 1'))
            except (OSError, sqlite3.Error):
                logger.warning('It is not known if any work is running', exc_info=True)
                wanted = awake
            if wanted or awake:
                keep_awake(wanted)
            awake = wanted
            time.sleep(CHECK_SECONDS)


step_jobs = StepJobs()
