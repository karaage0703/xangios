"""Exercise both reusable controllers with unrelated one-instruction handlers."""

import unittest
from struct import pack

from tools.xang.peer import image
from tools.host.transfer import run

# Slot 1 closes, slot 2 keeps waiting. Neither depends on a message format.
SLOTS = [pack("<IHHH", 1, i, i, 1) for i in (2, 0)]
ZERO = [0] * 5
OFFER = [2, 7, 8, 0, 0]
FRAME = [3, 0, 99, 255, 0]
ROM = [0, -1, 1, 0, *ZERO, *OFFER, *([0] * 10)]


def event(rx, before, kind, elapsed=0, frame=ZERO, *, limit=65, slots=SLOTS):
    words = before.copy()
    words[24:30] = [kind, *frame]
    words[61] = elapsed
    return run(image(rx).read_bytes(), slots, words, limit)


def start(rx):
    return event(rx, [0] * 36 + ROM + [0] * 13, 0, slots=[])


class PeerXangTest(unittest.TestCase):
    def test_request_and_dispatch(self):
        for rx in (True, False):
            ram = start(rx)
            self.assertEqual(ram[:24], ROM)
            self.assertEqual(ram[30:36], [*(ZERO if rx else OFFER), 1])
            self.assertEqual(ram[60], 1000)
            ram[18:23] = OFFER
            after = event(rx, ram, 1, 999, FRAME)
            self.assertEqual(after[4:9], FRAME)
            self.assertEqual(after[30:35], OFFER if rx else ZERO)
            self.assertEqual(after[2], int(not rx))
            self.assertEqual(after[35], after[2])
            self.assertEqual(after[60], 1000 * after[2])
            self.assertEqual(after[36:60], ROM)

    def test_wait_without_handlers_and_expiration_priority(self):
        for rx in (True, False):
            ram = start(rx)
            waiting = event(rx, ram, 3, 998, slots=[])
            self.assertEqual(waiting[:24], ROM)
            self.assertEqual(waiting[30:36], [*ZERO, 1])
            self.assertEqual(waiting[60], 2)
            for kind, elapsed in ((1, 2), (2, 0), (3, 3)):
                after = event(rx, waiting, kind, elapsed, FRAME)
                self.assertEqual(after[4:9], ZERO)
                self.assertEqual(after[25:30], FRAME)
                self.assertEqual(after[60], 0 if rx else 1000)

    def test_invalid_events_and_incomplete_execution(self):
        for rx in (True, False):
            ram = start(rx)
            for kind, elapsed, left in (
                (-1, 0, 1),
                (4, 0, 1),
                (1, -1, 1),
                (3, 0, 0),
                (2, 1, 1001),
            ):
                words = ram.copy()
                words[60] = left
                with self.assertRaisesRegex(ValueError, "transfer refused"):
                    event(rx, words, kind, elapsed)
            for options in ({"limit": 11}, {"slots": []}):
                with self.assertRaisesRegex(ValueError, "transfer refused"):
                    event(rx, ram, 1, 0, FRAME, **options)
