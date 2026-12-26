"""Tests for scout/report.py. Every record here is made up."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.listings import import_route, load  # noqa: E402
from scout.observations import ObservationLog  # noqa: E402
from scout.position import Stamp  # noqa: E402
from scout.report import summary  # noqa: E402
from tests import test_listings  # noqa: E402

STAMP = Stamp(45.1, -122.2, 1.0, "2026-12-13T20:00:00Z")


class ReportTest(unittest.TestCase):
    def test_summary_lists_heard_and_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, log_path = Path(tmp) / "listings.sqlite", Path(tmp) / "obs.sqlite"
            import_route(list(test_listings.write_route(Path(tmp))), db)
            log = ObservationLog(log_path)
            for _ in range(3):
                log.start_session(min_silent_dwell_s=0)     # a new log
                log.record_pass(1, "collect", True, 600, 30, True, "2026-12-13T20:00:00Z", STAMP)
                log.record_pass(4, "collect", False, 600, 0, False, "2026-12-13T20:00:00Z", STAMP)
                log.end_session()
            log.close()
            text = summary(db, log_path)
        self.assertIn("3 trip(s) logged; 9 listings; 2 with evidence.", text)
        self.assertIn("146.940− KX0AAA Testville, Oregon: heard on 3 of 3 trips", text)
        self.assertIn("confirmed", text)
        self.assertIn("145.290− KX0BBB Sample City, Arizona: silent on 3 passes", text)

    def test_summary_names_the_noise_and_doesnt_call_it_heard(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, log_path = Path(tmp) / "listings.sqlite", Path(tmp) / "obs.sqlite"
            import_route(list(test_listings.write_route(Path(tmp))), db)
            x = next(x for x in load(db) if x.id == 1)
            log = ObservationLog(log_path)
            log.start_session(min_silent_dwell_s=0)
            log.record_pass(1, "collect", True, 600, 300, False, "2026-12-13T20:00:00Z", STAMP)
            for i in range(8):
                log.record_detection("collect", x.output_hz, 15.0, STAMP._replace(lat=x.latitude + i / 100, lon=x.longitude))
            log.close()
            text = summary(db, log_path)
        self.assertIn("Heard (0):", text)
        self.assertIn("so noise and not counted (1):\n  146.940− KX0AAA Testville, Oregon: on 1 trip(s)", text)

    def test_no_log_yet(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = summary(Path(tmp) / "none.sqlite", Path(tmp) / "none-log.sqlite")
        self.assertIn("0 trip(s) logged; 0 listings; 0 with evidence.", text)


if __name__ == "__main__":
    unittest.main()
