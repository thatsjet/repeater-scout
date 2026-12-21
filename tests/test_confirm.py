"""Tests for scout/confirm.py on synthetic IQ (needs numpy), and for the
supervisor surviving a radio driver that raises. Made-up listings only."""

from __future__ import annotations

import asyncio
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import numpy  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs numpy") from None

from scout import sdr  # noqa: E402
from scout.confirm import Clip, analyse  # noqa: E402
from scout.simulate import on_air, to_u8  # noqa: E402
from scout.state import Mode  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402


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


class ConfirmTest(unittest.TestCase):
    def clip(self, tone_hz, seconds=3.0):
        center, f = 146_840_000, 146_940_000
        raw = to_u8(on_air(center, [(f, tone_hz)], seconds, deviation_hz=500.0))
        return Clip(sdr.iq_from_u8(raw), sdr.SAMPLE_RATE, center, f)

    def test_a_ctcss_tone_confirms_the_listing_that_lists_it(self):
        listings = [L(1, 146_940_000, "100.0"), L(2, 146_940_000, "131.8", callsign="KX0BBB")]
        found = analyse(self.clip(100.0), listings, whisper=None)
        self.assertEqual([(c.listing_id, c.method, c.value, c.tone_ok) for c in found], [(1, "ctcss", "100.0", True)])

    def test_no_tone_confirms_nothing(self):  # a frequency match alone confirms nothing
        found = analyse(self.clip(None), [L(1, 146_940_000, "100.0")], whisper=None)
        self.assertEqual(found, [])


class ExplodingRadio:
    async def poll(self):
        raise OSError("the cable was pulled")

    async def close(self):
        raise OSError("still pulled")


class SupervisorSafetyTest(unittest.TestCase):  # review finding 8
    def test_a_driver_that_raises_is_a_lost_link_not_a_crash(self):
        async def go():
            sup = ModeSupervisor(ExplodingRadio())
            events = [await sup.tick(t) for t in range(15)]
            await sup.close()
            return events, sup
        events, sup = asyncio.run(go())
        self.assertEqual((sup.mode, events), (Mode.COLLECT, [[]] * 15))


if __name__ == "__main__":
    unittest.main()
