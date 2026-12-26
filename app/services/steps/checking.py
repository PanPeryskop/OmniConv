import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

from ...utils.exceptions import CodedError
from ..sending import CHECKED, checked_choices
from ..sending.core import MAX_SECONDS
from .core import Step, StepsStopped, register
from ..worker import WorkerFailed, WorkerStopped, run_worker

WORKER = Path(__file__).parents[2] / 'workers' / 'check.py'
MAX_PASSWORDS = 200


class Passwords:
    def __init__(self):
        self.known, self.lock = OrderedDict(), threading.Lock()

    def keep(self, file_id, password):
        with self.lock:
            self.known[file_id] = password
            self.known.move_to_end(file_id)
            while len(self.known) > MAX_PASSWORDS:
                self.known.popitem(last=False)

    def of(self, file_id):
        with self.lock:
            return self.known.get(file_id)


passwords = Passwords()


def work(context, task):
    until = time.monotonic() + 2 * MAX_SECONDS

    def listen(event):
        if event.get('event') == 'progress':
            context.report(event['share'])
    try:
        found = run_worker(WORKER, {**task, 'source': os.path.abspath(task['source'])}, lambda: context.stopped() or time.monotonic() > until, listen)
    except WorkerStopped as error:
        if context.stopped():
            raise StepsStopped() from error
        raise CodedError('err_check_slow', 'The check took too long') from error
    except WorkerFailed as error:
        raise CodedError('err_check_failed', 'The file could not be checked') from error
    if 'code' in found:
        raise CodedError(found['code'], **found['details'])
    return found['result']


def look(context, file, password=None):
    return work(context, {'work': 'look', 'source': file['path'], 'password': password})


def read_texts(context, file, password=None):
    target = os.path.abspath(context.target('texts.json'))
    work(context, {'work': 'texts', 'source': file['path'], 'password': password, 'target': target})
    return json.loads(Path(target).read_text(encoding='utf-8'))


def notes_of(result, chosen, signed):
    notes = []
    if result['still']:
        notes.append(('note_check_still', len(result['still']), {'text': result['still'][0]}))
    if result['left']:
        notes.append(('note_check_left', sum(result['left'].values()), {'text': result['example'] or '…'}))
    if result['visible']:
        notes.append(('note_check_visible', len(result['visible']), {'text': result['visible'][0]}))
    if result['changed_pages']:
        pages = result['changed_pages']
        notes.append(('note_check_look', len(pages), {'pages': ', '.join(map(str, pages[:10])) + (' …' if len(pages) > 10 else '')}))
    if signed:
        notes.append(('note_check_signed', 1, {}))
    if chosen and not result['still'] and not result['left']:
        notes.append(('note_check_proved', 1, {}))
    return notes


def clean(items, options, context):
    files, made = options['settings'].get('files'), []
    if not isinstance(files, list) or len(files) != len(items):
        raise CodedError('err_check_nothing', 'Choose what to remove')
    for number, (item, given) in enumerate(zip(items, files, strict=True)):
        context.check()
        chosen = checked_choices(given.get('chosen'))
        product = context.product(item, item.extension, 'to_send')
        task = {'work': 'clean', 'source': item.path, 'target': os.path.abspath(product.path), 'chosen': chosen, 'password': passwords.of(given.get('id'))}
        with context.part(number / len(items), 1 / len(items)):
            result = work(context, task)
        for code, count, details in notes_of(result, chosen, given.get('signed') is True):
            context.note(code, count, file=item.name, **details)
        made.append(product)
    return made


register(Step('safe_copy', 'file', CHECKED, clean, '', {'settings': {'type': 'settings'}}, together=True, hidden=True, gives=lambda extension, _options: extension))
