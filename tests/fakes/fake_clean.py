import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))

import numpy

from app.workers import clean as worker

SIZE = 10493337


class FakeCleaner:
    def __init__(self, _model):
        self.share = 0.5

    def run(self, sound):
        return sound * self.share

    def flush(self):
        return numpy.zeros(0, numpy.float32)


def fetch(_part, on_bytes, stopped):
    for step in range(1, 5):
        if stopped():
            return False
        on_bytes(SIZE * step // 4)
        time.sleep(0.3)
    return True


def install():
    from app.services import clean_voice
    from app.services.sound_models import clean_model
    clean_model.fetch = fetch
    clean_voice.WORKER = Path(__file__)


if __name__ == '__main__':
    worker.Cleaner = FakeCleaner
    worker.speech_parts = lambda path: [(0.0, Path(path).stat().st_size / 2 / worker.VOICE_RATE)]
    worker.main()
