from pathlib import Path

from ...utils.exceptions import CodedError
from . import pictures
from .core import Found


def look_picture(path):
    found, data = Found(), Path(path).read_bytes()
    pictures.look(data, found, thumbs=True)
    return found, data


def clean_picture(path, target, chosen):
    before, data = look_picture(path)
    chosen = [kind for kind in chosen if kind in before.kinds]
    Path(target).write_bytes(pictures.strip(data, chosen))
    after, cleaned = look_picture(target)
    if not pictures.same_picture(data, cleaned):
        raise CodedError('err_check_picture', 'The picture could not be cleaned without a change')
    phrases = [phrase for kind in chosen for phrase in before.phrases.get(kind, ())]
    kept = {phrase for kind, known in after.phrases.items() if kind not in chosen for phrase in known}
    return {
        'removed': {kind: before.kinds[kind]['count'] - after.kinds.get(kind, {'count': 0})['count'] for kind in chosen},
        'left': {kind: after.kinds[kind]['count'] for kind in chosen if kind in after.kinds},
        'still': [phrase for phrase in phrases if phrase.encode() in cleaned and phrase not in kept],
        'visible': [], 'changed_pages': [], 'after': after,
    }
