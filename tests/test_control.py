"""Tests for scout/subband.py, scout/supervisor.py and scout/driveend.py
(ISC-7 to ISC-9, ISC-29, ISC-30, ISC-31, ISC-41, ISC-42, ISC-51, ISC-52,
ISC-55, ISC-84, ISC-85)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.driveend import DriveEnd  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.radio.driver import Band, RadioState, TuneRequest  # noqa: E402
from scout.radio.sim import SimulatedRadio  # noqa: E402
from scout.state import Link, Mode  # noqa: E402
from scout.subband import Outcome, SubBandController  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402

REQ = TuneRequest(147_250_000, 147_850_000, "FM", ctcss_hz=136.5, label="147.250+ Testville")
QUIET = RadioState(True, 446_000_000, 146_520_000, squelch_open=False, transmitting=False)


def run(coro):
    return asyncio.run(coro)


class SubBandTest(unittest.TestCase):
    def setUp(self):
        self.radio = SimulatedRadio()
        self.sub = SubBandController(self.radio)

    def test_accept_tunes_at_once_when_quiet(self):
        self.sub.observe(QUIET, 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.TUNED)
        self.assertEqual(self.radio.tuned, REQ)

    def test_never_while_squelch_is_open(self):  # ISC-8
        self.sub.observe(RadioState(True, 1, 1, squelch_open=True, transmitting=False), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.sub.blocked(0), "band busy")
        for t in range(1, 30):
            self.assertIsNone(run(self.sub.tick(t)))
        self.assertEqual(self.radio.commands, [])
        self.sub.observe(QUIET, 30)
        self.assertEqual(run(self.sub.tick(30)), Outcome.TUNED)

    def test_never_within_10_s_after_transmitting(self):  # ISC-9
        self.sub.observe(RadioState(True, 1, 1, squelch_open=False, transmitting=True), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.sub.blocked(0), "transmitting")
        self.sub.observe(QUIET, 5)
        self.assertEqual(self.sub.blocked(14.9), "just transmitted")
        self.assertIsNone(run(self.sub.tick(14.9)))
        self.assertEqual(run(self.sub.tick(15.0)), Outcome.TUNED)

    def test_unknown_radio_state_never_tunes(self):
        self.sub.observe(RadioState(True, 1, 1, squelch_open=None, transmitting=False), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.assertEqual(self.radio.commands, [])

    def test_skip_cancels_a_waiting_retune(self):
        self.sub.observe(RadioState(True, 1, 1, squelch_open=True, transmitting=False), 0)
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

    def test_a_radio_that_cant_report_transmitting_still_tunes(self):
        self.radio.reports_tx = False
        self.sub.observe(RadioState(True, 1, 1, squelch_open=False, transmitting=None), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.TUNED)

    def test_the_band_is_named_as_the_radios_screen_does(self):  # ISC-84
        names = []
        for tunes in (Band.B, Band.A, None):
            self.radio.tunes = tunes
            names.append(self.sub.band)
        self.assertEqual(names, ["B", "A", "channel"])

    def test_the_guards_hold_for_the_a_band_too(self):  # ISC-84, ISC-8, ISC-9
        self.radio.tunes = Band.A
        self.sub.observe(RadioState(True, 1, 1, squelch_open=True, transmitting=False), 0)
        self.assertEqual(run(self.sub.accept(REQ, 0)), Outcome.NOT_YET)
        self.sub.observe(RadioState(True, 1, 1, squelch_open=False, transmitting=True), 1)
        self.sub.observe(QUIET, 2)
        self.assertIsNone(run(self.sub.tick(11.9)))
        self.assertEqual(self.radio.commands, [])
        self.assertEqual(run(self.sub.tick(12)), Outcome.TUNED)

    def test_only_tunes_ever_reach_the_radio(self):  # ISC-30, ISC-31
        self.sub.observe(QUIET, 0)
        run(self.sub.accept(REQ, 0))
        self.assertEqual({name for name, _ in self.radio.commands}, {"tune"})


class LinkReturnedTest(unittest.TestCase):
    """The last repeater is put back in full after a lost link (ISC-85)."""

    def setUp(self):
        self.radio = SimulatedRadio()
        self.sub = SubBandController(self.radio)
        self.sub.observe(QUIET, 0)
        run(self.sub.accept(REQ, 0))
        self.sub.observe(RadioState(link_up=False), 10)
        self.sub.link_returned()

    def tunes(self):
        return [request for _, request in self.radio.commands]

    def test_it_is_tuned_again_once(self):
        for t in (20, 21, 22):
            self.sub.observe(QUIET, t)
            self.assertIsNone(run(self.sub.tick(t)))      # no buzz: the operator did nothing
        self.assertEqual(self.tunes(), [REQ, REQ])

    def test_it_waits_for_the_same_guards(self):
        self.sub.observe(RadioState(True, 1, 1, squelch_open=True, transmitting=False), 20)
        run(self.sub.tick(20))
        self.sub.observe(RadioState(True, 1, 1, squelch_open=False, transmitting=True), 21)
        run(self.sub.tick(21))
        self.sub.observe(QUIET, 22)
        run(self.sub.tick(31.9))
        self.assertEqual(self.tunes(), [REQ])
        run(self.sub.tick(32))
        self.assertEqual(self.tunes(), [REQ, REQ])

    def test_a_repeater_accepted_meanwhile_wins(self):
        other = TuneRequest(146_940_000, 146_340_000, "FM")
        self.sub.observe(RadioState(True, 1, 1, squelch_open=True, transmitting=False), 20)
        run(self.sub.accept(other, 20))
        self.sub.observe(QUIET, 21)
        for t in (21, 22):
            run(self.sub.tick(t))
        self.assertEqual(self.tunes(), [REQ, other])

    def test_on_a_or_an_only_band_it_isnt_put_back_once_youve_moved_off_it(self):
        for tunes, moved, count in ((Band.A, True, 1), (None, True, 1), (Band.A, False, 2), (None, False, 2), (Band.B, True, 2)):
            self.setUp()
            self.radio.tunes = tunes
            if moved:
                self.radio.tuned_hz = 146_520_000
            for t in (20, 23, 26):
                self.sub.observe(QUIET, t)
                self.assertIsNone(run(self.sub.tick(t)))
            self.assertEqual(len(self.tunes()), count, (tunes, moved))

    def test_a_radio_that_keeps_refusing_is_given_up_on_and_said(self):
        self.radio.link_up = False
        outcomes = []
        for t in range(20, 40):
            self.sub.observe(QUIET, t)
            outcomes.append(run(self.sub.tick(t)))
        self.assertEqual(outcomes.count(Outcome.FAILED), 1)
        self.assertEqual(set(outcomes[:3]), {None})

    def test_nothing_tuned_yet_means_nothing_to_put_back(self):
        radio = SimulatedRadio()
        sub = SubBandController(radio)
        sub.link_returned()
        sub.observe(QUIET, 0)
        run(sub.tick(0))
        self.assertEqual(radio.commands, [])


class SupervisorTest(unittest.TestCase):
    def test_no_radio_is_collect_mode_announced_once(self):  # ISC-51
        async def go():
            sup = ModeSupervisor(None)
            events = [await sup.tick(t) for t in range(10)]
            return sup, events
        sup, events = run(go())
        self.assertEqual((sup.mode, sup.link), (Mode.COLLECT, Link.NONE))
        self.assertEqual(sum(e.count("no_radio") for e in events), 1)

    def test_radio_appearing_and_dropping_switches_modes_without_restart(self):  # ISC-52, ISC-7
        radio = SimulatedRadio(link_up=False)

        async def go():
            sup = ModeSupervisor(radio)
            log = []
            for t in range(60):
                if t in (5, 20, 45):
                    radio.link_up = not radio.link_up
                log.append((t, sup.mode, await sup.tick(t)))
            return log
        log = run(go())
        connected = next(t for t, _, ev in log if "radio_connected" in ev)
        lost = next(t for t, _, ev in log if "radio_lost" in ev)
        self.assertLessEqual(connected - 5, 10)      # full mode within 10 s of the radio answering
        self.assertLessEqual(lost - 20, 5)           # loss detected within 5 s
        self.assertEqual(sum("radio_lost" in ev for _, _, ev in log), 1)
        self.assertEqual(log[44][1], Mode.COLLECT)
        self.assertEqual(log[-1][1], Mode.FULL)
        self.assertEqual(radio.commands, [])         # the driver is never closed and opened again

    def test_a_radio_that_never_answers_is_announced_once_after_its_grace(self):  # ISC-51
        async def go():
            sup = ModeSupervisor(SimulatedRadio(link_up=False))
            return sup, [t for t in range(30) if "no_radio" in await sup.tick(t)]
        sup, announced = run(go())
        self.assertEqual((sup.mode, announced), (Mode.COLLECT, [10]))


def fix(speed_mph, north_m=0.0):
    return Fix(45.0 + north_m / 111_195, -122.0, "2026-12-13T20:00:00Z", 0.0, speed_mph * 0.44704, 0.0, 3)


def driving(d, seconds, speed_mph=30, start=0):
    """Feeds d one fix a second, moving north at that speed, through start + seconds."""
    for t in range(seconds + 1):
        d.update(start + t, fix(speed_mph, t * speed_mph * 0.44704))


def driven():
    """A DriveEnd that has seen the truck drive at 30 mph for the 2 minutes just past."""
    d = DriveEnd()
    driving(d, 119, start=-120)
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
        # and bursts over 5 mph, all night, aren't a drive.
        d = DriveEnd()
        noisy = lambda t: fix(8) if t == 60 or 4000 <= t < 4009 else fix(0)
        self.assertFalse([t for t in range(8 * 3600) if d.update(t, noisy(t))])

    def counts_down_once_parked(self, d, start):
        return "countdown" in [d.update(t, fix(0)) for t in range(start, start + 15 * 60 + 1)]

    def test_a_minute_over_5_mph_is_a_drive(self):
        for seconds, ends in ((59, False), (60, True)):
            d = DriveEnd()
            driving(d, seconds)
            self.assertEqual(self.counts_down_once_parked(d, seconds + 1), ends, seconds)

    def test_a_drive_also_goes_somewhere(self):
        # 60 s at 11 mph covers 295 m, and at 12 mph 322 m.
        for mph, ends in ((11, False), (12, True)):
            d = DriveEnd()
            driving(d, 60, speed_mph=mph)
            self.assertEqual(self.counts_down_once_parked(d, 61), ends, mph)
        d = DriveEnd()
        for t in range(600):                         # "moving" for 10 minutes without leaving the spot
            d.update(t, fix(8, 40 * (t % 2)))
        self.assertFalse(self.counts_down_once_parked(d, 600))

    def test_a_gps_jump_on_the_bench_is_not_a_drive(self):
        # 2026-12-20, 18:46 UTC: a GPS in a window jumped 73 m and was 51 m off 11 s later. Scout powered off at 19:02.
        d = DriveEnd()
        for t in range(40):
            d.update(t, fix(0) if t < 10 or t >= 30 else fix(15, 73 - abs(t - 14) * 3))
        self.assertFalse(self.counts_down_once_parked(d, 40))

    def test_a_weak_first_fix_settling_is_not_a_drive(self):
        d = DriveEnd()                               # the same morning's first fix was 435 m off
        for t in range(20):
            d.update(t, fix(40, 435 - t * 22))
        self.assertFalse(self.counts_down_once_parked(d, 20))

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
