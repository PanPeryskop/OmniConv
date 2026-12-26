from pathlib import Path

import numpy
from PIL import Image

from ...utils.exceptions import CodedError
from ...utils.file_handler import get_file_extension
from .. import machine
from ..memory_gate import GateStopped, memory_gate
from ..worker import WorkerStopped, run_worker
from . import background, erase, ink
from .pictures import Photo, read_gray, save, smaller, work_size

WORKER = Path(__file__).parents[2] / 'workers' / 'photo.py'
BACKDROPS = {'none': None, 'white': (255, 255, 255), 'gray': (236, 236, 236), 'black': (0, 0, 0)}
MEMORY_MB = {'find': 2600, 'erase': 1200}


def run(task, stopped=lambda: False, on_share=lambda _share: None):
    needed = MEMORY_MB.get(task['work'], 0)
    try:
        with memory_gate.room(needed, stopped=stopped):
            free = machine.memory()[1]
            if free and free < needed:
                raise CodedError('err_photo_memory', 'There is not enough free memory', needed=round(needed / 1024, 1), free=round(free / 1024, 1))
            found = run_worker(WORKER, task, stopped, lambda event: event.get('event') == 'progress' and on_share(event['share']), ram=0)
    except GateStopped as error:
        raise WorkerStopped() from error
    if 'code' in found:
        raise CodedError(found['code'], **found['details'])
    return found['result']


def opened(task):
    photo = Photo(task['source'])
    if task.get('patches'):
        photo.colors = photo.colors.copy()
        for patch in task['patches']:
            with Image.open(patch['path'], formats=('PNG',)) as image:
                erase.lay(photo.colors, numpy.asarray(image.convert('RGBA')), patch['left'], patch['top'])
    return photo


def look(task, _report):
    photo = opened(task)
    size = work_size(photo.size)
    pixels = smaller(photo.colors, size)
    if photo.alpha is not None:
        pixels = numpy.dstack([pixels, smaller(photo.alpha, size)])
    save(pixels, task['view'], {'icc_profile': photo.profile} if photo.profile else {})
    return {'width': photo.size[0], 'height': photo.size[1], 'work_width': size[0], 'work_height': size[1], 'jpg': get_file_extension(task['source']) in ('jpg', 'jpeg', 'heic', 'heif') and photo.alpha is None}


def find(task, report):
    photo = opened(task)
    colors, profile = smaller(photo.colors, work_size(photo.size)), photo.profile
    del photo
    mask = background.find(colors, task['model'])
    save(numpy.rint(mask * 255).astype(numpy.uint8), task['found'], {})
    report(0.9)
    if 'mask' in task:
        alpha, front = background.shown(colors, mask)
        save(alpha, task['mask'], {})
        save(front, task['front'], {'icc_profile': profile} if profile else {})
    return {'verdict': background.verdict(mask)}


def wipe(task, report):
    photo = opened(task)
    size = work_size(photo.size)
    colors = photo.colors.copy()
    patches, soft = erase.erase(colors, read_gray(task['marks'], size), task['model'], report)
    over = numpy.zeros((size[1], size[0], 4), numpy.uint8)
    changed = numpy.zeros(photo.size[::-1], numpy.uint8)
    made = []
    for number, (left, top, pixels) in enumerate(patches):
        path = f'{task["base"]}_{number}.png'
        save(pixels, path, {})
        made.append({'path': path, 'left': left, 'top': top})
        height, width = pixels.shape[:2]
        changed[top:top + height, left:left + width] |= pixels[:, :, 3]
    over[:, :, 3] = smaller(changed, size)
    over[:, :, :3] = smaller(colors, size)
    over[over[:, :, 3] == 0] = 0
    save(over, task['over'], {'icc_profile': photo.profile} if photo.profile else {})
    return {'patches': made, 'soft': soft}


def sign(task, _report):
    photo = opened(task)
    pixels, verdict = ink.lift(photo.colors)
    save(pixels, task['target'], {})
    return {'verdict': verdict, 'width': pixels.shape[1], 'height': pixels.shape[0]}


def write(task, report):
    photo = opened(task)
    if 'found' not in task:
        pixels = photo.colors if photo.alpha is None or task['target'].endswith('.jpg') else numpy.dstack([photo.colors, photo.alpha])
    else:
        marks = read_gray(task['marks'], work_size(photo.size)) if task.get('marks') else None
        color = tuple(task['color']) if task.get('color') else None
        pixels = background.cut_out(photo, read_gray(task['found']).astype(numpy.float32) / 255, color, marks, lambda share: report(share * 0.8))
    save(pixels, task['target'], photo.saving())
    return {'written': True}


WORKS = {'look': look, 'find': find, 'erase': wipe, 'sign': sign, 'write': write}
