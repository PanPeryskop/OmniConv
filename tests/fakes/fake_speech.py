import subprocess
import time

import numpy as np

from app.services import live_lecture, speech

STEP = 2
SAMPLES = speech.SAMPLE_RATE * STEP


def said(sound, second):
    crossings = np.count_nonzero(np.diff(np.signbit(sound.astype(float))))
    return f'W sekundzie {second} słychać ton {round(crossings / 2 / (len(sound) / speech.SAMPLE_RATE), -1):.0f} Hz.'


def cues_of(sound):
    return [
        {'start': float(at / speech.SAMPLE_RATE), 'end': float((at + SAMPLES) / speech.SAMPLE_RATE), 'text': said(sound[at:at + SAMPLES], at // speech.SAMPLE_RATE)}
        for at in range(0, len(sound) - SAMPLES + 1, SAMPLES)
    ]


def transcribe(self, path, language='auto', hint=''):
    self.on_progress(phase='listening', progress=40)
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 's16le', '-ac', '1', '-ar', str(speech.SAMPLE_RATE), '-'], capture_output=True, check=True).stdout
    time.sleep(0.6)
    return {'language': 'pl', 'cues': cues_of(np.frombuffer(raw, np.int16))}


def work(self):
    self.state = 'listening'
    while not self.ended.wait(0.3):
        cues = cues_of(np.fromfile(self.path, np.int16))
        with self.lock:
            self.cues, self.draft = cues, 'i dalej'
    self.state = 'off'


def install():
    speech.speech_models.usable = lambda: 'large-v3-turbo'
    speech.SpeechService.transcribe = transcribe
    live_lecture.Listener.work = work
