import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.services import memory_gate as gates
from app.services.memory_gate import GateStopped, MemoryGate
from app.services.ocr.service import OCRService
from app.services.worker import WorkerStopped, run_worker
from app.utils.slots import JobSlots

SLOW = "import json, sys, time\nsys.stdin.readline()\ntime.sleep(0.8)\nprint(json.dumps({'event': 'done'}), flush=True)\n"


class GateTest(unittest.TestCase):
    def setUp(self):
        self.free = {'ram': 4000, 'card': 8000}
        self.gate = MemoryGate(lambda: (16000, self.free['ram']), lambda: [24000, self.free['card']])
        patch = mock.patch.object(gates, 'CHECK_SECONDS', 0.02)
        patch.start()
        self.addCleanup(patch.stop)
        self.order, self.threads = [], []

    def start(self, name, hold, **needs):
        ready = threading.Event()

        def work():
            try:
                with self.gate.room(**needs):
                    self.order.append(name)
                    ready.set()
                    hold.wait(5)
            except GateStopped:
                self.order.append(f'{name} stopped')
        thread = threading.Thread(target=work)
        thread.start()
        self.threads.append(thread)
        return ready

    def finish(self, *events):
        for event in events:
            event.set()
        for thread in self.threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertEqual((self.gate.claims, self.gate.waiting), ([], []))

    def test_the_first_task_always_starts(self):
        self.free['ram'] = 10
        hold = threading.Event()
        self.assertTrue(self.start('one', hold, ram=9000, card=90000).wait(2))
        self.finish(hold)

    def test_a_task_waits_until_there_is_room(self):
        hold, told = threading.Event(), []
        self.start('one', hold, ram=3000).wait(2)
        with mock.patch.object(gates, 'NOTICE_SECONDS', 0):
            second = self.start('two', hold, ram=2000, on_wait=told.append)
            small = self.start('small', hold, ram=300)
            self.assertTrue(small.wait(2))
            self.assertFalse(second.wait(0.3))
            self.free['ram'] = 9000
            self.assertTrue(second.wait(2))
        self.assertEqual((self.order, told), (['one', 'small', 'two'], [True, False]))
        self.finish(hold)

    def test_memory_that_is_not_taken_yet_is_counted(self):
        hold = threading.Event()
        self.start('one', hold, ram=2000).wait(2)
        second = self.start('two', hold, ram=2000)
        self.assertFalse(second.wait(0.2))
        with mock.patch.object(gates, 'SETTLE_SECONDS', 0.01):
            self.assertTrue(second.wait(2))
        self.finish(hold)

    def test_the_card_is_shared_only_when_both_fit(self):
        first, hold = threading.Event(), threading.Event()
        self.start('one', first, ram=100, card=4500).wait(2)
        self.assertTrue(self.gate.card_is_short(4000))
        self.assertTrue(self.start('no card', hold, ram=100).wait(2))
        second = self.start('two', hold, ram=100, card=4500)
        self.assertFalse(second.wait(0.2))
        first.set()
        self.assertTrue(second.wait(2))
        self.finish(hold)
        self.assertFalse(self.gate.card_is_short(4000))

    def test_waiting_can_be_stopped_and_live_sound_never_waits(self):
        hold, stop = threading.Event(), threading.Event()
        self.start('one', hold, ram=3500).wait(2)
        self.start('two', hold, ram=3500, stopped=stop.is_set)
        self.assertTrue(self.start('live', hold, ram=3500, patient=False).wait(2))
        stop.set()
        time.sleep(0.2)
        self.assertEqual(self.order, ['one', 'live', 'two stopped'])
        self.finish(hold)

    def test_a_task_inside_a_task_does_not_wait_for_itself(self):
        with self.gate.room(ram=3000), self.gate.room(ram=3000):
            self.assertEqual(len(self.gate.claims), 2)
        self.finish()

    def test_an_unknown_amount_of_memory_stops_nobody(self):
        self.gate.ram, self.gate.card = lambda: (0, 0), lambda: [0, 0]
        hold = threading.Event()
        self.start('one', hold, ram=3000, card=9000).wait(2)
        self.assertTrue(self.start('two', hold, ram=3000, card=9000).wait(2))
        self.finish(hold)


class UseTest(unittest.TestCase):
    def test_helper_programs_wait_and_the_time_limit_starts_later(self):
        gate = MemoryGate(lambda: (16000, 1000), lambda: [0, 0])
        with tempfile.TemporaryDirectory() as folder, mock.patch('app.services.worker.memory_gate', gate), mock.patch.object(gates, 'CHECK_SECONDS', 0.02):
            script = Path(folder, 'slow.py')
            script.write_text(SLOW, encoding='utf-8')
            release, done = threading.Event(), []

            def hold():
                with gate.room(ram=900):
                    release.wait(5)
            first = threading.Thread(target=hold)
            first.start()
            second = threading.Thread(target=lambda: done.append(run_worker(script, {}, ram=900, limit=6)))
            time.sleep(0.1)
            second.start()
            time.sleep(0.4)
            self.assertEqual(done, [])
            release.set()
            second.join(10)
            first.join(5)
            self.assertEqual(done, [{'event': 'done'}] if done and done[0] else [{}])
            with self.assertRaises(WorkerStopped):
                run_worker(script, {}, limit=0.3)

    def test_a_second_heavy_job_waits_when_memory_is_low(self):
        free, second = [False], []
        slots = JobSlots(2, lambda: free[0])
        self.assertTrue(slots.enter())
        thread = threading.Thread(target=lambda: second.append(slots.enter()))
        thread.start()
        thread.join(0.3)
        self.assertEqual(second, [])
        free[0] = True
        thread.join(3)
        self.assertEqual((second, slots.running), ([True], 2))

    def test_reading_goes_to_the_processor_while_the_card_is_full(self):
        made = []
        with mock.patch.object(OCRService, '_rapid_engines', type(OCRService._rapid_engines)()), mock.patch('app.services.ocr.service.rapid_device', return_value='gpu'), \
                mock.patch.object(OCRService, '_create_rapid', side_effect=lambda _quality, _script, device: made.append(device) or device), \
                mock.patch('app.services.ocr.service.memory_gate') as gate:
            gate.card_is_short.return_value = True
            self.assertEqual([OCRService._get_rapid(), OCRService._get_rapid()], ['cpu', 'cpu'])
            gate.card_is_short.return_value = False
            self.assertEqual([OCRService._get_rapid(), OCRService._get_rapid()], ['gpu', 'gpu'])
        self.assertEqual(made, ['cpu', 'gpu'])


if __name__ == '__main__':
    unittest.main()
