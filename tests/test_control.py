"""Tests for scout/subband.py, scout/supervisor.py and scout/driveend.py
(ISC-7 to ISC-9, ISC-29, ISC-30, ISC-31, ISC-41, ISC-42, ISC-51, ISC-52,
ISC-55)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.driveend import DriveEnd  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.radio.driver import RadioState, TuneRequest  # noqa: E402
from scout.radio.sim import SimulatedRadio  # noqa: E402
from scout.state import Link, Mode  # noqa: E402
from scout.subband import Outcome, SubBandController  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402

REQ = TuneRequest(147_250_000, 147_850_000, "FM", ctcss_hz=136.5, label="147.250+ Testville")
QUIET = RadioState(True, 446_000_000, 146_520_000, sub_squelch_open=False, transmitting=False)


def run(coro):
    return asyncio.run(coro)


class SubBandTest(unittest.TestCase):
    def setUp(self):
        self.radio = SimulatedRadio()
        self.sub = SubBandController(self.radio)

    def test_accept_tunes_at_once_when_quiet(self):
        self.sub.observe(QUIET, 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.TUNED)
        self.assertEqual(self.radio.sub, REQ)

    def test_never_while_squelch_is_open(self):  # ISC-8
        self.sub.observe(RadioState(True, 1, 1, sub_squelch_open=True, transmitting=False), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.sub.blocked(0), "sub busy")
        for t in range(1, 30):
            self.assertIsNone(run(self.sub.tick(t)))
        self.assertEqual(self.radio.commands, [])
        self.sub.observe(QUIET, 30)
        self.assertEqual(run(self.sub.tick(30)), Outcome.TUNED)

    def test_never_within_10_s_after_transmitting(self):  # ISC-9
        self.sub.observe(RadioState(True, 1, 1, sub_squelch_open=False, transmitting=True), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.sub.blocked(0), "transmitting")
        self.sub.observe(QUIET, 5)
        self.assertEqual(self.sub.blocked(14.9), "just transmitted")
        self.assertIsNone(run(self.sub.tick(14.9)))
        self.assertEqual(run(self.sub.tick(15.0)), Outcome.TUNED)

    def test_unknown_radio_state_never_tunes(self):
        self.sub.observe(RadioState(True, 1, 1, sub_squelch_open=None, transmitting=False), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.radio.commands, [])

    def test_skip_cancels_a_waiting_retune(self):
        self.sub.observe(RadioState(True, 1, 1, sub_squelch_open=True, transmitting=False), 0)
        run(self.sub.accept(REQ, 0))
        self.sub.cancel()
        self.sub.observe(QUIET, 1)
        self.assertIsNone(run(self.sub.tick(1)))
        self.assertEqual(self.radio.commands, [])

    def test_collect_mode_sends_nothing(self):  # ISC-55
        self.assertEqual(run(SubBandController(None).accept(REQ, 0)), Outcome.NO_RADIO)
        sub = SubBandController(self.radio)
        sub.observe(RadioState(link_up=False), 0)
        self.assertEqual(run(sub.accept(REQ, 0)), Outcome.NO_RADIO)
        self.assertEqual(self.radio.commands, [])

    def test_a_dropped_link_fails_cleanly(self):
        self.sub.observe(QUIET, 0)
        self.radio.link_up = False
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.FAILED)

    def test_only_sub_band_tunes_ever_reach_the_radio(self):  # ISC-30, ISC-31
        self.sub.observe(QUIET, 0)
        run(self.sub.accept(REQ, 0))
        self.assertEqual({name for name, _ in self.radio.commands}, {"tune_sub"})


class SupervisorTest(unittest.TestCase):
    def test_no_radio_is_collect_mode_announced_once(self):  # ISC-51
        async def go():
            sup = ModeSupervisor(open_driver=lambda: _none())
            events = [await sup.tick(t) for t in range(10)]
            return sup, events
        sup, events = run(go())
        self.assertEqual((sup.mode, sup.link), (Mode.COLLECT, Link.NONE))
        self.assertEqual(sum(e.count("no_radio") for e in events), 1)

    def test_radio_appearing_and_dropping_switches_modes_without_restart(self):  # ISC-52, ISC-7
        radio = SimulatedRadio()
        plugged = {"in": False}

        async def opener():
            return radio if plugged["in"] else None

        async def go():
            sup = ModeSupervisor(open_driver=opener)
            log = []
            for t in range(40):
                if t == 5:
                    plugged["in"] = True
                if t == 20:
                    radio.link_up = False
                log.append((t, sup.mode, await sup.tick(t)))
            return log
        log = run(go())
        connected = next(t for t, _, ev in log if "radio_connected" in ev)
        lost = next(t for t, _, ev in log if "radio_lost" in ev)
        self.assertLessEqual(connected - 5, 10)      # full mode within 10 s of the radio answering
        self.assertLessEqual(lost - 20, 5)           # loss detected within 5 s
        self.assertEqual(sum("radio_lost" in ev for _, _, ev in log), 1)
        self.assertEqual(log[-1][1], Mode.COLLECT)

    def test_a_driver_that_opens_but_never_answers_stays_collect(self):
        radio = SimulatedRadio(link_up=False)

        async def go():
            sup = ModeSupervisor(open_driver=lambda: _value(radio))
            for t in range(10):
                await sup.tick(t)
            return sup
        self.assertEqual(run(go()).mode, Mode.COLLECT)


async def _none():
    return None


async def _value(v):
    return v


def fix(speed_mph):
    return Fix(45.0, -122.0, "2026-12-13T20:00:00Z", 0.0, speed_mph * 0.44704, 0.0, 3)


def driven():
    """A DriveEnd that has seen the truck drive at 30 mph for the 12 s just past."""
    d = DriveEnd()
    for t in range(-12, 0):
        d.update(t, fix(30))
    return d


class DriveEndTest(unittest.TestCase):
    def test_a_bench_session_that_never_moves_never_counts_down(self):
        d = DriveEnd()
        self.assertFalse([t for t in range(3 * 3600) if d.update(t, fix(0))])
        d.radio_dropped()
        self.assertIsNone(d.update(3 * 3600, fix(0)))

    def test_parked_15_min_counts_down_60_s_then_halts(self):  # ISC-29
        d = driven()
        events = {t: d.update(t, fix(0)) for t in range(0, 15 * 60 + 19)}
        self.assertEqual(events[15 * 60], "countdown")
        self.assertEqual(d.remaining(15 * 60 + 18), 42)
        events.update({t: d.update(t, fix(0)) for t in range(15 * 60 + 19, 15 * 60 + 61)})
        self.assertEqual(events[15 * 60 + 60], "halt")
        self.assertEqual([e for e in events.values() if e], ["countdown", "halt"])

    def test_any_button_cancels_and_parked_time_starts_over(self):  # ISC-41
        d = driven()
        for t in range(15 * 60 + 1):
            d.update(t, fix(0))
        d.cancel(15 * 60 + 10)
        self.assertFalse(d.counting)
        self.assertIsNone(d.update(15 * 60 + 70, fix(0)))
        self.assertEqual(d.update(30 * 60 + 10, fix(0)), "countdown")

    def test_a_parked_gps_jittering_past_5_mph_never_counts_down(self):
        # Parked in a window, the scout's GPS read up to 4.1 mph. Single readings
        # and bursts under 10 s over 5 mph, all night, aren't a drive.
        d = DriveEnd()
        noisy = lambda t: fix(8) if t == 60 or 4000 <= t < 4009 else fix(0)
        self.assertFalse([t for t in range(8 * 3600) if d.update(t, noisy(t))])

    def test_ten_seconds_over_5_mph_is_a_drive(self):
        for seconds, ends in ((9, False), (10, True)):
            d = DriveEnd()
            for t in range(seconds + 1):
                d.update(t, fix(30))
            parked = [d.update(t, fix(0)) for t in range(seconds + 1, seconds + 1 + 15 * 60 + 1)]
            self.assertEqual("countdown" in parked, ends, seconds)

    def test_a_spike_then_no_fix_is_not_a_drive(self):
        d = DriveEnd()
        d.update(0, fix(30))
        self.assertFalse([t for t in range(1, 3600) if d.update(t, None)])
        self.assertIsNone(d.update(3600, fix(0)))
        self.assertFalse([t for t in range(3601, 7200) if d.update(t, fix(0))])

    def test_never_starts_while_moving(self):  # ISC-42
        d = DriveEnd()
        self.assertFalse([t for t in range(3600) if d.update(t, fix(6))])
        d.radio_dropped()
        self.assertIsNone(d.update(3601, fix(30)))

    def test_moving_cancels_a_countdown(self):
        d = driven()
        for t in range(15 * 60 + 1):
            d.update(t, fix(0))
        self.assertEqual(d.update(15 * 60 + 5, fix(10)), "cancelled")

    def test_no_fix_after_a_stop_counts_as_parked(self):
        d = driven()
        d.update(0, fix(0))
        self.assertEqual(d.update(15 * 60, None), "countdown")

    def test_no_fix_after_moving_never_counts_down(self):
        d = DriveEnd()
        d.update(0, fix(40))
        self.assertFalse([t for t in range(1, 3600) if d.update(t, None)])

    def test_radio_dropping_while_parked_counts_down_at_once(self):  # ISC-29
        d = driven()
        d.update(0, fix(0))
        d.radio_dropped()
        self.assertEqual(d.update(1, fix(0)), "countdown")
        self.assertEqual(d.reason, "radio")


if __name__ == "__main__":
    unittest.main()
