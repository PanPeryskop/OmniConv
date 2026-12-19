import threading
import time
import unittest
from unittest import mock

from app.services import llm_queue
from app.services.llm_queue import MAX_CHARS, ModelQueue, TurnCancelled


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.queue = ModelQueue()
        self.started = []
        self.threads = []

    def tearDown(self):
        for thread in self.threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def start(self, name, model='a', group=None, release=None, **options):
        def work():
            with self.queue.turn(model, group or name, **options):
                self.started.append(name)
                if release:
                    release.wait(5)

        thread = threading.Thread(target=work)
        self.threads.append(thread)
        thread.start()

    def until(self, condition):
        end = time.monotonic() + 4
        while not condition():
            self.assertLess(time.monotonic(), end, self.started)
            time.sleep(0.005)

    def waiting(self, count):
        self.until(lambda: len(self.queue.waiting) == count)

    def test_second_person_does_not_wait_for_the_whole_queue(self):
        first, rest = threading.Event(), threading.Event()
        self.start('deck-1', group='deck', release=first, slots=2)
        self.until(lambda: len(self.started) == 1)
        self.start('deck-2', group='deck', release=rest, slots=2)
        self.until(lambda: len(self.started) == 2)
        for number in (3, 4, 5):
            self.start(f'deck-{number}', group='deck', release=rest, slots=2)
            self.waiting(number - 2)
        self.start('question', release=rest, slots=2)
        self.waiting(4)
        first.set()
        self.until(lambda: len(self.started) == 3)
        self.assertEqual(self.started[2], 'question')
        rest.set()

    def test_one_place_stays_free_when_two_people_use_the_model(self):
        gate = threading.Event()
        for number in (1, 2, 3):
            self.start(f'alone-{number}', group='deck', release=gate, slots=3)
            self.until(lambda number=number: len(self.started) == number)
        gate.set()
        self.until(lambda: not self.queue.running)
        gate = threading.Event()
        self.start('question', slots=3)
        self.until(lambda: len(self.started) == 4)
        for number in (4, 5, 6):
            self.start(f'deck-{number}', group='deck', release=gate, slots=3)
        self.waiting(1)
        self.until(lambda: len(self.started) == 6)
        self.start('another question', slots=3)
        self.until(lambda: self.started[-1] == 'another question')
        self.assertEqual(len(self.queue.waiting), 1)
        gate.set()

    def test_large_requests_do_not_run_together(self):
        gate = threading.Event()
        self.start('large', release=gate, size=MAX_CHARS - 10, slots=4)
        self.until(lambda: self.started == ['large'])
        self.start('next', size=20, slots=4)
        self.waiting(1)
        self.assertEqual(self.started, ['large'])
        gate.set()
        self.until(lambda: len(self.started) == 2)
        self.start('huge', size=MAX_CHARS * 2, slots=4)
        self.until(lambda: len(self.started) == 3)

    def test_two_models_take_turns(self):
        gate = threading.Event()
        with mock.patch.object(llm_queue, 'KEEP_MODEL_SECONDS', 0.3):
            self.start('cards', release=gate, slots=4)
            self.until(lambda: self.started == ['cards'])
            self.start('scan', model='b', slots=4)
            self.waiting(1)
            self.start('more cards', slots=4)
            self.until(lambda: 'more cards' in self.started)
            self.assertEqual(self.queue.running_models(), {'a'})
            gate.set()
            self.until(lambda: 'scan' in self.started)

    def test_other_model_is_not_kept_waiting_forever(self):
        gate = threading.Event()
        self.start('cards', release=gate, slots=4)
        self.until(lambda: self.started == ['cards'])
        with mock.patch.object(llm_queue, 'SWITCH_AFTER_SECONDS', 0.05):
            self.start('scan', model='b', slots=4)
            self.waiting(1)
            time.sleep(0.1)
            self.start('more cards', slots=4)
            self.waiting(2)
            self.assertEqual(self.started, ['cards'])
            gate.set()
            self.until(lambda: len(self.started) == 3)
        self.assertEqual(self.started, ['cards', 'scan', 'more cards'])

    def test_waiting_can_be_stopped_and_is_reported(self):
        notices, stop = [], threading.Event()
        with mock.patch.object(llm_queue, 'NOTICE_SECONDS', 0), mock.patch.object(llm_queue, 'CHECK_SECONDS', 0.01), self.queue.turn('a', 'one'):
            threading.Timer(0.1, stop.set).start()
            with self.assertRaises(TurnCancelled), self.queue.turn('a', 'two', stopped=stop.is_set, on_wait=notices.append):
                self.fail('It had to wait')
        self.assertEqual((notices, self.queue.waiting, self.queue.running), ([True], [], []))

    def test_error_frees_the_place(self):
        with self.assertRaises(ValueError), self.queue.turn('a'):
            raise ValueError
        with self.queue.turn('a'):
            self.assertEqual(self.queue.running_models(), {'a'})


if __name__ == '__main__':
    unittest.main()
