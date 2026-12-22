import os
import shutil
import threading

from ..utils.file_handler import generate_file_id

lock = threading.Lock()


def free_name(folder, name):
    stem, extension = os.path.splitext(name)
    chosen, number = name, 2
    while os.path.exists(os.path.join(folder, chosen)):
        chosen = f'{stem} ({number}){extension}'
        number += 1
    return chosen


def put_beside(made, folder, before=lambda _name: None):
    names = []
    for path, name in made:
        draft = os.path.join(folder, f'.omniconv-{generate_file_id()}.tmp')
        try:
            shutil.copyfile(path, draft)
            with lock:
                chosen = free_name(folder, os.path.basename(name))
                before(chosen)
                os.rename(draft, os.path.join(folder, chosen))
        finally:
            if os.path.exists(draft):
                os.remove(draft)
        names.append(chosen)
    return names
