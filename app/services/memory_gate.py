import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from ..utils.graphics import graphics_memory
from . import machine

logger = logging.getLogger(__name__)

SPARE_RAM = 400
SMALL_RAM = 500
SPARE_CARD = 300
SETTLE_SECONDS = 25
CHECK_SECONDS = 1.0
NOTICE_SECONDS = 1.5


class GateStopped(Exception):
    pass


@dataclass(eq=False)
class Claim:
    ram: int
    card: int
    owner: int
    since: float = field(default_factory=time.monotonic)

    def unseen(self, now):
        return max(0.0, 1 - (now - self.since) / SETTLE_SECONDS)


class MemoryGate:
    def __init__(self, ram=machine.memory, card=graphics_memory):
        self.ram, self.card = ram, card
        self.changed = threading.Condition()
        self.claims, self.waiting = [], []

    def fits(self, claim):
        now, others = time.monotonic(), [other for other in self.claims if other.owner != claim.owner]
        if not others:
            return True
        total, free = self.ram()
        if total and free - sum(other.ram * other.unseen(now) for other in others) < claim.ram + SPARE_RAM:
            return False
        if not claim.card or not any(other.card for other in others):
            return True
        total, free = self.card()
        return not total or free - sum(other.card * other.unseen(now) for other in others) >= min(claim.card, total) + SPARE_CARD

    def wait(self, claim, stopped, on_wait):
        began, told = time.monotonic(), False
        self.waiting.append(claim)
        try:
            while not (self.waiting[0] is claim or claim.ram <= SMALL_RAM) or not self.fits(claim):
                if stopped():
                    raise GateStopped()
                if not told and time.monotonic() - began >= NOTICE_SECONDS:
                    told = True
                    logger.info('A task waits for free memory (%s MB, card %s MB)', claim.ram, claim.card)
                    on_wait(True)
                self.changed.wait(CHECK_SECONDS)
        finally:
            self.waiting.remove(claim)
            self.changed.notify_all()
            if told:
                on_wait(False)

    def card_is_short(self, needed):
        with self.changed:
            others = [claim for claim in self.claims if claim.card]
            if not others:
                return False
            now, (total, free) = time.monotonic(), self.card()
            return bool(total) and free - sum(claim.card * claim.unseen(now) for claim in others) < needed + SPARE_CARD

    @contextmanager
    def room(self, ram=0, card=0, stopped=lambda: False, on_wait=lambda _waits: None, patient=True):
        claim = Claim(ram, card, threading.get_ident())
        with self.changed:
            if patient and not any(other.owner == claim.owner for other in self.claims):
                self.wait(claim, stopped, on_wait)
            claim.since = time.monotonic()
            self.claims.append(claim)
        try:
            yield
        finally:
            with self.changed:
                self.claims.remove(claim)
                self.changed.notify_all()


memory_gate = MemoryGate()
