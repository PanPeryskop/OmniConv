import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from functools import partial

from ...utils.exceptions import CodedError, error_code_of
from ...utils.file_handler import clean_filename, get_file_extension
from ..worker import WorkerStopped, run_worker
from .units import flush

logger = logging.getLogger(__name__)

MAX_STEPS = 12
MAX_TEXT = 300
FATAL = ('err_cancelled', 'err_anki_llm_offline', 'err_disk_full', 'err_memory', 'err_graphics_memory', 'err_ffmpeg_missing', 'err_speech_model_missing')
SUFFIXES = {
    'silence': {'en': 'no_silence', 'pl': 'bez_ciszy', 'de': 'ohne_Pausen', 'es': 'sin_silencios'},
    'clean': {'en': 'clean_voice', 'pl': 'czysty_glos', 'de': 'klare_Stimme', 'es': 'voz_limpia'},
    'slides': {'en': 'slides', 'pl': 'slajdy', 'de': 'Folien', 'es': 'diapositivas'},
    'subtitles': {'en': 'subtitles', 'pl': 'napisy', 'de': 'Untertitel', 'es': 'subtitulos'},
    'transcript': {'en': 'text', 'pl': 'tekst', 'de': 'Text', 'es': 'texto'},
    'scan': {'en': 'scan', 'pl': 'skan', 'de': 'Scan', 'es': 'escaneo'},
    'handwriting': {'en': 'notes', 'pl': 'notatki', 'de': 'Notizen', 'es': 'apuntes'},
    'listen': {'en': 'audio', 'pl': 'audio', 'de': 'Audio', 'es': 'audio'},
    'note': {'en': 'note', 'pl': 'notatka', 'de': 'Notiz', 'es': 'nota'},
    'cards': {'en': 'cards', 'pl': 'fiszki', 'de': 'Karten', 'es': 'tarjetas'},
    'smaller': {'en': 'smaller', 'pl': 'mniejszy', 'de': 'kleiner', 'es': 'pequeno'},
    'translated': {'en': 'translated', 'pl': 'tlumaczenie', 'de': 'uebersetzt', 'es': 'traducido'},
    'repaired': {'en': 'repaired', 'pl': 'naprawiony', 'de': 'repariert', 'es': 'reparado'},
    'to_send': {'en': 'to_send', 'pl': 'do_wyslania', 'de': 'zum_Senden', 'es': 'para_enviar'},
    'background': {'en': 'no_background', 'pl': 'bez_tla', 'de': 'ohne_Hintergrund', 'es': 'sin_fondo'},
    'erase': {'en': 'edited', 'pl': 'poprawione', 'de': 'bearbeitet', 'es': 'editado'},
    'signature': {'en': 'signature', 'pl': 'podpis', 'de': 'Unterschrift', 'es': 'firma'},
    'merged': {'en': 'merged', 'pl': 'polaczone', 'de': 'zusammen', 'es': 'unido'},
}


class StepsStopped(Exception):
    pass


@dataclass
class Item:
    path: str
    name: str
    origin: str = ''

    @property
    def base(self):
        return self.origin or self.stem

    @property
    def extension(self):
        return get_file_extension(self.name)

    @property
    def stem(self):
        return os.path.splitext(self.name)[0]


@dataclass
class Step:
    id: str
    group: str
    accepts: tuple
    run: object
    about: str = ''
    options: dict = field(default_factory=dict)
    together: bool = False
    aside: bool = False
    needs: object = lambda options: ()
    gives: object = None
    hidden: bool = False

    def describe(self):
        return {'id': self.id, 'group': self.group, 'accepts': list(self.accepts), 'options': self.options, 'order': list(self.options), 'together': self.together, 'aside': self.aside}


def choice(*values, default=None, **extra):
    return {'type': 'choice', 'values': list(values), 'default': values[0] if default is None else default, **extra}


def switch(default=False, **extra):
    return {'type': 'switch', 'default': default, **extra}


def text(**extra):
    return {'type': 'text', 'default': '', **extra}


