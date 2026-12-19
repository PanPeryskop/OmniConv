import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

MAX_CHARS = 60000
KEEP_MODEL_SECONDS = 2.0
SWITCH_AFTER_SECONDS = 30.0
NOTICE_SECONDS = 1.5
CHECK_SECONDS = 0.25
SHARING_SECONDS = 60.0


class TurnCancelled(Exception):
    pass


@dataclass(eq=False)
class Ticket:
    model: str
    group: object
    size: int
    slots: int
    since: float


class ModelQueue:
    def __init__(self):
        self.changed = threading.Condition()
        self.waiting = []
        self.running = []
        self.last_model = None
        self.idle_since = 0.0
        self.seen = {}

    def running_models(self):
        with self.changed:
            return {ticket.model for ticket in self.running}

    def current_model(self, now):
        if self.running:
            return self.running[0].model
        return self.last_model if now - self.idle_since < KEEP_MODEL_SECONDS else None

    def running_in(self, group):
        return sum(ticket.group == group for ticket in self.running)

    def note(self, group, now):
        self.seen = {key: at for key, at in self.seen.items() if now - at < SHARING_SECONDS}
        self.seen[group] = now

    def within_share(self, ticket, now):
        shared = any(group != ticket.group and now - at < SHARING_SECONDS for group, at in self.seen.items())
        return not shared or ticket.slots < 3 or self.running_in(ticket.group) < ticket.slots - 1

    def next_ticket(self, now):
        current = self.current_model(now)
        pool = self.waiting
        if current is not None:
            others = [ticket for ticket in self.waiting if ticket.model != current]
            late = [ticket for ticket in others if now - ticket.since >= SWITCH_AFTER_SECONDS]
            if late and self.running:
                return None
            pool = late or [ticket for ticket in self.waiting if ticket.model == current]
        pool = [ticket for ticket in pool if self.within_share(ticket, now)]
        first = min(pool, key=lambda ticket: (self.running_in(ticket.group), ticket.since), default=None)
        if first and self.running:
            used = sum(ticket.size for ticket in self.running)
            if len(self.running) >= first.slots or used + first.size > MAX_CHARS:
                return None
        return first

    def wait(self, ticket, stopped, on_wait):
        noticed = False
        while self.next_ticket(time.monotonic()) is not ticket:
            if stopped and stopped():
                raise TurnCancelled()
            if on_wait and not noticed and time.monotonic() - ticket.since >= NOTICE_SECONDS and not self.running_in(ticket.group):
                noticed = True
                on_wait(True)
            self.changed.wait(CHECK_SECONDS)
        if noticed:
            on_wait(False)

    @contextmanager
    def turn(self, model, group=None, size=0, slots=1, stopped=None, on_wait=None):
        ticket = Ticket(model, group if group is not None else threading.get_ident(), size, max(1, slots), time.monotonic())
        with self.changed:
            self.waiting.append(ticket)
            self.note(ticket.group, ticket.since)
            try:
                self.wait(ticket, stopped, on_wait)
                self.running.append(ticket)
            finally:
                self.waiting.remove(ticket)
                self.changed.notify_all()
        try:
            yield
        finally:
            with self.changed:
                self.running.remove(ticket)
                self.last_model, self.idle_since = model, time.monotonic()
                self.note(ticket.group, self.idle_since)
                self.changed.notify_all()


MODEL_QUEUE = ModelQueue()
