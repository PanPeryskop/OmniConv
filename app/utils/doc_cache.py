import os
import threading
from collections import OrderedDict


class DocumentCache:
    def __init__(self, limit=6):
        self.lock = threading.RLock()
        self.limit = limit
        self._items = OrderedDict()

    def get(self, path, opener):
        key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path))
        document = self._items.get(key)
        if document is not None:
            self._items.move_to_end(key)
            return document
        self.release(path)
        document = self._items[key] = opener(path)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)[1].close()
        return document

    def release(self, path=None):
        target = path and os.path.normcase(os.path.abspath(path))
        with self.lock:
            for key in [key for key in self._items if target is None or key[0] == target]:
                self._items.pop(key).close()


previews = DocumentCache()
