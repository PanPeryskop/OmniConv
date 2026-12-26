import contextlib
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

from ..utils.exceptions import ConversionError
from ..utils.processes import NO_WINDOW, start_child, stop_tree
from .memory_gate import SMALL_RAM, GateStopped, memory_gate

logger = logging.getLogger(__name__)

HELPER_RAM = SMALL_RAM


class WorkerStopped(Exception):
    pass


class WorkerFailed(ConversionError):
    code = 'err_sound_failed'


def read_lines(process, lines):
    for line in process.stdout:
        lines.put(line)
    lines.put(None)


def close_pipes(process):
    for pipe in (process.stdin, process.stdout):
        with contextlib.suppress(OSError):
            pipe.close()


def run_worker(script, task, stopped=lambda: False, on_event=lambda _event: None, ram=HELPER_RAM, limit=None):
    try:
        with memory_gate.room(ram, stopped=stopped):
            until = None if limit is None else time.monotonic() + limit
            return talk(script, task, lambda: stopped() or bool(until and time.monotonic() > until), on_event)
    except GateStopped as error:
        raise WorkerStopped() from error


def talk(script, task, stopped, on_event):
    found = {}
    with tempfile.TemporaryFile() as errors:
        process = start_child(
            [sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
            text=True, encoding='utf-8', creationflags=NO_WINDOW, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        lines = queue.Queue()
        reader = threading.Thread(target=read_lines, args=(process, lines), daemon=True)
        reader.start()
        try:
            process.stdin.write(json.dumps(task) + '\n')
            process.stdin.flush()
            while True:
                if stopped():
                    raise WorkerStopped()
                try:
                    line = lines.get(timeout=0.3)
                except queue.Empty:
                    continue
                if line is None:
                    raise WorkerFailed('The helper program stopped')
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'done':
                    return found
                if event.get('event') == 'error':
                    raise WorkerFailed(event['message'])
                on_event(event)
                found.update(event)
        except OSError as error:
            raise WorkerFailed('The helper program stopped') from error
        finally:
            stop_tree(process)
            reader.join(timeout=5)
            close_pipes(process)
            errors.seek(0)
            trouble = errors.read().decode('utf-8', 'replace').strip()
            if trouble and process.returncode and not stopped():
                logger.warning('Helper program %s: %s', os.path.basename(str(script)), trouble[-1500:])