class Context:
    def __init__(self, folder, language='en', owner=None, on_progress=None, units=None):
        self.folder = folder
        self.language = language
        self.owner = owner
        self.on_progress = on_progress or (lambda _progress, _phase=None: None)
        self.cancelled = False
        self.workers = []
        self.notes = []
        self.lock = threading.Lock()
        self.begin, self.width = 0.0, 1.0
        self.units = units
        self.scope = 'all'
        self.job_id = None
        self.info = {}
        self.company = []
        self.trial = 0

    def cancel(self):
        self.cancelled = True
        for worker in list(self.workers):
            worker.cancel()

    def stopped(self):
        return self.cancelled

    def check(self):
        if self.cancelled:
            raise StepsStopped()

    def hold(self, worker):
        self.workers.append(worker)
        if self.cancelled:
            worker.cancel()
        return worker

    def report(self, share, phase=None):
        self.on_progress(round((self.begin + self.width * min(1.0, max(0.0, share))) * 100, 1), phase)

    def note(self, code, count=1, **details):
        self.notes.append({'code': code, 'count': count, **details})

    def unit(self, key, work, of=None, file=None):
        self.check()
        key = json.dumps(key)
        if self.units:
            self.units.enter(self.scope, of)
            known = self.units.find(self.scope, key)
            if known and (not file or os.path.isfile(known[0])):
                return known[0]
        if file:
            value = self.unit_file(key, work, file)
        else:
            value = json.loads(json.dumps(work()))
        if self.units:
            self.units.keep(self.scope, key, [value])
        return value

    def unit_file(self, key, work, name):
        if not self.units:
            path = self.target(name)
            work(path)
            return path
        path = self.units.file(hashlib.sha256(f'{self.scope} {key}'.encode()).hexdigest()[:20], clean_filename(name))
        base, extension = os.path.splitext(path)
        draft = f'{base}.part{extension}'
        work(draft)
        flush(draft)
        os.replace(draft, path)
        return path

    def whole_step(self, number, work):
        if not self.units:
            return work()
        known = self.units.find('steps', str(number))
        if known and all(os.path.isfile(item['path']) for item in known['made']):
            self.notes += known['notes']
            return [Item(**item) for item in known['made']]
        before = len(self.notes)
        made = work()
        paths = self.units.copies(f'step{number}', [item.path for item in made])
        self.units.keep('steps', str(number), {
            'made': [{'path': path, 'name': item.name, 'origin': item.origin} for path, item in zip(paths, made, strict=True)], 'notes': self.notes[before:],
        })
        return made

    def review(self, kind, title, items, files=None, data=None, notes=()):
        from ..reviews import reviews
        if not self.job_id:
            return None
        return reviews.create(self.owner, kind, title, items, files, data, notes, self.language, self.job_id, f'{self.scope}:{kind}')

    def part(self, begin, width):
        return Share(self, begin, width)

    def target(self, name):
        return os.path.join(tempfile.mkdtemp(dir=self.folder), clean_filename(name))

    def product(self, item, extension, suffix=''):
        ending = SUFFIXES[suffix].get(self.language, SUFFIXES[suffix]['en']) if suffix else ''
        name = f'{item.base}{"_" if ending else ""}{ending}.{extension}'
        return Item(self.target(name), name, item.base)

    def worker(self, script, task, on_share=None):
        def listen(event):
            if on_share and event.get('event') == 'progress':
                on_share(event['share'])
        try:
            return run_worker(script, task, self.stopped, listen)
        except WorkerStopped as error:
            raise StepsStopped() from error


class Share:
    def __init__(self, context, begin, width):
        self.context, self.place = context, (begin, width)

    def __enter__(self):
        self.before = self.context.begin, self.context.width
        start, whole = self.before
        begin, width = self.place
        self.context.begin, self.context.width = start + whole * begin, whole * width
        return self.context

    def __exit__(self, *_):
        self.context.begin, self.context.width = self.before


STEPS = {}


def register(*steps):
    for step in steps:
        if step.id in STEPS:
            raise ValueError(f'Two steps are called {step.id}')
        STEPS[step.id] = step


