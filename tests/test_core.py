"""Replay tests for scout/core.py (ISC-12, ISC-37, ISC-38, ISC-41, ISC-51,
ISC-53, ISC-55, ISC-70). A synthetic drive runs north past two repeaters;
every record here is made up."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import geo  # noqa: E402
from scout.config import Config, GpsConfig  # noqa: E402
from scout.core import Inputs, ScoutCore  # noqa: E402
from scout import headunit  # noqa: E402
from scout.headunit import Action, Buzz, TuneTo  # noqa: E402
from scout.observations import ObservationLog  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.radio.driver import RadioState, Tunes  # noqa: E402
from scout.radio.profile import ID_5100A  # noqa: E402
from scout.radio.sim import SimulatedRadio  # noqa: E402
from scout.state import Link, Mode, Phase  # noqa: E402
from scout.subband import SubBandController  # noqa: E402


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int
    input_hz: int
    latitude: float
    longitude: float
    tone_up: str | None = "100.0"
    location: str = "Testville"
    callsign: str | None = "KX0AAA"
    state: str = "Oregon"
    icom_mode: str = "FM"
    modes: str = "FM"
    position_exact: bool = True
    dstar_repeater: str | None = None
    dstar_gateway: str | None = None


A = L(1, 147_250_000, 147_850_000, 45.0, -122.05, location="Alpha Peak", callsign="KX0AAA")
B = L(2, 444_500_000, 449_500_000, 45.3, -121.95, tone_up="D023", location="Bravo Hill", callsign="KX0BBB")
QUIET_RADIO = RadioState(True, 446_000_000, 146_520_000, squelch_open=False, transmitting=False)
LISTENED = {A.output_hz: 1.0, B.output_hz: 1.0}     # the SDR covered both frequencies every second


def track(seconds=3000, start=44.6, speed=30.0):
    """One fix a second, north along -122.0 at speed m/s."""
    for t in range(seconds):
        lat, lon = geo.destination(start, -122.0, 0.0, speed * t)
        yield t, Fix(lat, lon, f"2026-12-13T20:{t // 60 % 60:02d}:{t % 60:02d}Z", float(t), speed, 0.0, 3)


def heard_at(fix):
    """What the SDR hears: each repeater within 25 km."""
    return {x.output_hz: 25.0 for x in (A, B)
            if geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= 25_000}


class Replay:
    def __init__(self, tmp: Path, full: bool):
        self.log = ObservationLog(tmp / f"obs-{'full' if full else 'collect'}.sqlite")
        self.log.start_session()
        self.radio = SimulatedRadio() if full else None
        self.full = full
        self.core = ScoutCore(Config(), [A, B], self.log, ID_5100A, SubBandController(self.radio), now=0.0)
        self.outputs = []

    async def run(self, seconds=3000, press_accept_once=True):
        accepted = False
        for t, fix in track(seconds):
            actions = []
            if press_accept_once and not accepted and self.outputs and self.outputs[-1].state.phase is Phase.PROPOSING:
                act = headunit.action_for(self.outputs[-1].state, headunit.Press(headunit.Button.ACCEPT, 120))
                actions, accepted = ([act] if act else []), True
            confirmations = [(1, "cw", "KX0AAA")] if t == 1100 else []
            out = await self.core.step(float(t), Inputs(
                fix=fix, fix_age_s=0.0, heard=heard_at(fix), listened=LISTENED, confirmations=confirmations, actions=actions,
                radio_events=(["radio_connected"] if self.full else ["no_radio"]) if t == 0 else [],
                radio_state=QUIET_RADIO if self.full else None,
                mode=Mode.FULL if self.full else Mode.COLLECT, link=Link.OK if self.full else Link.NONE))
            self.outputs.append(out)
        self.core.tracker.close_all("full" if self.full else "collect")
        self.log.end_session()
        self.log.close()

    def table(self, sql):
        con = sqlite3.connect(self.log.path)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.collect, cls.full = Replay(Path(cls.tmp.name), False), Replay(Path(cls.tmp.name), True)
        asyncio.run(cls.collect.run())
        asyncio.run(cls.full.run())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_collect_and_full_mode_log_the_same_data(self):  # ISC-53
        for sql in ("SELECT listing_id, receiver, result, dwell_s, heard_s, confirmed, lat, lon FROM passes ORDER BY id",
                    "SELECT receiver, output_hz, level_db, lat, lon FROM detections ORDER BY id",
                    "SELECT listing_id, method, value, receiver, lat, lon FROM confirmations ORDER BY id"):
            self.assertEqual(self.collect.table(sql), self.full.table(sql), sql)
        self.assertEqual(self.collect.table("SELECT DISTINCT mode FROM passes"), [("collect",)])
        self.assertEqual(self.full.table("SELECT DISTINCT mode FROM passes"), [("full",)])

    def test_a_collect_session_completes_with_a_full_log(self):  # ISC-51
        passes = self.collect.table("SELECT listing_id, result FROM passes ORDER BY listing_id")
        self.assertEqual(passes, [(1, "heard"), (2, "heard")])
        self.assertEqual(self.collect.table("SELECT count(*) FROM confirmations"), [(1,)])
        attention = sum(o.buzz.count(Buzz.LOOK) for o in self.collect.outputs)
        self.assertEqual(attention, 1)  # the missing radio, announced once

    def test_the_confirmed_repeater_is_proposed_in_both_modes(self):
        for replay in (self.collect, self.full):
            proposed = {o.state.proposal.listing_id for o in replay.outputs if o.state.phase is Phase.PROPOSING}
            self.assertEqual(proposed, {1})
            self.assertEqual(sum(o.buzz.count(Buzz.AHEAD) for o in replay.outputs), 1)

    def test_accept_tunes_sub_only_in_full_mode(self):  # ISC-55
        self.assertEqual([c for c, _ in self.full.radio.commands], ["tune"])
        request = self.full.radio.commands[0][1]
        self.assertEqual((request.output_hz, request.ctcss_hz), (147_250_000, 100.0))
        self.assertTrue(any(o.state.phase is Phase.TUNED for o in self.full.outputs))
        self.assertFalse(any(o.state.phase is Phase.TUNED for o in self.collect.outputs))


class StepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = ObservationLog(Path(tmp.name) / "obs.sqlite")
        self.addCleanup(self.log.close)
        self.log.start_session()
        self.core = ScoutCore(Config(), [A, B], self.log, ID_5100A, SubBandController(None), now=0.0)

    def step(self, t, fix=None, actions=()):
        return asyncio.run(self.core.step(float(t), Inputs(fix=fix, actions=list(actions))))

    def press(self, out, button, ms=120):
        """What the head unit would send for this press on the screen out shows."""
        act = headunit.action_for(out.state, headunit.Press(button, ms))
        return [act] if act else []

    def parked(self, t):
        return Fix(44.6, -122.0, "2026-12-13T20:00:00Z", float(t), 0.0, None, 3)

    def drive_first(self):
        """90 s at 30 mph up to t=0: a drive, so the drive-end shutdown applies."""
        for t in range(-90, 0):
            self.step(t, Fix(44.6 + t * 13.4 / 111_195, -122.0, "2026-12-13T20:00:00Z", float(t), 13.4, 0.0, 3))

    def test_starting_then_no_position(self):  # ISC-12
        self.assertIs(self.step(0).state.phase, Phase.STARTING)
        self.assertIs(self.step(61).state.phase, Phase.NO_POSITION)

    def test_losing_the_fix_is_announced_once(self):
        self.step(0, self.parked(0))
        self.assertEqual(self.step(1).buzz, (Buzz.LOOK,))
        self.assertEqual(self.step(2).buzz, ())

    def test_countdown_any_press_cancels(self):  # ISC-29, ISC-41
        self.drive_first()
        out = None
        for t in range(15 * 60 + 1):
            out = self.step(t, self.parked(t))
        self.assertIs(out.state.phase, Phase.COUNTDOWN)
        self.assertIn(Buzz.SHUTDOWN, out.buzz)
        out = self.step(15 * 60 + 2, self.parked(0), self.press(out, headunit.Button.SKIP))
        self.assertIsNot(out.state.phase, Phase.COUNTDOWN)

    def test_never_shuts_itself_down_with_a_bench_position_set(self):
        at_bench = Config(gps=GpsConfig(bench_position=(44.6, -122.0)))
        self.core = ScoutCore(at_bench, [A, B], self.log, ID_5100A, SubBandController(None), now=0.0)
        self.drive_first()
        outs = [self.step(t, self.parked(t)) for t in range(20 * 60)]
        self.assertFalse([o for o in outs if o.halt or o.state.phase is Phase.COUNTDOWN])
        shown = outs[-1]                             # holding Power still works
        self.assertTrue(self.step(20 * 60, self.parked(20 * 60), self.press(shown, headunit.Button.POWER, 3000)).halt)

    def test_power_needs_a_3_s_hold(self):  # ISC-37, ISC-38
        shown = self.step(0, self.parked(0))
        self.assertFalse(self.step(0.5, self.parked(0), self.press(shown, headunit.Button.POWER, 2900)).halt)
        out = self.step(1, self.parked(1), self.press(shown, headunit.Button.POWER, 3000))
        self.assertTrue(out.halt)
        self.assertIs(out.state.phase, Phase.SHUTTING_DOWN)
        self.assertFalse(self.step(2, self.parked(2)).halt)   # only once

    def test_every_listing_in_range_is_nearby_and_lit_once_heard_twice_a_minute_apart(self):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None, 3)
        quiet = asyncio.run(self.core.step(0.0, Inputs(fix=near_a, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.name, s.heard) for s in quiet.state.nearby], [(1, "Alpha Peak", False)])
        blip = asyncio.run(self.core.step(1.0, Inputs(fix=near_a, heard={A.output_hz: 26.0}, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.heard) for s in blip.state.nearby], [(1, False)])   # a lone blip
        again = asyncio.run(self.core.step(61.0, Inputs(fix=near_a, heard={A.output_hz: 20.0}, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.heard, s.heard_now) for s in again.state.nearby], [(1, True, True)])
        s = again.state.nearby[0]
        self.assertEqual(s.times_heard, 2)        # both signals, counted at the minute's refresh
        self.assertEqual((s.offset_sign, s.tone, s.mode, s.callsign, s.last_heard), ("+", "100.0", "FM", "KX0AAA", None))
        self.assertEqual(asyncio.run(self.core.step(62.0, Inputs(fix=None))).state.nearby, ())   # no position, no map

    def test_a_decoded_id_lights_a_nearby_listing_at_once(self):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None, 3)
        out = asyncio.run(self.core.step(0.0, Inputs(fix=near_a, listened=LISTENED,
                                                     confirmations=[(1, "cw", "KX0AAA")])))
        self.assertEqual([(s.listing_id, s.heard_now) for s in out.state.nearby], [(1, True)])

    def test_a_carrier_two_nearby_listings_share_lights_neither(self):
        twin = L(3, A.output_hz, A.input_hz, 45.02, -122.0, location="Alpha Twin", callsign="KX0CCC")
        core = ScoutCore(Config(), [A, B, twin], self.log, ID_5100A, SubBandController(None), now=0.0)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None, 3)
        out = asyncio.run(core.step(0.0, Inputs(fix=near_a, heard={A.output_hz: 20.0}, listened=LISTENED)))
        self.assertEqual(sorted((s.listing_id, s.heard) for s in out.state.nearby), [(1, False), (3, False)])

    def test_a_bench_position_is_recorded_as_one(self):
        bench = Fix(44.95, -122.05, "bench", 0.0, 0.0, None, 0, bench=True)
        out = self.step(0, bench)
        asyncio.run(self.core.step(1.0, Inputs(fix=bench, heard={A.output_hz: 30.0}, listened=LISTENED)))
        con = sqlite3.connect(self.log.path)
        try:
            rows = con.execute("SELECT output_hz, fix_time FROM detections").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [(A.output_hz, "bench")])
        self.assertTrue(out.state.health.gps_bench)

    def test_transmitting_blinds_the_sdr_in_full_mode(self):  # ISC-56
        core = ScoutCore(Config(), [A, B], self.log, ID_5100A, SubBandController(SimulatedRadio()), now=0.0)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None, 3)
        tx = RadioState(True, 1, 1, squelch_open=False, transmitting=True)

        async def go():
            for t in range(5):
                await core.step(float(t), Inputs(fix=near_a, heard={A.output_hz: 30.0}, listened=LISTENED,
                                                 radio_state=tx, mode=Mode.FULL, link=Link.OK))
            await core.step(5.0, Inputs(fix=near_a, radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK))
        asyncio.run(go())
        con = sqlite3.connect(self.log.path)
        try:
            detections = con.execute("SELECT count(*) FROM detections").fetchone()[0]
            blinded = con.execute("SELECT reason FROM blinded").fetchall()
        finally:
            con.close()
        self.assertEqual((detections, blinded), (0, [("transmitting",)]))
        core.tracker.close_all("full")
        con = sqlite3.connect(self.log.path)
        try:
            self.assertEqual(con.execute("SELECT count(*) FROM passes WHERE result = 'heard'").fetchone()[0], 0)
        finally:
            con.close()

    def full_core(self):
        radio = SimulatedRadio()
        return ScoutCore(Config(), [A, B], self.log, ID_5100A, SubBandController(radio), now=0.0), radio

    def test_accept_is_judged_on_this_seconds_poll(self):  # review finding 1, ISC-8
        core, radio = self.full_core()
        south_of_a = Fix(44.8, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 0.0, 3)
        busy = RadioState(True, 1, 1, squelch_open=True, transmitting=False)

        async def go():
            first = await core.step(0.0, Inputs(fix=south_of_a, confirmations=[(1, "cw", "KX0AAA")],
                                                radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK))
            act = headunit.action_for(first.state, headunit.Press(headunit.Button.ACCEPT, 120))
            return first, await core.step(1.0, Inputs(fix=south_of_a, actions=[act], radio_state=busy,
                                                      mode=Mode.FULL, link=Link.OK))
        first, second = asyncio.run(go())
        self.assertIs(first.state.phase, Phase.PROPOSING)
        self.assertEqual((second.state.phase, radio.commands), (Phase.NOT_YET, []))

    def pick(self, core, listing_id, radio_state=QUIET_RADIO, mode=Mode.FULL, t=0.0):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", t, 27.0, 180.0, 3)   # heading south, away from B
        return asyncio.run(core.step(t, Inputs(fix=near_a, actions=[TuneTo(listing_id)], radio_state=radio_state,
                                               mode=mode, link=Link.OK if mode is Mode.FULL else Link.NONE)))

    def test_a_phone_pick_tunes_sub_with_its_listed_tone_unconfirmed(self):  # ISC-78
        core, radio = self.full_core()
        out = self.pick(core, B.id)
        [(what, request)] = radio.commands
        self.assertEqual((what, request.output_hz, request.dcs_code), ("tune", B.output_hz, "023"))
        self.assertEqual((out.state.phase, out.state.proposal.listing_id), (Phase.TUNED, B.id))
        self.assertTrue(out.state.proposal.tone_set_unconfirmed)
        shown = [t.text for t in headunit.screen_for(out.state).texts]
        self.assertIn("not confirmed", shown)
        self.assertTrue(any(t.endswith("DCS 023 set") for t in shown), shown)

    def test_a_phone_pick_waits_for_a_quiet_sub_and_is_not_dropped(self):  # ISC-78, ISC-8
        core, radio = self.full_core()
        busy = RadioState(True, 1, 1, squelch_open=True, transmitting=False)
        self.assertIs(self.pick(core, B.id, radio_state=busy).state.phase, Phase.NOT_YET)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 5.0, 27.0, 180.0, 3)
        for t in range(1, 6):   # B is never a proposal here, and the pick still waits
            out = asyncio.run(core.step(float(t), Inputs(fix=near_a, radio_state=busy, mode=Mode.FULL, link=Link.OK)))
            self.assertIs(out.state.phase, Phase.NOT_YET)
        self.assertEqual(radio.commands, [])
        out = asyncio.run(core.step(6.0, Inputs(fix=near_a, radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK)))
        self.assertEqual(([c[1].output_hz for c in radio.commands], out.state.phase), ([B.output_hz], Phase.TUNED))

    def test_a_radio_back_after_a_loss_gets_its_repeater_again_without_a_buzz(self):  # ISC-85
        core, radio = self.full_core()
        self.pick(core, B.id)

        def at(t, **inputs):
            near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", t, 27.0, 180.0, 3)
            return asyncio.run(core.step(t, Inputs(fix=near_a, **inputs)))
        at(1.0, radio_events=["radio_lost"], radio_state=RadioState(link_up=False), link=Link.LOST)
        self.assertEqual(len(radio.commands), 1)
        busy = RadioState(True, 1, 1, squelch_open=True, transmitting=False)
        at(20.0, radio_events=["radio_connected"], radio_state=busy, mode=Mode.FULL, link=Link.OK)
        self.assertEqual(len(radio.commands), 1)
        out = at(21.0, radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK)
        first, again = radio.commands
        self.assertEqual((again, out.buzz), (first, ()))

    def test_the_screens_name_the_band_accept_tunes(self):  # ISC-84
        core, radio = self.full_core()
        self.assertEqual(self.pick(core, B.id).state.band, "Sub")
        radio.tunes = Tunes.MAIN
        self.assertEqual(self.pick(core, B.id, t=1.0).state.band, "Main")

    def test_collect_mode_ignores_a_phone_pick(self):  # ISC-55
        core, radio = self.full_core()
        out = self.pick(core, B.id, radio_state=None, mode=Mode.COLLECT)
        self.assertEqual((radio.commands, out.state.phase is Phase.TUNED), ([], False))

    def test_a_phone_pick_never_writes_a_tone_a_decoded_tone_disagreed_with(self):  # ISC-32
        core, radio = self.full_core()
        core.tone_blocked.add(B.id)
        out = self.pick(core, B.id)
        [(_, request)] = radio.commands
        self.assertEqual((request.dcs_code, request.ctcss_hz), (None, None))
        self.assertFalse(out.state.proposal.tone_set_unconfirmed)

    def test_a_waiting_retune_is_dropped_once_it_falls_behind(self):  # review finding 6
        core, radio = self.full_core()
        busy = RadioState(True, 1, 1, squelch_open=True, transmitting=False)

        def at(lat):
            return Fix(lat, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 0.0, 3)

        async def go():
            first = await core.step(0.0, Inputs(fix=at(44.8), confirmations=[(1, "cw", "KX0AAA")],
                                                radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK))
            act = headunit.action_for(first.state, headunit.Press(headunit.Button.ACCEPT, 120))
            await core.step(1.0, Inputs(fix=at(44.8), actions=[act], radio_state=busy, mode=Mode.FULL, link=Link.OK))
            gone = await core.step(2.0, Inputs(fix=at(46.5), radio_state=busy, mode=Mode.FULL, link=Link.OK))
            later = await core.step(30.0, Inputs(fix=at(46.5), radio_state=QUIET_RADIO, mode=Mode.FULL, link=Link.OK))
            return gone, later
        gone, later = asyncio.run(go())
        self.assertIsNot(gone.state.phase, Phase.NOT_YET)
        self.assertEqual(radio.commands, [])
        self.assertIsNot(later.state.phase, Phase.TUNED)

    def test_no_fix_since_start_is_announced_once(self):  # ISC-12
        buzzes = [b for t in range(0, 200) for b in self.step(t).buzz]
        self.assertEqual(buzzes, [Buzz.LOOK])

    def test_quiet_lets_the_shutdown_countdown_through(self):
        self.drive_first()
        shown = self.step(0, self.parked(0))
        self.step(0.5, self.parked(0), self.press(shown, headunit.Button.QUIET))
        out = None
        for t in range(1, 15 * 60 + 1):
            out = self.step(t, self.parked(t))
        self.assertEqual((out.state.quiet, out.buzz), (True, (Buzz.SHUTDOWN,)))

    def test_quiet_silences_the_buzzer_until_pressed_again(self):  # ISC-70
        shown = self.step(0, self.parked(0))
        out = self.step(1, None, self.press(shown, headunit.Button.QUIET))
        self.assertEqual((out.buzz, out.state.quiet), ((), True))
        out = self.step(2, self.parked(2), self.press(out, headunit.Button.QUIET))
        self.assertFalse(out.state.quiet)


if __name__ == "__main__":
    unittest.main()
