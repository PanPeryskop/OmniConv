import threading

from .client import client_id

MAX_ID = 64


class RequestCancels:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = {}

    def start(self, request_id):
        event = threading.Event()
        if isinstance(request_id, str) and 0 < len(request_id) <= MAX_ID:
            with self.lock:
                self.running[(client_id(), request_id)] = event
        return event

    def finish(self, event):
        with self.lock:
            self.running = {key: value for key, value in self.running.items() if value is not event}

    def cancel(self, request_id):
        with self.lock:
            event = self.running.get((client_id(), request_id)) if isinstance(request_id, str) else None
        if event:
            event.set()
        return event is not None


link_downloads = RequestCancels()
