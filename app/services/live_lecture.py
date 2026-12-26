import contextlib
import json
import logging
import os
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from ..utils.client import LOCAL_OWNER
from ..utils.exceptions import CodedError
from ..utils.graphics import graphics_memory
from ..utils.processes import NO_WINDOW, start_child, stop_tree
from . import ffmpeg
from .database import database
from .library import new_id
from .memory_gate import memory_gate
from .saved_files import SavedStore
from .speech import SAMPLE_RATE, SpeechCancelled, invented, memory_for, speech_models
from .worker import close_pipes, read_lines

logger = logging.getLogger(__name__)

RECORDING_SECONDS = 15
SCHEMA = """
CREATE TABLE IF NOT EXISTS live_lectures (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    language TEXT NOT NULL,
    marks TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""
WORKER = Path(__file__).parents[1] / 'workers' / 'live.py'
SECOND = SAMPLE_RATE * 2
FRESH_SECONDS = 4
WINDOW_SECONDS = 26
SETTLED_SECONDS = 1.2
QUIET_SECONDS = 8
IDLE_SECONDS = 300
MAX_FAILURES = 3
REMOVE_TRIES = 20
MAX_SECONDS = 6 * 3600
CONTEXT_CHARS = 200


def settled(segments, begin, end):
    if not segments:
        return [], '', end - 1 if end - begin > QUIET_SECONDS else begin
    crowded = end - begin >= WINDOW_SECONDS - 1
    ready = segments if crowded or segments[-1]['end'] < end - SETTLED_SECONDS else segments[:-1]
    rest = segments[len(ready):]
    return ready, ' '.join(segment['text'] for segment in rest), rest[0]['start'] if rest else max(segments[-1]['end'], begin)


class Listener:
    def __init__(self, path, language):
        self.path, self.language = path, language
        self.cues, self.draft, self.heard = [], '', 0.0
        self.state = 'loading'
        self.failures = 0
        self.touched = time.time()
        self.ended = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.work, daemon=True, name='live-lecture')
        self.thread.start()

    def stop(self):
        self.ended.set()
        self.thread.join(timeout=10)

    def seconds(self):
        return os.path.getsize(self.path) / SECOND

    def snapshot(self, since):
        with self.lock:
            return {'cues': self.cues[since:], 'draft': self.draft, 'state': self.state}

    def work(self):
        with tempfile.TemporaryFile() as errors:
            process = start_child(
                [sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, encoding='utf-8',
                creationflags=NO_WINDOW, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
            )
            lines = queue.Queue()
            threading.Thread(target=read_lines, args=(process, lines), daemon=True).start()
            try:
                name = speech_models.usable()
                with memory_gate.room(*memory_for(name), patient=False):
                    self.tell(process, {'model': str(speech_models.path(name)), 'device': os.environ.get('WHISPER_DEVICE', 'auto'), 'free_memory': graphics_memory()[1]})
                    if self.answer(lines, 'loaded') is None:
                        self.failures += not self.ended.is_set()
                    else:
                        self.state = 'listening'
                        self.listen(process, lines)
            except (OSError, ValueError) as error:
                self.failures += 1
                if not self.ended.is_set():
                    logger.warning('Live text stopped: %s', error)
            finally:
                self.state = 'off'
                stop_tree(process)
                close_pipes(process)

    @staticmethod
    def tell(process, task):
        process.stdin.write(json.dumps(task) + '\n')
        process.stdin.flush()

    def answer(self, lines, wanted):
        while not self.ended.is_set():
            try:
                line = lines.get(timeout=0.3)
            except queue.Empty:
                continue
            if line is None:
                return None
            event = json.loads(line)
            if event.get('event') == wanted:
                return event
            if event.get('event') == 'error':
                raise ValueError(event['message'])
        return None

    def listen(self, process, lines):
        last = 0.0
        while not self.ended.is_set() and time.time() - self.touched < IDLE_SECONDS:
            have = self.seconds()
            if have - max(self.heard, last) < FRESH_SECONDS and have - self.heard < WINDOW_SECONDS:
                self.ended.wait(0.4)
                continue
            last = min(have, self.heard + WINDOW_SECONDS)
            before = ' '.join(cue['text'] for cue in self.cues[-6:])[-CONTEXT_CHARS:]
            self.tell(process, {'audio': self.path, 'begin': self.heard, 'end': last, 'language': None if self.language == 'auto' else self.language, 'before': before})
            found = self.answer(lines, 'heard')
            if found is None:
                self.failures += not self.ended.is_set()
                return
            self.failures = 0
            segments = [segment for segment in found['segments'] if segment['text'] and not invented(segment)]
            ready, draft, heard = settled(segments, self.heard, last)
            with self.lock:
                self.cues += [{'start': segment['start'], 'end': segment['end'], 'text': segment['text']} for segment in ready]
                self.draft, self.heard = draft, heard
                if self.language == 'auto' and len(self.cues) >= 3:
                    self.language = found['language']


class LiveLectures(SavedStore):
    schema = SCHEMA
    folder_name = 'live'
    parent_table = 'live_lectures'

    def __init__(self):
        super().__init__()
        self.listeners = {}
        self.finishing = {}
        self.ending = threading.Lock()

    def sound(self, lecture_id):
        return os.path.join(self.folder, f'{lecture_id}.raw')

    def start(self, owner, language):
        lecture_id = new_id()
        open(self.sound(lecture_id), 'wb').close()
        self.write('INSERT INTO live_lectures (id, owner, language, marks, created_at) VALUES (?, ?, ?, ?, ?)', lecture_id, owner, language, '[]', time.time())
        return lecture_id

    def list(self, owner):
        found = self.read('SELECT id, created_at FROM live_lectures WHERE owner = ? ORDER BY created_at DESC', owner)
        return [{**row, 'seconds': round(self.seconds(row['id']))} for row in found if os.path.exists(self.sound(row['id']))]

    def seconds(self, lecture_id):
        return os.path.getsize(self.sound(lecture_id)) / SECOND

    def owned(self, lecture_id, owner):
        found = super().owned(lecture_id, owner)
        return found and os.path.exists(self.sound(lecture_id)) and {**found, 'marks': json.loads(found['marks'])}

    def listener(self, lecture):
        with self.lock:
            known = self.listeners.get(lecture['id'])
            if (not known or (known.state == 'off' and known.failures < MAX_FAILURES)) and speech_models.usable():
                fresh = Listener(self.sound(lecture['id']), known.language if known else lecture['language'])
                if known:
                    fresh.cues, fresh.heard, fresh.failures = known.cues, known.heard, known.failures
                else:
                    fresh.heard = max(0.0, self.seconds(lecture['id']))
                known = self.listeners[lecture['id']] = fresh
            return known

    def add_sound(self, lecture, at, data):
        with self.lock:
            size = os.path.getsize(self.sound(lecture['id']))
            fresh = data[size - at:] if at <= size else b''
            fresh = fresh[:len(fresh) - len(fresh) % 2]
            if fresh:
                if size + len(fresh) > MAX_SECONDS * SECOND:
                    raise CodedError('err_live_too_long', 'The recording is too long', hours=MAX_SECONDS // 3600)
                with open(self.sound(lecture['id']), 'ab') as handle:
                    handle.write(fresh)
        listener = self.listener(lecture)
        if listener:
            listener.touched = time.time()
        return size + len(fresh)

    def being_recorded(self):
        if not self.folder or not os.path.isdir(self.folder):
            return 0
        with os.scandir(self.folder) as entries:
            return sum(entry.name.endswith('.raw') and entry.stat().st_size > 0 and time.time() - os.path.getmtime(entry.path) < RECORDING_SECONDS for entry in entries)

    def stop_listening(self):
        with self.lock:
            listeners = list(self.listeners.values())
        for listener in listeners:
            listener.ended.set()

    def set_marks(self, lecture_id, marks):
        self.write('UPDATE live_lectures SET marks = ? WHERE id = ?', json.dumps(marks), lecture_id)

    def stop(self, lecture_id):
        with self.lock:
            listener = self.listeners.pop(lecture_id, None)
        if listener:
            listener.stop()
        return listener.cues if listener else []

    def drop(self, lecture_id):
        self.stop(lecture_id)
        self.write('DELETE FROM live_lectures WHERE id = ?', lecture_id)
        for _attempt in range(REMOVE_TRIES):
            try:
                os.remove(self.sound(lecture_id))
                return
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(0.25)
        logger.warning('A deleted recording is still in use and will be removed at the next start')

    def init_app(self, app):
        super().init_app(app)
        known = {f'{row["id"]}.raw' for row in self.read('SELECT id FROM live_lectures')}
        for name in os.listdir(self.folder):
            if name.endswith('.raw') and name not in known:
                path = os.path.join(self.folder, name)
                if database.replaced:
                    self.write('INSERT INTO live_lectures (id, owner, language, marks, created_at) VALUES (?, ?, ?, ?, ?)', name[:-4], LOCAL_OWNER, 'auto', '[]', os.path.getmtime(path))
                    continue
                with contextlib.suppress(OSError):
                    os.remove(path)

    def delete_all(self, owner):
        found = self.read('SELECT id FROM live_lectures WHERE owner = ?', owner)
        for row in found:
            self.drop(row['id'])
        return len(found)

    def save_sound(self, lecture_id, target, stopped):
        source = self.sound(lecture_id)
        if not ffmpeg.run(['-f', 's16le', '-ar', str(SAMPLE_RATE), '-ac', '1', '-i', source, '-c:a', 'aac', '-b:a', '64k', '-movflags', '+faststart', target], is_cancelled=stopped):
            raise SpeechCancelled()


def wav_head(size):
    return struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36 + size, b'WAVE', b'fmt ', 16, 1, 1, SAMPLE_RATE, SECOND, 2, 16, b'data', size)


live_lectures = LiveLectures()
