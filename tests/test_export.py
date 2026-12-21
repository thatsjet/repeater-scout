"""Tests for scout/export.py. Every record here is made up."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.export import HEADER, chosen_listings, export, rows  # noqa: E402
from scout.listings import import_route  # noqa: E402
from scout.liveness import Liveness  # noqa: E402
from scout.observations import ObservationLog  # noqa: E402
from scout.position import Stamp  # noqa: E402
from tests import test_listings  # noqa: E402


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int
    input_hz: int
    tone_up: str | None = None
    callsign: str | None = "KX0AAA"
    location: str = "Testville"
    state: str = "Oregon"
    icom_mode: str = "FM"
    modes: str = "FM"


FM = L(1, 145_270_000, 144_670_000, "107.2", location="Sample City Peak North")
DCS = L(2, 444_500_000, 449_500_000, "D023", callsign=None)
DV = L(3, 440_100_000, 445_100_000, icom_mode="DV", modes="DSTAR", callsign="KX0CCC")
NARROW = L(4, 146_940_000, 146_340_000, "100.0", icom_mode="FM-N")
SIMPLEX = L(5, 146_520_000, 146_520_000)


def lv(i, confirmed=True, silent=0):
    return Liveness(i, 1, 1 if confirmed else 0, 1 if confirmed else 0, silent, 1 if confirmed else 0, None)


class ExportTest(unittest.TestCase):
    def test_rows_in_chirps_formats(self):
        got = rows([FM, DCS, NARROW, SIMPLEX])
        self.assertEqual(got[0], ["1", "KX0AAA", "145.270000", "-", "0.600000", "Tone", "107.2", "023", "FM",
                                  "Sample City Peak North, Oregon"])
        self.assertEqual(got[1][1:8], ["Testville", "444.500000", "+", "5.000000", "DTCS", "88.5", "023"])
        self.assertEqual((got[2][5], got[2][6], got[2][8]), ("Tone", "100.0", "NFM"))
        self.assertEqual(got[3][2:6], ["146.520000", "", "0.000000", ""])
        self.assertTrue(all(len(r) == len(HEADER) for r in got))

    def test_a_tone_listed_in_no_form_a_radio_sends_goes_in_as_none(self):
        for text in ("100", "D099"):
            self.assertEqual(rows([L(6, 147_000_000, 147_600_000, text)])[0][5:8], ["", "88.5", "023"], text)

    def test_only_confirmed_fm_and_not_flagged(self):
        live = {1: lv(1), 2: lv(2, confirmed=False), 3: lv(3), 4: Liveness(4, 3, 0, 0, 3, 0, None), 5: lv(5)}
        self.assertEqual([x.id for x in chosen_listings([FM, DCS, DV, NARROW, SIMPLEX], live)], [1, 5])

    def test_export_end_to_end_from_the_databases(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_route(list(test_listings.write_route(Path(tmp))), Path(tmp) / "listings.sqlite")
            log = ObservationLog(Path(tmp) / "obs.sqlite")
            log.start_session(min_silent_dwell_s=0)     # a new log
            log.record_confirmation(1, "cw", "KX0AAA", "collect", Stamp(45.1, -122.2, 1.0, "2026-12-13T20:00:00Z"))
            log.close()
            out = Path(tmp) / "radio" / "repeaters.csv"
            self.assertEqual(export(out, Path(tmp) / "listings.sqlite", Path(tmp) / "obs.sqlite"), 1)
            with out.open(newline="") as f:
                written = list(csv.reader(f))
        self.assertEqual(written[0], HEADER)
        self.assertEqual(written[1][1:3], ["KX0AAA", "146.940000"])


if __name__ == "__main__":
    unittest.main()
