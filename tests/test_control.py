"""Tests for scout/subband.py, scout/supervisor.py and scout/driveend.py."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.driveend import DriveEnd  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.listings import Ctcss  # noqa: E402
from scout.radio.driver import Band, RadioState, TuneRequest  # noqa: E402
from tests.sim import SimulatedRadio  # noqa: E402
from scout.state import Mode  # noqa: E402
from scout.subband import Outcome, SubBandController  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402

REQ = TuneRequest(147_250_000, 147_850_000, "FM", Ctcss(136.5), "147.250+ Testville")
QUIET = RadioState(True, transmitting=False)


def run(coro):
    return asyncio.run(coro)


def ask(sub, request=REQ, now=0):
    """The operator asks for request; what the next tick does with it."""
    sub.queue(request)
    return run(sub.tick(now))


class SubBandTest(unittest.TestCase):
    def setUp(self):
        self.radio = SimulatedRadio()
        self.sub = SubBandController(self.radio)

    def test_a_tune_goes_out_at_the_next_tick_when_quiet(self):
        self.sub.observe(QUIET, 0)
        self.assertEqual(ask(self.sub), Outcome.TUNED)
        self.assertEqual(self.radio.tuned, REQ)

    def test_only_the_last_of_two_asked_for_goes_out(self):
        self.sub.observe(QUIET, 0)
        self.sub.queue(TuneRequest(146_940_000, 146_340_000, "FM"))
        self.assertEqual(ask(self.sub), Outcome.TUNED)
        self.assertEqual(self.radio.commands, [("tune", REQ)])

    def test_never_while_squelch_is_open(self):
        self.radio.squelch_open = True
        self.sub.observe(QUIET, 0)
        self.assertIsNone(ask(self.sub))
        self.assertEqual(self.sub.blocked(0), "band busy")
        for t in range(1, 30):
            self.assertIsNone(run(self.sub.tick(t)))
        self.assertEqual(self.radio.commands, [])
        self.radio.squelch_open = False
        self.assertEqual(run(self.sub.tick(30)), Outcome.TUNED)

    def test_never_within_10_s_after_transmitting(self):
        self.sub.observe(RadioState(True, transmitting=True), 0)
        self.assertIsNone(ask(self.sub))
        self.assertEqual(self.sub.blocked(0), "transmitting")
        self.sub.observe(QUIET, 5)
        self.assertEqual(self.sub.blocked(14.9), "just transmitted")
        self.assertIsNone(run(self.sub.tick(14.9)))
        self.assertEqual(run(self.sub.tick(15.0)), Outcome.TUNED)

    def test_unknown_radio_state_never_tunes(self):
        self.sub.observe(RadioState(True, transmitting=None), 0)
        self.assertIsNone(ask(self.sub))
        self.assertEqual(self.radio.commands, [])

    def test_cancel_drops_a_waiting_retune(self):
        self.radio.squelch_open = True
        self.sub.observe(QUIET, 0)
        ask(self.sub)
        self.sub.cancel()
        self.radio.squelch_open = False
        self.assertIsNone(run(self.sub.tick(10)))
        self.assertEqual(self.radio.commands, [])

    def test_collect_mode_sends_nothing_and_keeps_nothing_waiting(self):
        self.assertIsNone(ask(SubBandController(None)))
        sub = SubBandController(self.radio)
        sub.observe(RadioState(link_up=False), 0)
        self.assertEqual((ask(sub), sub.pending), (None, None))
        self.assertEqual(self.radio.commands, [])

    def test_a_dropped_link_fails_cleanly(self):
        self.sub.observe(QUIET, 0)
        self.radio.link_up = False
        self.assertEqual(ask(self.sub), Outcome.FAILED)

    def test_a_radio_that_cant_report_transmitting_still_tunes(self):
        self.radio.reports_tx = False
        self.sub.observe(RadioState(True, transmitting=None), 0)
        self.assertEqual(ask(self.sub), Outcome.TUNED)

    def test_the_band_is_named_as_the_radios_screen_does(self):
        names = []
        for tunes in (Band.SUB, Band.MAIN, None):
            self.radio.tunes = tunes
            names.append(self.sub.band)
        self.assertEqual(names, ["Sub", "Main", "channel"])

    def test_the_guards_hold_for_main_too(self):
        self.radio.tunes, self.radio.squelch_open = Band.MAIN, True
        self.sub.observe(QUIET, 0)
        self.assertIsNone(ask(self.sub))
        self.radio.squelch_open = False
        self.sub.observe(RadioState(True, transmitting=True), 1)
        self.sub.observe(QUIET, 2)
        self.assertIsNone(run(self.sub.tick(11.9)))
        self.assertEqual(self.radio.commands, [])
        self.assertEqual(run(self.sub.tick(12)), Outcome.TUNED)

    def test_only_tunes_ever_reach_the_radio(self):
        self.sub.observe(QUIET, 0)
        ask(self.sub)
        self.assertEqual({name for name, _ in self.radio.commands}, {"tune"})


class LinkReturnedTest(unittest.TestCase):
    """The last repeater is put back in full after a lost link."""

    def setUp(self):
        self.radio = SimulatedRadio()
        self.sub = SubBandController(self.radio)
        self.sub.observe(QUIET, 0)
        ask(self.sub)
        self.sub.observe(RadioState(link_up=False), 10)
        self.sub.link_returned()

    def tunes(self):
        return [request for _, request in self.radio.commands]

    def test_it_is_tuned_again_once(self):
        for t in (20, 21, 22):
            self.sub.observe(QUIET, t)
            self.assertIsNone(run(self.sub.tick(t)))      # no outcome: the operator did nothing
        self.assertEqual(self.tunes(), [REQ, REQ])

    def test_it_waits_for_the_same_guards(self):
        self.radio.squelch_open = True
        self.sub.observe(QUIET, 20)
        run(self.sub.tick(20))
        self.radio.squelch_open = False
        self.sub.observe(RadioState(True, transmitting=True), 21)
        run(self.sub.tick(21))
        self.sub.observe(QUIET, 22)
        run(self.sub.tick(31.9))
        self.assertEqual(self.tunes(), [REQ])
        run(self.sub.tick(32))
        self.assertEqual(self.tunes(), [REQ, REQ])

    def test_a_repeater_asked_for_meanwhile_wins(self):
        other = TuneRequest(146_940_000, 146_340_000, "FM")
        self.radio.squelch_open = True
        self.sub.observe(QUIET, 20)
        ask(self.sub, other, 20)
        self.radio.squelch_open = False
        for t in (21, 22):
            run(self.sub.tick(t))
        self.assertEqual(self.tunes(), [REQ, other])

    def test_on_main_or_an_only_band_it_isnt_put_back_once_youve_moved_off_it(self):
        for tunes, moved, count in ((Band.MAIN, True, 1), (None, True, 1), (Band.MAIN, False, 2), (None, False, 2), (Band.SUB, True, 2)):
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


class ExplodingRadio:
    async def poll(self):
        raise OSError("the cable was pulled")

    async def close(self):
        raise OSError("still pulled")


class SupervisorTest(unittest.TestCase):
    def modes(self, driver, seconds, change=lambda t: None):
        """The supervisor's mode after each tick, one a second; change(t) runs before tick t."""
        async def go():
            sup, modes = ModeSupervisor(driver), []
            for t in range(seconds):
                change(t)
                await sup.tick(t)
                modes.append(sup.mode)
            await sup.close()
            return modes
        return run(go())

    def test_no_radio_is_collect_mode(self):
        self.assertEqual(self.modes(None, 10), [Mode.COLLECT] * 10)

    def test_radio_appearing_and_dropping_switches_modes_without_restart(self):
        radio = SimulatedRadio(link_up=False)

        def toggle(t):
            if t in (5, 20, 45):
                radio.link_up = not radio.link_up
        modes = self.modes(radio, 60, toggle)
        connected = modes.index(Mode.FULL)
        lost = modes.index(Mode.COLLECT, connected)
        self.assertLessEqual(connected - 5, 10)      # full mode within 10 s of the radio answering
        self.assertLessEqual(lost - 20, 5)           # loss detected within 5 s
        self.assertEqual(modes[44:], [Mode.COLLECT] + [Mode.FULL] * 15)
        self.assertEqual(radio.commands, [("close", None)])   # never closed and opened again before the end

    def test_a_driver_that_raises_is_a_lost_link_not_a_crash(self):
        self.assertEqual(self.modes(ExplodingRadio(), 15), [Mode.COLLECT] * 15)


