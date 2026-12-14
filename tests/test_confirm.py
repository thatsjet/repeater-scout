"""Tests for scout/confirm.py on synthetic IQ (needs numpy), and for the
supervisor surviving a radio driver that raises. Made-up listings only."""

from __future__ import annotations

import asyncio
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import sdr  # noqa: E402
from scout.confirm import Clip, analyse  # noqa: E402
from scout.state import Link, Mode  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402

np = sdr.np


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int
    tone_up: str | None
    tone_down: str | None = None
    callsign: str | None = "KX0AAA"
    icom_mode: str = "FM"
    modes: str = "FM"
    dstar_repeater: str | None = None


@unittest.skipIf(np is None, "needs numpy")
class ConfirmTest(unittest.TestCase):
    def clip(self, tone_hz, seconds=3.0):
        from scout.simulate import u8_iq
        center, f = 146_840_000, 146_940_000
        raw = u8_iq(center, [(f, tone_hz)], seconds, deviation_hz=500.0)
        return Clip(sdr.iq_from_u8(raw), sdr.SAMPLE_RATE, center, f)

    def test_a_ctcss_tone_confirms_the_listing_that_lists_it(self):
        listings = [L(1, 146_940_000, "100.0"), L(2, 146_940_000, "131.8", callsign="KX0BBB")]
        found = analyse(self.clip(100.0), listings, whisper=None)
        self.assertEqual([(c.listing_id, c.method, c.value, c.tone_ok) for c in found], [(1, "ctcss", "100.0", True)])

    def test_no_tone_confirms_nothing(self):  # a frequency match alone confirms nothing (ISC-32)
        found = analyse(self.clip(None), [L(1, 146_940_000, "100.0")], whisper=None)
        self.assertEqual(found, [])


class ExplodingRadio:
    async def poll(self):
        raise OSError("the cable was pulled")

    async def close(self):
        raise OSError("still pulled")


class SupervisorSafetyTest(unittest.TestCase):  # review finding 8
    def test_a_driver_that_raises_is_a_lost_link_not_a_crash(self):
        async def opener():
            return ExplodingRadio()

        async def go():
            sup = ModeSupervisor(open_driver=opener)
            return [await sup.tick(t) for t in range(5)], sup
        events, sup = asyncio.run(go())
        self.assertEqual((sup.mode, sup.link), (Mode.COLLECT, Link.NONE))
        self.assertEqual(sum(e.count("no_radio") for e in events), 1)

    def test_an_opener_that_raises_is_no_radio(self):
        async def opener():
            raise RuntimeError("driver bug")

        async def go():
            sup = ModeSupervisor(open_driver=opener)
            await sup.tick(0)
            return sup
        with self.assertLogs("scout.supervisor", level="WARNING"):
            self.assertEqual(asyncio.run(go()).mode, Mode.COLLECT)


if __name__ == "__main__":
    unittest.main()
