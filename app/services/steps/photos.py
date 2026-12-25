import os

from ...utils.exceptions import CodedError
from ..formats import INPUTS
from ..photo import work
from ..photo.background import verdict
from ..photo.pictures import read_gray
from ..sound_models import background_model
from ..worker import WorkerStopped
from .core import Step, StepsStopped, choice, register

IMAGES = tuple(INPUTS['image'])


def run(task, context):
    try:
        return work.run(task, context.stopped, context.report)
    except WorkerStopped as error:
        raise StepsStopped() from error


def remove_background(items, options, context):
    made, unsure = [], 0
    for number, item in enumerate(items):
        source, part = os.path.abspath(item.path), number / len(items)
        with context.part(part, 0.6 / len(items)):
            found = context.unit([number, 'find'], lambda path, source=source: run({'work': 'find', 'source': source, 'model': background_model.file('model.onnx'), 'found': path}, context), 2 * len(items), 'mask.png')
        about = verdict(read_gray(found) / 255)
        if about in ('nothing', 'whole'):
            context.note('note_photo_nothing', file=item.name)
            continue
        unsure += about == 'unsure'
        target = context.product(item, 'png', 'background')
        color = work.BACKDROPS[options['backdrop']]
        with context.part(part + 0.6 / len(items), 0.4 / len(items)):
            target.path = context.unit([number, 'write'], lambda path, source=source, found=found, color=color: run({'work': 'write', 'source': source, 'found': found, 'color': color, 'target': path}, context), 2 * len(items), target.name)
        made.append(target)
    if not made:
        raise CodedError('err_photo_nothing', 'Nothing stands out from the background')
    context.note('note_photo_unsure', unsure)
    return made


def write_photo(items, options, context):
    settings, photo = options['settings'], items[0]
    parts = {name: os.path.abspath(item.path) for name, item in zip(settings['parts'], items, strict=True)}
    kind = settings['kind']
    made = context.product(photo, settings['format'], kind)
    if kind == 'signature':
        found = run({'work': 'sign', 'source': parts['photo'], 'target': made.path}, context)
        context.note('note_photo_ink', int(found['verdict'] == 'unsure'))
        return [made]
    task = {'work': 'write', 'source': parts['photo'], 'target': made.path, 'patches': [{**place, 'path': parts[name]} for name, place in settings['patches'].items()]}
    if kind == 'background':
        task.update(found=parts['found'], marks=parts.get('marks'), color=settings['color'])
    run(task, context)
    return [made]


register(
    Step('background', 'picture', IMAGES, remove_background, 'Removes the background of photos: the main thing stays, the rest becomes transparent or gets one colour.', {'backdrop': choice(*work.BACKDROPS)}, together=True,
         needs=lambda _options: ('background',), gives=lambda _extension, _options: 'png'),
    Step('write_photo', 'picture', IMAGES, write_photo, '', {'settings': {'type': 'settings'}}, together=True, gives=lambda _extension, options: options['settings'].get('format'), hidden=True),
)
