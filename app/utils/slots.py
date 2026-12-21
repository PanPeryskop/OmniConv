import contextlib
import threading
from collections import deque

HEAVY_JOBS = 2
LIGHT_JOBS = 4
CANCEL_CHECK_SECONDS = 0.5


class JobSlots:
    def __init__(self, limit):
        self.limit = limit
        self.running = 0
        self.queue = deque()
        self.changed = threading.Condition()

    def enter(self, is_cancelled=lambda: False, on_position=lambda position: None):
        ticket, shown = object(), None
        with self.changed:
            self.queue.append(ticket)
            while not is_cancelled():
                position = self.queue.index(ticket) + 1
                if position == 1 and self.running < self.limit:
                    self.queue.popleft()
                    self.running += 1
                    self.changed.notify_all()
                    return True
                if position != shown:
                    shown = position
                    on_position(position)
                self.changed.wait(CANCEL_CHECK_SECONDS)
            self.queue.remove(ticket)
            self.changed.notify_all()
            return False

    def leave(self):
        with self.changed:
            self.running -= 1
            self.changed.notify_all()

    @contextlib.contextmanager
    def turn(self):
        self.enter()
        try:
            yield
        finally:
            self.leave()


heavy_slots = JobSlots(HEAVY_JOBS)
light_slots = JobSlots(LIGHT_JOBS)
