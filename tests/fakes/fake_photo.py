import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[2]))

import numpy

from app.workers import photo as worker

RED = numpy.float32([0.485, 0.456, 0.406]), numpy.float32([0.229, 0.224, 0.225])


class FakeFinder:
    def get_inputs(self):
        return [SimpleNamespace(name='input_image')]

    def run(self, _names, given):
        colors = given['input_image'][0].transpose(1, 2, 0) * RED[1] + RED[0]
        return [numpy.where(colors[:, :, 0] - colors[:, :, 1] > 0.25, 12, -12).astype(numpy.float32)[None, None]]


class FakeFiller:
    def run(self, _names, given):
        image, mask = given['image'][0], given['mask'][0, 0] > 0
        middle = numpy.median(image[:, ~mask], axis=1)
        return [numpy.where(mask, middle[:, None, None], image)[None] * 255]


def session(path):
    return FakeFiller() if 'erase' in Path(path).parent.name else FakeFinder()


def fetch(part, on_bytes, stopped):
    for step in range(1, 5):
        if stopped():
            return False
        on_bytes(part['size'] * step // 4)
        time.sleep(0.2)
    return True


def install(ready=False):
    from app.services.photo import work
    from app.services.sound_models import background_model, erase_model
    work.WORKER = Path(__file__)
    for pack in (background_model, erase_model):
        pack.fetch = fetch
        if ready:
            pack.folder.mkdir(parents=True, exist_ok=True)
            pack.finish()


if __name__ == '__main__':
    from app.services.photo import background, erase
    background.session = erase.session = session
    worker.main()
