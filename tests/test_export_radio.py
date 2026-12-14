"""Tests for scout/export_radio.py (ISC-26). Every record here is made up;
the column headers are the ID-5100 formats' own."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.export_radio import (MEMORY_HEADER, REPEATER_HEADER, chosen_listings, export,  # noqa: E402
                                memory_rows, repeater_rows)
from scout.liveness import Liveness  # noqa: E402
from scout.observations import ObservationLog  # noqa: E402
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
    latitude: float = 45.1
    longitude: float = -122.2
    position_exact: bool = True
    dstar_repeater: str | None = None
    dstar_gateway: str | None = None


FM = L(1, 145_270_000, 144_670_000, "107.2", location="Sample City Peak North")
DCS = L(2, 444_500_000, 449_500_000, "D023")
DV = L(3, 440_100_000, 445_100_000, icom_mode="DV", modes="DSTAR", callsign="KX0CCC",
       dstar_repeater="KX0CCC  B", dstar_gateway="KX0CCC  G")
NARROW = L(4, 146_940_000, 146_340_000, "100.0", icom_mode="FM-N")
DMR = L(5, 443_000_000, 448_000_000, modes="DMR")
TWIN = L(6, 147_000_000, 147_600_000, "88.5")      # same callsign as FM


def lv(i, confirmed=True, silent=0):
    return Liveness(i, 1, 1 if confirmed else 0, 1 if confirmed else 0, silent, 1 if confirmed else 0, None)


class ExportTest(unittest.TestCase):
    def test_memory_rows(self):
        rows = memory_rows([FM, DCS, DV, NARROW])
        self.assertEqual(rows[0], ["01", "145.270000", "DUP-", "0.6", "5k", "FM", "KX0AAA Sample Ci", "OFF", "TONE",
                                   "107.2Hz", "107.2Hz", "023", "Both N", "OFF", "0", "CQCQCQ", "", ""])
        self.assertEqual(rows[1][2:12], ["DUP+", "5", "25kHz", "FM", "KX0AAA Testville", "OFF", "DTCS(T)",
                                         "88.5Hz", "88.5Hz", "023"])
        self.assertEqual((rows[2][5], rows[2][8], rows[2][13], rows[2][16], rows[2][17]),
                         ("DV", "OFF", "DSQL", "KX0CCC  B", "KX0CCC  G"))
        self.assertEqual(rows[3][5], "FM-N")
        self.assertTrue(all(len(r) == len(MEMORY_HEADER) for r in rows))

    def test_repeater_rows_carry_positions_and_unique_calls(self):
        rows = repeater_rows([FM, TWIN, DV])
        self.assertEqual(rows[0], ["01", "Repeater Scout", "Sample City Peak", "Oregon", "KX0AAA", "", "145.270000",
                                   "DUP-", "0.600000", "FM", "TONE", "107.2Hz", "YES", "Exact", "45.100000",
                                   "-122.200000", "--:--"])
        self.assertEqual(rows[1][4], "KX0AAA2")
        self.assertEqual((rows[2][4], rows[2][5], rows[2][9]), ("KX0CCC  B", "KX0CCC  G", "DV"))
        self.assertTrue(all(len(r) == len(REPEATER_HEADER) for r in rows))

    def test_only_confirmed_usable_and_not_flagged(self):
        live = {1: lv(1), 2: lv(2, confirmed=False), 3: lv(3), 4: Liveness(4, 3, 0, 0, 3, 0, None), 5: lv(5)}
        self.assertEqual([x.id for x in chosen_listings([FM, DCS, DV, NARROW, DMR], live)], [1, 3])

    def test_export_end_to_end_from_the_databases(self):
        with tempfile.TemporaryDirectory() as tmp:
            importer = test_listings.ListingsImportTest("test_files_can_come_in_either_order")
            importer.setUp()
            from scout.listings import import_route
            import_route(list(importer.write_route(test_listings.ROUTE)), Path(tmp) / "listings.sqlite")
            log = ObservationLog(Path(tmp) / "obs.sqlite")
            log.start_session()
            stamp = {"lat": 45.1, "lon": -122.2, "fix_age_s": 1.0, "fix_time": "2026-12-13T20:00:00Z"}
            log.record_confirmation(1, "cw", "KX0AAA", "sdr", "collect", stamp)
            log.close()
            n = export(Path(tmp) / "sd", Path(tmp) / "listings.sqlite", Path(tmp) / "obs.sqlite")
            self.assertEqual(n, 1)
            with (Path(tmp) / "sd" / "scout-memory.csv").open(newline="") as f:
                memory = list(csv.reader(f))
            self.assertEqual(memory[0], MEMORY_HEADER)
            self.assertEqual(memory[1][1], "146.940000")
            importer.doCleanups()


if __name__ == "__main__":
    unittest.main()