def checked_option(rule, value):
    if rule['type'] == 'switch':
        return value if isinstance(value, bool) else rule['default']
    if rule['type'] == 'settings':
        return value if isinstance(value, dict) else {}
    if rule['type'] == 'text':
        return ' '.join(value.split())[:MAX_TEXT] if isinstance(value, str) else ''
    return value if value in rule['values'] and isinstance(value, str) else rule['default']


def checked_steps(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:
        raise CodedError('err_steps_empty', 'Choose at least one step', max=MAX_STEPS)
    checked = []
    for item in raw:
        step = STEPS.get(item.get('id')) if isinstance(item, dict) and isinstance(item.get('id'), str) else None
        if not step:
            raise CodedError('err_steps_unknown', 'Unknown step')
        given = item.get('options') if isinstance(item.get('options'), dict) else {}
        checked.append({'id': step.id, 'options': {name: checked_option(rule, given.get(name)) for name, rule in step.options.items()}})
    return checked


def expected_types(steps, extensions):
    current, results = set(extensions), set()
    for number, chosen in enumerate(steps, 1):
        step = STEPS[chosen['id']]
        taken = {extension for extension in current if extension in step.accepts}
        made = {step.gives(extension, chosen['options']) for extension in taken} - {None}
        if not made:
            raise CodedError('err_steps_order', 'A step cannot use the files it gets', step=step.id, number=number, files=', '.join(sorted(current)).upper() or '-')
        if step.aside:
            results |= made
        else:
            current = (current - taken) | made
    return current, results


def missing_parts(steps):
    needed = []
    for chosen in steps:
        needed += [name for name in STEPS[chosen['id']].needs(chosen['options']) if name not in needed]
    return needed


def unique_names(items):
    seen, renamed = set(), []
    for item in items:
        name, number = item.name, 2
        while name.lower() in seen:
            name = f'{item.stem}_{number}.{item.extension}'
            number += 1
        seen.add(name.lower())
        renamed.append(Item(item.path, name, item.origin))
    return renamed


def run_steps(steps, items, context):
    current, results, changed, tried = list(items), [], False, None
    for number, chosen in enumerate(steps):
        step = STEPS[chosen['id']]
        with context.part(number / len(steps), 1 / len(steps)):
            context.report(0, f'step_{step.id}')
            if context.trial and step.id != 'choose' and tried is None:
                current = current[:context.trial]
                tried = len(current)
            taken = [item for item in current if item.extension in step.accepts]
            if not taken:
                raise CodedError('err_steps_order', 'A step cannot use the files it gets', step=step.id, number=number + 1, files=', '.join(sorted({item.extension for item in current})).upper() or '-')
            context.scope = str(number)
            work = partial(produce, step, taken, chosen['options'], context, number)
            made = context.whole_step(number, work) if number < len(steps) - 1 else work()
        if step.aside:
            results += made
        else:
            changed = True
            current = made if len(taken) == len(current) else [item for item in current if item not in taken] + made
    context.check()
    if context.trial:
        context.note('note_trial', min(context.trial, len(current)) if tried is None else tried, total=len(items))
    context.on_progress(100, None)
    return unique_names((current if changed else []) + results)


def produce(step, taken, options, context, number=0):
    if step.together:
        context.check()
        return step.run(taken, options, context)
    made, first, context.company = [], None, taken
    for index, item in enumerate(taken):
        context.check()
        context.scope = f'{number}/{index}'
        with context.part(index / len(taken), 1 / len(taken)):
            try:
                made += step.run(item, options, context)
            except StepsStopped:
                raise
            except Exception as error:
                code = error_code_of(error, 'err_steps_failed')
                if len(taken) == 1 or context.cancelled or code in FATAL:
                    raise
                if not getattr(error, 'code', None):
                    logger.exception('One of many files could not be made')
                first = first or error
                context.note('note_file_skipped', file=item.name, reason=code, details=getattr(error, 'details', {}))
    if first and not made:
        raise first
    return made


def make_folder():
    return tempfile.mkdtemp(prefix='omniconv_steps_')


def drop_folder(folder):
    shutil.rmtree(folder, ignore_errors=True)
