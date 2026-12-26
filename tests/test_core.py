"""Replay tests for scout/core.py. A
synthetic drive runs north past two repeaters; every record here is made up."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import dataclass, replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import geo  # noqa: E402
from scout.config import Config, GpsConfig  # noqa: E402
from scout.confirm import Confirmation  # noqa: E402
from scout.core import Inputs, ScoutCore  # noqa: E402
from scout.observations import ObservationLog  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.listings import Ctcss, Dcs  # noqa: E402
from scout.radio.driver import RadioState  # noqa: E402
from scout.radio.profile import ANY_FM  # noqa: E402
from tests.sim import SimulatedRadio  # noqa: E402
from scout.state import Calling, Mode, Tune  # noqa: E402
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


A = L(1, 147_250_000, 147_850_000, 45.0, -122.05, location="Alpha Peak", callsign="KX0AAA")
B = L(2, 444_500_000, 449_500_000, 45.3, -121.95, tone_up="D023", location="Bravo Hill", callsign="KX0BBB")
QUIET_RADIO = RadioState(True, transmitting=False)
LISTENED = {A.output_hz: 1.0, B.output_hz: 1.0}     # the SDR covered both frequencies every second


def track(seconds=3000, start=44.6, speed=30.0):
    """One fix a second, north along -122.0 at speed m/s."""
    for t in range(seconds):
        lat, lon = geo.destination(start, -122.0, 0.0, speed * t)
        yield t, Fix(lat, lon, f"2026-12-13T20:{t // 60 % 60:02d}:{t % 60:02d}Z", float(t), speed, 0.0)


def tuned(state):
    """The band has just gone to a repeater picked on the phone."""
    return state.tune is not None and state.tune.waiting is None


def heard_at(fix):
    """What the SDR hears: each repeater within 25 km."""
    return {x.output_hz: 25.0 for x in (A, B)
            if geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= 25_000}


class Replay:
    def __init__(self, tmp: Path, full: bool):
        self.log = ObservationLog(tmp / f"obs-{'full' if full else 'collect'}.sqlite")
        self.log.start_session(Config().coverage.min_silent_dwell_s)
        self.radio = SimulatedRadio() if full else None
        self.full = full
        self.core = ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(self.radio), now=0.0)
        self.outputs = []

    async def run(self, seconds=3000):
        """The drive, with the first proposal picked on the phone once."""
        picked = False
        for t, fix in track(seconds):
            picks = []
            if not picked and self.outputs and self.outputs[-1].state.proposal is not None:
                picks, picked = [self.outputs[-1].state.proposal.listing_id], True
            confirmations = [Confirmation(1, "cw", "KX0AAA")] if t == 1100 else []
            out = await self.core.step(float(t), Inputs(
                fix=fix, fix_age_s=0.0, heard=heard_at(fix), listened=LISTENED, confirmations=confirmations, picks=picks,
                radio_state=QUIET_RADIO if self.full else RadioState(link_up=False),
                mode=Mode.FULL if self.full else Mode.COLLECT))
            self.outputs.append(out)
        self.core.close()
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

    def test_collect_and_full_mode_log_the_same_data(self):
        for sql in ("SELECT listing_id, receiver, result, dwell_s, heard_s, confirmed, lat, lon FROM passes ORDER BY id",
                    "SELECT receiver, output_hz, level_db, lat, lon FROM detections ORDER BY id",
                    "SELECT listing_id, method, value, receiver, lat, lon FROM confirmations ORDER BY id"):
            self.assertEqual(self.collect.table(sql), self.full.table(sql), sql)
        self.assertEqual(self.collect.table("SELECT DISTINCT mode FROM passes"), [("collect",)])
        self.assertEqual(self.full.table("SELECT DISTINCT mode FROM passes"), [("full",)])

    def test_a_collect_session_completes_with_a_full_log(self):
        passes = self.collect.table("SELECT listing_id, result FROM passes ORDER BY listing_id")
        self.assertEqual(passes, [(1, "heard"), (2, "heard")])
        self.assertEqual(self.collect.table("SELECT count(*) FROM confirmations"), [(1,)])

    def test_the_confirmed_repeater_is_proposed_in_both_modes(self):
        for replay in (self.collect, self.full):
            proposed = {o.state.proposal.listing_id for o in replay.outputs if o.state.proposal is not None}
            self.assertEqual(proposed, {1})

    def test_a_tune_reaches_the_radio_only_in_full_mode(self):
        self.assertEqual([c for c, _ in self.full.radio.commands], ["tune"])
        request = self.full.radio.commands[0][1]
        self.assertEqual((request.output_hz, request.tone), (147_250_000, Ctcss(100.0)))
        self.assertTrue(any(tuned(o.state) for o in self.full.outputs))
        self.assertFalse(any(o.state.tune for o in self.collect.outputs))


class StepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = ObservationLog(Path(tmp.name) / "obs.sqlite")
        self.addCleanup(self.log.close)
        self.log.start_session(Config().coverage.min_silent_dwell_s)
        self.core = ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(None), now=0.0)

    def step(self, t, fix=None, picks=()):
        return asyncio.run(self.core.step(float(t), Inputs(fix=fix, picks=list(picks))))

    def parked(self, t):
        return Fix(44.6, -122.0, "2026-12-13T20:00:00Z", float(t), 0.0, None)

    def drive_first(self):
        """90 s at 30 mph up to t=0: a drive, so the drive-end shutdown applies."""
        for t in range(-90, 0):
            self.step(t, Fix(44.6 + t * 13.4 / 111_195, -122.0, "2026-12-13T20:00:00Z", float(t), 13.4, 0.0))

    def test_parked_15_min_counts_down_and_a_tune_does_not_cancel_it(self):
        self.drive_first()
        outs = [self.step(t, self.parked(t)) for t in range(15 * 60 + 1)]
        outs += [self.step(15 * 60 + 1, self.parked(15 * 60 + 1), [A.id])]
        outs += [self.step(t, self.parked(t)) for t in range(15 * 60 + 2, 15 * 60 + 70)]
        self.assertEqual(next(t for t, o in enumerate(outs) if o.halt), 15 * 60 + 60)

    def test_never_shuts_itself_down_with_a_bench_position_set(self):
        at_bench = Config(gps=GpsConfig(bench_position=(44.6, -122.0)))
        self.core = ScoutCore(at_bench, [A, B], self.log, ANY_FM, SubBandController(None), now=0.0)
        self.drive_first()
        outs = [self.step(t, self.parked(t)) for t in range(20 * 60)]
        self.assertFalse([o for o in outs if o.halt])

    def test_every_listing_in_range_is_nearby_and_lit_once_heard_twice_a_minute_apart(self):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None)
        quiet = asyncio.run(self.core.step(0.0, Inputs(fix=near_a, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.name, s.heard) for s in quiet.state.nearby], [(1, "Alpha Peak", False)])
        blip = asyncio.run(self.core.step(1.0, Inputs(fix=near_a, heard={A.output_hz: 26.0}, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.heard) for s in blip.state.nearby], [(1, False)])   # a lone blip
        again = asyncio.run(self.core.step(61.0, Inputs(fix=near_a, heard={A.output_hz: 20.0}, listened=LISTENED)))
        self.assertEqual([(s.listing_id, s.heard, s.heard_now) for s in again.state.nearby], [(1, True, True)])
        s = again.state.nearby[0]
        self.assertEqual(s.times_heard, 2)        # both signals, counted at the minute's refresh
        self.assertEqual((s.input_hz, s.tone, s.mode, s.callsign, s.last_heard), (A.input_hz, "100.0", "FM", "KX0AAA", None))
        self.assertEqual(asyncio.run(self.core.step(62.0, Inputs(fix=None))).state.nearby, ())   # no position, no map

    def test_a_signal_that_never_changes_as_you_drive_goes_dark_again(self):
        """Noise from the truck. A repeater's signal changes, so it stays lit."""
        def lit(level):
            core = ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(None), now=0.0)
            self.log.start_session(Config().coverage.min_silent_dwell_s)
            seen = []
            for t in range(0, 480, 20):                                              # 14 km at 30 m/s
                lat, lon = geo.destination(44.9, -122.05, 0.0, 30.0 * t)
                fix = Fix(lat, lon, "2026-12-13T20:00:00Z", float(t), 30.0, 0.0)
                state = asyncio.run(core.step(float(t), Inputs(fix=fix, heard={A.output_hz: level(t)}, listened=LISTENED))).state
                seen += [(s.heard_now, s.times_heard > 0) for s in state.nearby if s.listing_id == A.id]
            core.close()
            return seen

        def heard_before():
            """Whether the next trip's map says it was heard on an earlier one: at the start, and a minute later."""
            core = ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(None), now=0.0)
            near_a = Fix(44.95, -122.05, "2026-12-13T21:00:00Z", 0.0, 0.0, None)
            states = [asyncio.run(core.step(t, Inputs(fix=replace(near_a, received=t)))).state for t in (0.0, 61.0)]
            return [state.nearby[0].last_heard is not None for state in states]
        noise = lit(lambda t: 15.0 + t % 3 / 10)
        self.assertIn((True, True), noise)               # at first it could be a repeater
        self.assertEqual(noise[-1], (False, False))
        self.assertEqual(heard_before(), [False, False])
        self.assertEqual(lit(lambda t: 15.0 + t % 50)[-1], (True, True))
        self.assertEqual(heard_before(), [True, True])

    def test_a_decoded_id_lights_a_nearby_listing_at_once(self):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None)
        out = asyncio.run(self.core.step(0.0, Inputs(fix=near_a, listened=LISTENED,
                                                     confirmations=[Confirmation(1, "cw", "KX0AAA")])))
        self.assertEqual([(s.listing_id, s.heard_now) for s in out.state.nearby], [(1, True)])

    def test_a_carrier_two_nearby_listings_share_lights_neither(self):
        twin = L(3, A.output_hz, A.input_hz, 45.02, -122.0, location="Alpha Twin", callsign="KX0CCC")
        core = ScoutCore(Config(), [A, B, twin], self.log, ANY_FM, SubBandController(None), now=0.0)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None)
        out = asyncio.run(core.step(0.0, Inputs(fix=near_a, heard={A.output_hz: 20.0}, listened=LISTENED)))
        self.assertEqual(sorted((s.listing_id, s.heard) for s in out.state.nearby), [(1, False), (3, False)])

    def test_a_bench_position_is_recorded_as_one(self):
        bench = Fix(44.95, -122.05, "bench", 0.0, 0.0, None, bench=True)
        out = self.step(0, bench)
        asyncio.run(self.core.step(1.0, Inputs(fix=bench, heard={A.output_hz: 30.0}, listened=LISTENED)))
        con = sqlite3.connect(self.log.path)
        try:
            rows = con.execute("SELECT output_hz, fix_time FROM detections").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [(A.output_hz, "bench")])
        self.assertTrue(out.state.bench)

    def test_transmitting_blinds_the_sdr_in_full_mode(self):
        core = ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(SimulatedRadio()), now=0.0)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 0.0, None)
        tx = RadioState(True, transmitting=True)

        async def go():
            for t in range(5):
                await core.step(float(t), Inputs(fix=near_a, heard={A.output_hz: 30.0}, listened=LISTENED,
                                                 radio_state=tx, mode=Mode.FULL))
            await core.step(5.0, Inputs(fix=near_a, radio_state=QUIET_RADIO, mode=Mode.FULL))
        asyncio.run(go())
        con = sqlite3.connect(self.log.path)
        try:
            detections = con.execute("SELECT count(*) FROM detections").fetchone()[0]
            blinded = con.execute("SELECT reason FROM blinded").fetchall()
        finally:
            con.close()
        self.assertEqual((detections, blinded), (0, [("transmitting",)]))
        core.close()
        con = sqlite3.connect(self.log.path)
        try:
            self.assertEqual(con.execute("SELECT count(*) FROM passes WHERE result = 'heard'").fetchone()[0], 0)
        finally:
            con.close()

    def full_core(self):
        radio = SimulatedRadio()
        return ScoutCore(Config(), [A, B], self.log, ANY_FM, SubBandController(radio), now=0.0), radio

    def pick(self, core, listing_id, radio_state=QUIET_RADIO, mode=Mode.FULL, t=0.0):
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", t, 27.0, 180.0)   # heading south, away from B
        return asyncio.run(core.step(t, Inputs(fix=near_a, picks=[listing_id], radio_state=radio_state,
                                               mode=mode)))

    def test_a_tune_is_judged_on_this_seconds_poll(self):
        core, radio = self.full_core()
        busy = RadioState(True, transmitting=True)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 180.0)
        asyncio.run(core.step(0.0, Inputs(fix=near_a, radio_state=QUIET_RADIO, mode=Mode.FULL)))   # quiet a second ago
        self.assertEqual(self.pick(core, B.id, radio_state=busy, t=1.0).state.tune.waiting, "transmitting")
        self.assertEqual(radio.commands, [])

    def test_a_phone_pick_tunes_with_its_listed_tone_unconfirmed(self):
        core, radio = self.full_core()
        out = self.pick(core, B.id)
        [(what, request)] = radio.commands
        self.assertEqual((what, request.output_hz, request.tone), ("tune", B.output_hz, Dcs("023")))
        self.assertEqual(out.state.tune, Tune(out.state.tune.target, None, "unconfirmed"))
        self.assertEqual(out.state.tune.target.listing_id, B.id)

    def test_a_phone_pick_waits_until_you_stop_transmitting_and_is_not_dropped(self):
        core, radio = self.full_core()
        busy = RadioState(True, transmitting=True)
        self.assertEqual(self.pick(core, B.id, radio_state=busy).state.tune.waiting, "transmitting")
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 5.0, 27.0, 180.0)
        for t in range(1, 6):   # B is never a proposal here, and the pick still waits
            out = asyncio.run(core.step(float(t), Inputs(fix=near_a, radio_state=busy, mode=Mode.FULL)))
            self.assertEqual(out.state.tune.waiting, "transmitting")
        self.assertEqual(radio.commands, [])
        out = asyncio.run(core.step(6.0, Inputs(fix=near_a, radio_state=QUIET_RADIO, mode=Mode.FULL)))
        self.assertEqual([c[1].output_hz for c in radio.commands], [B.output_hz])
        self.assertTrue(tuned(out.state))

    def test_a_radio_back_after_a_loss_gets_its_repeater_again(self):
        core, radio = self.full_core()
        self.pick(core, B.id)

        def at(t, **inputs):
            near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", t, 27.0, 180.0)
            return asyncio.run(core.step(t, Inputs(fix=near_a, **inputs)))
        at(1.0, radio_state=RadioState(link_up=False))       # collect mode: the radio is gone
        self.assertEqual(len(radio.commands), 1)
        radio.transmitting = True
        at(20.0, radio_state=QUIET_RADIO, mode=Mode.FULL)
        self.assertEqual(len(radio.commands), 1)
        radio.transmitting = False
        at(22.0, radio_state=QUIET_RADIO, mode=Mode.FULL)
        first, again = radio.commands
        self.assertEqual(again, first)

    def test_before_the_clock_is_set_it_guides_and_tunes_but_logs_nothing(self):
        """Then what was already going on is logged as starting when the clock was set."""
        path = self.log.path.with_name("unset.sqlite")
        log, radio = ObservationLog(path), SimulatedRadio()
        self.addCleanup(log.close)
        core = ScoutCore(Config(), [A, B], log, ANY_FM, SubBandController(radio), now=0.0)
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 0.0)

        def at(t, **inputs):
            return asyncio.run(core.step(t, Inputs(fix=replace(near_a, received=t), radio_state=QUIET_RADIO,
                                                   mode=Mode.FULL, listened=LISTENED, **inputs))).state

        def logged(sql):
            return log.con.execute(sql).fetchall()
        with mock.patch("scout.observations.utc_now", return_value="2026-12-13T01:46:13+00:00"):    # the old date
            state = at(0.0, heard={A.output_hz: 25.0}, picks=[A.id],
                       confirmations=[Confirmation(A.id, "cw", "KX0AAA")])
            at(1.0, blinded=True)
        self.assertFalse(state.logging)
        self.assertEqual({s.listing_id for s in state.nearby if s.heard}, {A.id})
        self.assertEqual([request.output_hz for _, request in radio.commands], [A.output_hz])
        self.assertEqual(logged("SELECT * FROM sessions"), [])

        core.start_logging()
        state = at(2.0, heard={A.output_hz: 25.0})
        self.assertTrue(state.logging)
        self.assertEqual(logged("SELECT output_hz FROM detections"), [(A.output_hz,)])   # though it's the same signal
        self.assertEqual(core.confirmed_now, set())     # so the SDR listens for its ID again, and this time it's logged
        core.close()
        dates = {row[0][:10] for table, column in (("sessions", "started_at"), ("passes", "started_at"), ("detections", "ts"))
                 for row in logged(f"SELECT {column} FROM {table}")}
        self.assertNotIn("2026-12-13", dates)
        self.assertEqual(logged("SELECT * FROM blinded"), [])

    def test_two_picks_in_one_step_tune_only_the_last(self):
        core, radio = self.full_core()
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 180.0)
        out = asyncio.run(core.step(0.0, Inputs(fix=near_a, picks=[A.id, B.id], radio_state=QUIET_RADIO,
                                                mode=Mode.FULL)))
        self.assertEqual([request.output_hz for _, request in radio.commands], [B.output_hz])
        self.assertEqual(out.state.tune.target.listing_id, B.id)

    def test_a_calling_frequency_tunes_as_simplex_with_no_tone_and_needs_no_position(self):
        core, radio = self.full_core()
        out = asyncio.run(core.step(0.0, Inputs(fix=None, picks=[Calling(446_000_000)], radio_state=QUIET_RADIO,
                                                mode=Mode.FULL)))
        [(what, request)] = radio.commands
        self.assertEqual((what, request.output_hz, request.offset_hz, request.mode, request.tone),
                         ("tune", 446_000_000, 0, "FM", None))
        self.assertEqual(out.state.tune, Tune(Calling(446_000_000), None, "none"))

    def test_a_calling_frequency_waits_until_you_stop_transmitting(self):
        core, radio = self.full_core()
        out = self.pick(core, Calling(146_520_000), radio_state=RadioState(True, transmitting=True))
        self.assertEqual((out.state.tune.waiting, radio.commands), ("transmitting", []))

    def test_only_the_operators_own_calling_frequencies_tune_and_only_with_a_radio(self):
        core, radio = self.full_core()
        self.pick(core, Calling(147_000_000))
        self.pick(core, Calling(146_520_000), radio_state=RadioState(link_up=False), mode=Mode.COLLECT, t=1.0)
        self.assertEqual(radio.commands, [])

    def test_calling_frequencies_the_radio_cant_use_arent_offered(self):
        def offered(profile, mhz=(146.52, 446.0)):
            cfg = replace(Config(), phoneview=replace(Config().phoneview, calling_mhz=mhz))
            core = ScoutCore(cfg, [], self.log, profile, SubBandController(None), now=0.0)
            return [c.output_hz for c in asyncio.run(core.step(0.0, Inputs(fix=None))).state.calling]
        self.assertEqual(offered(ANY_FM), [146_520_000, 446_000_000])
        self.assertEqual(offered(replace(ANY_FM, bands_hz=((144_000_000, 148_000_000),))), [146_520_000])
        self.assertEqual(offered(replace(ANY_FM, modes=("DV",))), [])
        self.assertEqual(offered(ANY_FM, ()), [])

    def test_collect_mode_ignores_a_phone_pick(self):
        core, radio = self.full_core()
        out = self.pick(core, B.id, radio_state=RadioState(link_up=False), mode=Mode.COLLECT)
        self.assertEqual((radio.commands, out.state.tune), ([], None))

    def test_a_phone_pick_never_writes_a_tone_a_decoded_tone_disagreed_with(self):
        core, radio = self.full_core()
        near_a = Fix(44.95, -122.05, "2026-12-13T20:00:00Z", 0.0, 27.0, 180.0)
        disputed = Confirmation(B.id, "cw", "KX0BBB", tone_ok=False)    # its ID matched, but not its tone
        asyncio.run(core.step(0.0, Inputs(fix=near_a, confirmations=[disputed], radio_state=QUIET_RADIO,
                                          mode=Mode.FULL)))
        out = self.pick(core, B.id, t=1.0)
        [(_, request)] = radio.commands
        self.assertIsNone(request.tone)
        self.assertEqual(out.state.tune.tone, "none")


if __name__ == "__main__":
    unittest.main()
