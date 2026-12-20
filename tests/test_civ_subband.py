"""The Sub band controller driving the real ID-5100A driver against the CI-V
simulator: the controller's guards and the driver's own checks together
(ISC-8, ISC-9, ISC-31)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.radio.civ_sim import CivSimulator  # noqa: E402
from scout.radio.driver import TuneRequest  # noqa: E402
from scout.radio.id5100 import ID5100Driver  # noqa: E402
from scout.subband import Outcome, SubBandController  # noqa: E402

REQ = TuneRequest(147_250_000, 147_850_000, "FM", ctcss_hz=136.5, label="147.250+ Testville")


def run(scenario):
    async def go():
        async with CivSimulator() as sim:
            driver = ID5100Driver(sim.path, reply_timeout=0.3)
            try:
                return await scenario(sim, driver, SubBandController(driver))
            finally:
                await driver.close()
    return asyncio.run(go())


class CivSubBandTest(unittest.TestCase):
    def test_accept_tunes_sub_and_gives_your_band_back(self):
        async def scenario(sim, driver, sub):
            sub.observe(await driver.poll(), 0)
            outcome = await sub.accept(REQ, 0)
            return outcome, sim.main, sim.bands["B"].hz, sim.bands["A"].hz
        outcome, main, sub_hz, your_hz = run(scenario)
        self.assertEqual((outcome, main, sub_hz, your_hz), (Outcome.TUNED, "A", 147_250_000, 146_520_000))

    def test_an_open_sub_squelch_waits_then_tunes(self):  # ISC-8
        async def scenario(sim, driver, sub):
            sim.bands["B"].squelch_open = True
            sub.observe(await driver.poll(), 0)
            first = await sub.accept(REQ, 0)
            blocked = sub.blocked(1.0)
            still = await sub.tick(1.0)
            sim.bands["B"].squelch_open = False
            sub.observe(await driver.poll(), 2.5)
            later = await sub.tick(2.5)
            return first, blocked, still, later, sim.main, sim.bands["B"].hz
        first, blocked, still, later, main, hz = run(scenario)
        self.assertEqual((first, blocked, still), (Outcome.NOT_YET, "band busy", None))
        self.assertEqual((later, main, hz), (Outcome.TUNED, "A", 147_250_000))

    def test_transmitting_waits_10_s_after_it_ends(self):  # ISC-9
        async def scenario(sim, driver, sub):
            sim.transmitting = True
            sub.observe(await driver.poll(), 0)
            first = await sub.accept(REQ, 0)
            sim.transmitting = False
            sub.observe(await driver.poll(), 1)
            during = await sub.tick(10.9)
            after = await sub.tick(11.0)
            return first, during, after, sim.bands["B"].hz
        first, during, after, hz = run(scenario)
        self.assertEqual((first, during, after, hz), (Outcome.NOT_YET, None, Outcome.TUNED, 147_250_000))


if __name__ == "__main__":
    unittest.main()
