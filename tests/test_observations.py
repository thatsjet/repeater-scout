"""Tests for scout/observations.py and scout/liveness.py (ISC-13, ISC-21 to
ISC-23, ISC-54, ISC-56). Every record here is made up."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.liveness import TimesHeard, liveness  # noqa: E402
from scout.observations import ObservationLog, PassTracker, default_coverage_m  # noqa: E402


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int
    latitude: float
    longitude: float
    position_exact: bool = True


NORTH = L(1, 147_250_000, 45.0, -122.0)     # on the route
EAST = L(2, 444_500_000, 45.0, -121.75)     # ~20 km east of the route
FAR = L(3, 146_940_000, 47.0, -122.0)       # never in range
TICK_S = 3.0                                # so ticks 40 and 60 are a minute apart


def drive(tracker, mode="collect", heard=(), blinded=lambda i: False, confirm=(), no_fix=lambda i: False,
          start=44.5, end=45.5, steps=111, cut_at=None, heard_ticks=range(40, 61)):
    """Drives north along -122.0 from start to end latitude, one tick every
    TICK_S seconds, with the receiver listening a second to every frequency
    each tick except while blinded. The heard frequencies carry a signal at
    heard_ticks: by default ticks 40 to 60, a minute apart, so heard. cut_at is
    a power cut: the drive stops at that tick with its passes still open."""
    freqs = {x.output_hz for x in tracker.listings}
    for i in range(steps if cut_at is None else cut_at):
        lat = start + (end - start) * i / (steps - 1)
        stamp = None if no_fix(i) else {"lat": lat, "lon": -122.0, "fix_age_s": 1.0,
                                        "fix_time": f"2026-12-13T20:{i // 60:02d}:{i % 60:02d}Z"}
        listened = {} if blinded(i) else dict.fromkeys(freqs, 1.0)
        tracker.update(i * TICK_S, stamp, mode, listened, set(heard) if i in heard_ticks else set(),
                       set(confirm) if i == 50 else set())
    if cut_at is None:
        tracker.close_all(mode)


class PassTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "obs.sqlite"
        self.log = ObservationLog(self.path)
        self.addCleanup(self.log.close)
        self.log.start_session()

    def tracker(self, **kw):
        return PassTracker(self.log, [NORTH, EAST, FAR], coverage_m=lambda x: 30_000, min_dwell_s=20, **kw)

    def rows(self):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            return {r["listing_id"]: dict(r) for r in con.execute("SELECT * FROM passes")}
        finally:
            con.close()

    def test_heard_and_silent_passes_with_dwell_and_position(self):
        drive(self.tracker(), heard={147_250_000})
        rows = self.rows()
        self.assertEqual(set(rows), {1, 2})
        north, east = rows[1], rows[2]
        self.assertEqual((north["result"], east["result"]), ("heard", "silent"))
        self.assertGreater(north["dwell_s"], 40)
        self.assertEqual(north["heard_s"], 21.0)  # ticks 40 to 60, one second each
        for row in rows.values():  # ISC-13 and ISC-54
            self.assertEqual((row["receiver"], row["mode"]), ("sdr", "collect"))
            for column in ("lat", "lon", "fix_age_s", "fix_time"):
                self.assertIsNotNone(row[column])

    def test_a_short_silent_pass_is_not_recorded(self):
        drive(PassTracker(self.log, [NORTH], coverage_m=lambda x: 30_000, min_dwell_s=1000))
        self.assertEqual(self.rows(), {})

    def test_blinded_seconds_record_nothing(self):  # ISC-56
        drive(self.tracker(), heard={147_250_000, 444_500_000}, blinded=lambda i: True)
        self.assertEqual(self.rows(), {})

    def test_a_signal_while_blinded_is_not_heard(self):
        drive(self.tracker(), heard={147_250_000}, blinded=lambda i: 40 <= i <= 60)
        self.assertEqual(self.rows()[1]["result"], "silent")

    def test_no_fix_counts_for_nothing(self):
        drive(self.tracker(), heard={147_250_000}, no_fix=lambda i: 35 <= i <= 65)
        north = self.rows()[1]
        self.assertEqual(north["result"], "silent")
        self.assertLess(north["dwell_s"], 50)

    def test_an_sdr_that_isnt_listening_records_no_silence(self):  # dwell is listening time, not clock time
        tracker = self.tracker()
        for i in range(111):
            stamp = {"lat": 44.5 + i / 110, "lon": -122.0, "fix_age_s": 1.0, "fix_time": "2026-12-13T20:00:00Z"}
            tracker.update(float(i), stamp, "collect", {})       # unplugged, dead or busy elsewhere
        tracker.close_all("collect")
        self.assertEqual(self.rows(), {})

    def test_a_carrier_on_a_shared_frequency_is_pinned_on_neither(self):
        twin_a, twin_b = L(7, 146_940_000, 45.0, -122.02), L(8, 146_940_000, 45.05, -121.98)
        drive(PassTracker(self.log, [twin_a, twin_b], coverage_m=lambda x: 30_000, min_dwell_s=20),
              heard={146_940_000})
        self.assertEqual(self.rows(), {})
        drive(PassTracker(self.log, [twin_a, twin_b], coverage_m=lambda x: 30_000, min_dwell_s=20),
              heard={146_940_000}, confirm={7})
        self.assertEqual({k: v["result"] for k, v in self.rows().items()}, {7: "heard"})

    def test_open_passes_survive_a_power_cut(self):  # recovered at the next start
        drive(self.tracker(), heard={147_250_000}, cut_at=70)   # cut mid-drive, still in coverage
        self.assertEqual(self.rows(), {})
        self.log.close()
        log = ObservationLog(self.path)
        log.start_session()
        log.close()
        self.assertEqual(self.rows()[1]["result"], "heard")

    def test_confirmation_marks_the_pass(self):
        drive(self.tracker(), confirm={1})
        self.assertEqual((self.rows()[1]["result"], self.rows()[1]["confirmed"]), ("heard", 1))

    def test_a_lone_blip_is_silent_with_its_second_kept(self):
        drive(self.tracker(), heard={147_250_000}, heard_ticks={50})
        self.assertEqual((self.rows()[1]["result"], self.rows()[1]["heard_s"]), ("silent", 1.0))

    def test_a_signal_twice_under_a_minute_apart_is_not_heard(self):
        drive(self.tracker(), heard={147_250_000}, heard_ticks={40, 59})    # 57 s apart
        self.assertEqual(self.rows()[1]["result"], "silent")

    def test_a_signal_twice_a_minute_apart_is_heard(self):
        drive(self.tracker(), heard={147_250_000}, heard_ticks={40, 60})
        self.assertEqual(self.rows()[1]["result"], "heard")

    def test_a_lone_blip_open_at_a_power_cut_is_recovered_silent(self):
        drive(self.tracker(), heard={147_250_000}, heard_ticks={50}, cut_at=70)
        self.assertEqual(self.rows(), {})
        self.log.close()
        log = ObservationLog(self.path)
        log.start_session(min_silent_dwell_s=20)     # as the tracker's
        log.close()
        self.assertEqual(self.rows()[1]["result"], "silent")

    def test_a_log_from_before_the_span_keeps_working(self):
        self.log.con.execute("ALTER TABLE open_passes DROP COLUMN heard_span_s")
        stamp = (45.0, -122.0, 1.0, "2026-12-13T20:00:00Z")
        for listing_id, confirmed in ((1, 0), (2, 1)):     # both heard for a while, before the span was kept
            self.log.con.execute(
                "INSERT INTO open_passes (session_id, listing_id, receiver, mode, dwell_s, heard_s, confirmed,"
                " started_at, updated_at, lat, lon, fix_age_s, fix_time) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.log.session_id, listing_id, "sdr", "collect", 600.0, 30.0, confirmed, "t0", "t1", *stamp))
        self.log.close()
        log = ObservationLog(self.path)
        log.start_session()
        log.close()
        self.assertEqual({k: v["result"] for k, v in self.rows().items()}, {1: "silent", 2: "heard"})

    def test_default_coverage(self):
        self.assertEqual(default_coverage_m(L(1, 147_000_000, 0, 0)), 40_000)
        self.assertEqual(default_coverage_m(L(1, 444_000_000, 0, 0)), 30_000)
        self.assertEqual(default_coverage_m(L(1, 444_000_000, 0, 0, position_exact=False)), 40_000)


class LivenessTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "obs.sqlite"
        self.log = ObservationLog(self.path)
        self.addCleanup(self.log.close)

    def trip(self, mode="collect", heard=(), receiver="sdr", confirm=()):
        self.log.start_session()
        drive(PassTracker(self.log, [NORTH, EAST], coverage_m=lambda x: 30_000, min_dwell_s=20,
                          receiver=receiver), mode=mode, heard=heard, confirm=confirm)
        self.log.end_session()

    def test_score_heard_trips_and_last_heard(self):
        self.trip(heard={147_250_000})
        self.trip(mode="full", heard={147_250_000})
        self.trip()
        north, east = liveness(self.path)[1], liveness(self.path)[2]
        self.assertEqual((north.trips, north.heard_trips, north.heard_passes, north.silent_passes), (3, 2, 2, 1))
        self.assertAlmostEqual(north.score, 2.5 / 4)
        self.assertIsNotNone(north.last_heard)
        self.assertEqual((east.trips, east.heard_trips, east.last_heard), (3, 0, None))

    def test_three_silent_passes_and_never_heard_is_flagged(self):  # ISC-23
        for _ in range(2):
            self.trip()
        self.assertFalse(liveness(self.path)[2].flagged_silent)
        self.trip()
        self.assertTrue(liveness(self.path)[2].flagged_silent)
        self.trip(heard={444_500_000})
        self.assertFalse(liveness(self.path)[2].flagged_silent)

    def test_collect_and_full_mode_count_the_same(self):  # ISC-54
        self.trip(mode="collect", heard={147_250_000})
        collect = liveness(self.path)[1]
        self.path.unlink()
        self.log = ObservationLog(self.path)
        self.trip(mode="full", heard={147_250_000})
        full = liveness(self.path)[1]
        self.assertEqual((collect.trips, collect.heard_trips, collect.score), (full.trips, full.heard_trips, full.score))

    def test_radio_silence_adds_no_silent_evidence(self):  # ISC-54: radio checks only add evidence
        self.trip(receiver="radio")
        self.assertEqual(liveness(self.path), {})
        self.trip(receiver="radio", heard={444_500_000})
        east = liveness(self.path)[2]
        self.assertEqual((east.trips, east.heard_trips, east.silent_passes), (1, 1, 0))

    def test_confirmations_count_as_heard(self):
        self.trip(confirm={2})
        east = liveness(self.path)[2]
        self.assertTrue(east.confirmed)
        self.assertEqual(east.heard_trips, 1)

    def test_no_log_yet(self):
        self.assertEqual(liveness(Path(self.path.parent) / "missing.sqlite"), {})
        times = TimesHeard([NORTH], coverage_m=lambda x: 30_000)
        times.refresh(Path(self.path.parent) / "missing.sqlite")
        self.assertEqual(times[1], 0)


class TimesHeardTest(unittest.TestCase):
    """How many separate times each listing has been heard, for the map's dot sizes (ISC-77)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "obs.sqlite"
        self.log = ObservationLog(self.path)
        self.addCleanup(self.log.close)
        self.log.start_session()

    def detect(self, hz, lat, lon, n=1):
        for _ in range(n):
            self.log.record_detection("sdr", "collect", hz, 12.0,
                                      {"lat": lat, "lon": lon, "fix_age_s": 1.0, "fix_time": "2026-12-13T20:00:00Z"})

    def test_each_detection_in_coverage_counts_once_across_refreshes(self):
        times = TimesHeard([NORTH, EAST, FAR], coverage_m=lambda x: 30_000)
        self.detect(147_250_000, 45.1, -122.0, n=3)     # 11 km from NORTH
        self.detect(146_940_000, 45.1, -122.0)          # FAR's frequency, 211 km from it
        times.refresh(self.path)
        self.assertEqual((times[1], times[2], times[3]), (3, 0, 0))
        times.refresh(self.path)                        # nothing new
        self.detect(147_250_000, 45.0, -122.0)
        times.refresh(self.path)
        self.assertEqual(times[1], 4)

    def test_a_detection_two_listings_on_its_frequency_cover_counts_for_neither(self):
        twin = L(7, 147_250_000, 45.2, -122.0)          # NORTH's frequency, 22 km north of it
        times = TimesHeard([NORTH, twin], coverage_m=lambda x: 30_000)
        self.detect(147_250_000, 45.1, -122.0)          # 11 km from each
        self.detect(147_250_000, 44.9, -122.0)          # 11 km from NORTH, 33 km from the twin
        times.refresh(self.path)
        self.assertEqual((times[1], times[7]), (1, 0))


if __name__ == "__main__":
    unittest.main()