def fix(speed_mph, north_m=0.0):
    return Fix(45.0 + north_m / 111_195, -122.0, "2026-12-13T20:00:00Z", 0.0, speed_mph * 0.44704, 0.0)


def drive_end():
    """A DriveEnd with the config's defaults: 15 minutes parked, then a 60 s countdown."""
    return DriveEnd(parked_s=15 * 60, countdown_s=60)


def driving(d, seconds, speed_mph=30, start=0):
    """Feeds d one fix a second, moving north at that speed, through start + seconds."""
    for t in range(seconds + 1):
        d.update(start + t, fix(speed_mph, t * speed_mph * 0.44704))


def driven():
    """A DriveEnd that has seen the truck drive at 30 mph for the 2 minutes just past."""
    d = drive_end()
    driving(d, 119, start=-120)
    return d


class DriveEndTest(unittest.TestCase):
    def test_a_bench_session_that_never_moves_never_halts(self):
        d = drive_end()
        self.assertFalse([t for t in range(3 * 3600) if d.update(t, fix(0))])
        d.radio_dropped(3 * 3600)
        self.assertFalse(d.update(3 * 3600, fix(0)))

    def test_parked_15_min_counts_down_60_s_then_halts(self):
        d = driven()
        self.assertEqual([t for t in range(15 * 60 + 61) if d.update(t, fix(0))], [15 * 60 + 60])

    def test_a_parked_gps_jittering_past_5_mph_never_halts(self):
        # A parked GPS can read up to 4 mph. Single readings and bursts over
        # 5 mph, all night, aren't a drive.
        d = drive_end()
        noisy = lambda t: fix(8) if t == 60 or 4000 <= t < 4009 else fix(0)
        self.assertFalse([t for t in range(8 * 3600) if d.update(t, noisy(t))])

    def halts_once_parked(self, d, start):
        return any(d.update(t, fix(0)) for t in range(start, start + 15 * 60 + 61))

    def test_a_minute_over_5_mph_is_a_drive(self):
        for seconds, ends in ((59, False), (60, True)):
            d = drive_end()
            driving(d, seconds)
            self.assertEqual(self.halts_once_parked(d, seconds + 1), ends, seconds)

    def test_a_drive_also_goes_somewhere(self):
        # 60 s at 11 mph covers 295 m, and at 12 mph 322 m.
        for mph, ends in ((11, False), (12, True)):
            d = drive_end()
            driving(d, 60, speed_mph=mph)
            self.assertEqual(self.halts_once_parked(d, 61), ends, mph)
        d = drive_end()
        for t in range(600):                         # "moving" for 10 minutes without leaving the spot
            d.update(t, fix(8, 40 * (t % 2)))
        self.assertFalse(self.halts_once_parked(d, 600))

    def test_a_gps_jump_on_the_bench_is_not_a_drive(self):
        d = drive_end()                              # a GPS in a window jumped 73 m, and was 51 m off 11 s later
        for t in range(40):
            d.update(t, fix(0) if t < 10 or t >= 30 else fix(15, 73 - abs(t - 14) * 3))
        self.assertFalse(self.halts_once_parked(d, 40))

    def test_a_weak_first_fix_settling_is_not_a_drive(self):
        d = drive_end()                              # a first fix 435 m off
        for t in range(20):
            d.update(t, fix(40, 435 - t * 22))
        self.assertFalse(self.halts_once_parked(d, 20))

    def test_a_spike_then_no_fix_is_not_a_drive(self):
        d = drive_end()
        d.update(0, fix(30))
        self.assertFalse([t for t in range(1, 3600) if d.update(t, None)])
        self.assertFalse(d.update(3600, fix(0)))
        self.assertFalse([t for t in range(3601, 7200) if d.update(t, fix(0))])

    def test_never_starts_while_moving(self):
        d = drive_end()
        self.assertFalse([t for t in range(3600) if d.update(t, fix(6))])
        d.radio_dropped(3601)
        self.assertFalse(d.update(3601, fix(30)))

    def test_moving_cancels_a_countdown(self):
        d = driven()
        for t in range(15 * 60 + 1):
            d.update(t, fix(0))
        d.update(15 * 60 + 5, fix(10))
        halts = [t for t in range(15 * 60 + 6, 32 * 60) if d.update(t, fix(0))]
        self.assertEqual(halts[0], 15 * 60 + 6 + 15 * 60 + 60)      # parked again from 15:06

    def test_no_fix_after_a_stop_counts_as_parked(self):
        d = driven()
        d.update(0, fix(0))
        self.assertEqual([t for t in range(1, 15 * 60 + 61) if d.update(t, None)], [15 * 60 + 60])

    def test_no_fix_after_moving_never_halts(self):
        d = drive_end()
        d.update(0, fix(40))
        self.assertFalse([t for t in range(1, 3600) if d.update(t, None)])

    def test_radio_dropping_while_parked_counts_down_at_once(self):
        d = driven()
        d.update(0, fix(0))
        d.radio_dropped(1)
        self.assertEqual([t for t in range(1, 62) if d.update(t, fix(0))], [61])


if __name__ == "__main__":
    unittest.main()
