"""Tests for scout/headunit_link.py over a pseudo-terminal standing in for
the head unit's USB serial port."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tty
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import headunit as hu  # noqa: E402
from scout.core import Output  # noqa: E402
from scout.headunit_link import HeadUnitLink, find_device  # noqa: E402
from scout.state import Health, Link, Mode, Phase, ScoutState, Sdr, Target  # noqa: E402

TARGET = Target(1, 147_250_000, 147_850_000, "FM", "136.5", True, "Grants Pass", "KX0AAA", None, 42.4, -123.3,
                19_000.0, 2, 2, "2026-11-28")


def state(phase=Phase.PROPOSING, mode=Mode.FULL):
    return ScoutState(phase, mode, Health(2.0, Link.OK if mode is Mode.FULL else Link.NONE, Sdr.OK, "ID-5100A"),
                      proposal=TARGET, more_candidates=2)


class FakeScout:
    def __init__(self):
        self.actions = []

    def act(self, action):
        self.actions.append(action)


class LinkTest(unittest.TestCase):
    def run_link(self, script, drain=True):
        async def go():
            master, slave = os.openpty()
            tty.setraw(slave)
            os.set_blocking(master, False)
            scout, stop = FakeScout(), asyncio.Event()
            link = HeadUnitLink(scout, os.ttyname(slave), stop)
            task = asyncio.create_task(link.run())
            self.received = bytearray()
            loop = asyncio.get_running_loop()
            if drain:
                loop.add_reader(master, self._drain, master)  # read like the firmware does, all the time
            try:
                return await script(link, scout, master)
            finally:
                if drain:
                    loop.remove_reader(master)
                stop.set()
                await asyncio.wait_for(task, 5)
                os.close(master)
                os.close(slave)
        return asyncio.run(go())

    def _drain(self, master):
        try:
            self.received += os.read(master, 65536)
        except (BlockingIOError, OSError):
            pass

    async def lines(self, master, wait=0.3):
        """The messages the head unit received since the last call."""
        await asyncio.sleep(wait)
        data, self.received = bytes(self.received), bytearray()
        return [json.loads(x) for x in data.decode().splitlines() if x.strip()]

    def test_sends_state_once_and_buzzes(self):
        async def script(link, scout, master):
            await asyncio.sleep(0.2)
            out = Output(state(), (hu.Buzz.AHEAD,), False)
            await link.show(out)
            first = await self.lines(master)
            await link.show(Output(state(), (), False))
            again = await self.lines(master)
            return first, again
        first, again = self.run_link(script)
        self.assertEqual([m["type"] for m in first], ["screen", "lights", "brightness", "buzz"])
        self.assertEqual(again, [])   # nothing changed, nothing sent

    def test_a_press_becomes_the_action_the_screen_offered(self):
        async def script(link, scout, master):
            await asyncio.sleep(0.2)
            await link.show(Output(state(), (), False))
            await self.lines(master)
            os.write(master, hu.encode({"type": "press", "button": "accept", "ms": 150}))
            os.write(master, hu.encode({"type": "press", "button": "power", "ms": 900}))
            os.write(master, b"garbage line\n")
            await asyncio.sleep(0.3)
            return scout.actions
        self.assertEqual(self.run_link(script), [hu.Action.ACCEPT])

    def test_hello_resends_everything(self):
        async def script(link, scout, master):
            await asyncio.sleep(0.2)
            await link.show(Output(state(), (), False))
            await self.lines(master)
            os.write(master, hu.encode({"type": "hello", "firmware": "0.1"}))
            return await self.lines(master), link.firmware
        resent, firmware = self.run_link(script)
        self.assertEqual(([m["type"] for m in resent], firmware), (["screen", "lights", "brightness"], "0.1"))

    def test_a_head_unit_that_stops_reading_never_stalls_the_service(self):
        async def script(link, scout, master):
            await asyncio.sleep(0.2)
            start = asyncio.get_running_loop().time()
            for i in range(200):   # about 100 KB with nobody reading; a pty holds 1 KB on macOS, 20 KB on Linux
                await link.show(Output(state(phase=Phase.PROPOSING if i % 2 else Phase.WATCHING), (hu.Buzz.AHEAD,), False))
            return asyncio.get_running_loop().time() - start
        with self.assertLogs("scout.headunit_link", level="WARNING"):
            elapsed = self.run_link(script, drain=False)
        self.assertLess(elapsed, 10)

    def test_find_device(self):
        self.assertIsNone(find_device("/nonexistent/headunit"))
        self.assertEqual(find_device(__file__), __file__)


if __name__ == "__main__":
    unittest.main()
