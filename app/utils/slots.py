import contextlib
import threading
from collections import deque

HEAVY_JOBS = 2
LIGHT_JOBS = 4
CANCEL_CHECK_SECONDS = 0.5


class JobSlots:
    def __init__(self, limit, has_room=lambda: True):
        self.limit, self.has_room = limit, has_room
        self.running = 0
        self.queue = deque()
        self.changed = threading.Condition()

    def enter(self, is_cancelled=lambda: False, on_position=lambda position: None):
        ticket, shown = object(), None
        with self.changed:
            self.queue.append(ticket)
            try:
                while not is_cancelled():
                    position = self.queue.index(ticket) + 1
                    if position == 1 and self.running < self.limit and (not self.running or self.has_room()):
                        self.running += 1
                        return True
                    if position != shown:
                        shown = position
                        on_position(position)
                    self.changed.wait(CANCEL_CHECK_SECONDS)
                return False
            finally:
                self.queue.remove(ticket)
                self.changed.notify_all()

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


def enough_memory():
    from ..services import machine
    total, free = machine.memory()
    return not total or free >= machine.LOW_MEMORY


heavy_slots = JobSlots(HEAVY_JOBS, enough_memory)
light_slots = JobSlots(LIGHT_JOBS)
