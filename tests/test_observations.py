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

from scout.liveness import liveness  # noqa: E402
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


def drive(tracker, mode="collect", heard=(), blinded=lambda i: False, confirm=(), no_fix=lambda i: False,
          start=44.5, end=45.5, steps=111):
    """Drives north along -122.0 from start to end latitude, one tick a second."""
    for i in range(steps):
        lat = start + (end - start) * i / (steps - 1)
        stamp = None if no_fix(i) else {"lat": lat, "lon": -122.0, "fix_age_s": 1.0,
                                        "fix_time": f"2026-12-13T20:{i // 60:02d}:{i % 60:02d}Z"}
        tracker.update(float(i), stamp, mode, blinded(i), set(heard) if 40 <= i <= 60 else set(),
                       set(confirm) if i == 50 else set())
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

    def test_confirmation_marks_the_pass(self):
        drive(self.tracker(), confirm={1})
        self.assertEqual((self.rows()[1]["result"], self.rows()[1]["confirmed"]), ("heard", 1))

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


if __name__ == "__main__":
    unittest.main()
