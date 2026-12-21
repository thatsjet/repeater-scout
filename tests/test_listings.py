"""Tests for scout/listings.py. Runs with `python3 -m unittest` or pytest.

Every record here is made up. No RepeaterBook data lives in this repo.
"""

from __future__ import annotations

import contextlib
import csv
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import geo, listings, routes  # noqa: E402
from scout.listings import ImportRefused, import_route  # noqa: E402

CSV_HEADER = ["Output Freq", "Input Freq", "Offset", "Uplink Tone", "Downlink Tone", "Call",
              "Location", "County", "State", "Modes", "Digital Access"]
GROUP_HEADER = ["Group No", "Group Name", "Name", "Sub Name", "Repeater Call Sign", "Gateway Call Sign",
                "Frequency", "Dup", "Offset", "Mode", "TONE", "Repeater Tone", "RPT1USE", "Position",
                "Latitude", "Longitude", "UTC Offset"]
MEMORY_HEADER = ["CH No", "Frequency", "Dup", "Offset", "TS", "Mode", "Name", "SKIP", "TONE"]

# out, in, uplink tone, downlink tone, call, location, county, state, modes,
# then the group list's callsign, mode, position kind, latitude, longitude.
ROUTE = [
    ("146.940000", "146.34000", "100.0", "100.0", "KX0AAA", "Testville", "Alpha", "Oregon", "FM ",
     "KX0AAA", "FM", "Exact", "45.100000", "-122.200000"),
    ("444.500000", "449.50000", "D023", "D023", "KX0AAA", "Testville Peak", "Alpha", "Oregon",
     "FM AllStar EchoLink ", "KX0AAA2", "FM", "Approximate", "45.200000", "-122.300000"),
    ("147.200000", "147.80000", "CSQ", "", "", "Nowhere", "Beta", "Nevada", "FM ",
     "NOCALL", "FM-N", "Exact", "39.000000", "-117.000000"),
    ("145.290000", "144.69000", "123.0", "88.5", "KX0BBB", "Sample City", "Gamma", "Arizona", "FM Fusion ",
     "KX0BBB", "FM", "Exact", "34.000000", "-112.000000"),
    ("440.100000", "445.10000", "", "", "KX0CCC", "Dstar Hill", "Gamma", "Arizona", "DSTAR ",
     "KX0CCC B", "DV", "Exact", "34.500000", "-112.500000"),
    ("52.810000", "51.11000", "", "", "KX0DDD", "Six Ridge", "Gamma", "Arizona", "FM ",
     "KX0DDD", "FM", "Exact", "34.600000", "-112.600000"),
    ("444.500000", "449.50000", "131.8", "203.5", "KX0EEE", "Twin Town", "Delta", "Nevada", "FM ",
     "KX0EEE", "FM", "Exact", "36.330000", "-114.970000"),
    ("444.500000", "449.50000", "", "", "KX0EEE", "Twin Town", "Delta", "Nevada", "FM ",
     "KX0EEE2", "FM", "Exact", "36.320000", "-115.570000"),
    ("442.000000", "447.00000", "CC1", "", "KX0GGG", "Dmr Butte", "Delta", "Nevada", "DMR ",
     "KX0GGG", "FM", "Approximate", "37.000000", "-116.000000"),
]
EVERY_ROW = len(ROUTE)   # every band and mode loads: the export is the operator's choice


def write_route(folder: Path, route=ROUTE, name="route") -> tuple[Path, Path]:
    """The route as RepeaterBook's two exports, in folder: the CSV and the Icom group list."""
    csv_path, group_path = folder / f"{name}.csv", folder / f"{name}_groups.csv"
    with csv_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in route:
            w.writerow([r[0], r[1], "+" if float(r[1]) > float(r[0]) else "-", *r[2:9], ""])
    with group_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(GROUP_HEADER)
        for r in route:
            gateway = r[9][:-1] + "G" if r[10] == "DV" else ""   # "KX0CCC B" -> "KX0CCC G"
            w.writerow(["01", "Repeaters", r[5], r[7], r[9], gateway, r[0], "DUP+", "0.600000", r[10],
                        "TONE", f"{r[2]}Hz", "YES", r[11], r[12], r[13], "--:--"])
    return csv_path, group_path


class ListingsImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "data" / "listings.sqlite"

    def rows(self, **match):
        """Listings in the database, oldest first, that equal every column=value given."""
        con = sqlite3.connect(self.db)
        con.row_factory = sqlite3.Row
        try:
            everything = [dict(r) for r in con.execute("SELECT * FROM listings ORDER BY id")]
        finally:
            con.close()
        return [r for r in everything if all(r[k] == v for k, v in match.items())]

    def test_imports_listings_with_position_tones_and_callsign(self):
        report = import_route(list(write_route(self.dir)), self.db)
        self.assertEqual((report.imported, report.new, report.total), (EVERY_ROW,) * 3)
        self.assertEqual(list(report.by_band.items()), [("6 m", 1), ("2 m", 3), ("70 cm", 5)])
        bbb, = self.rows(callsign="KX0BBB")
        self.assertEqual((bbb["output_hz"], bbb["input_hz"]), (145_290_000, 144_690_000))
        self.assertEqual((bbb["tone_up"], bbb["tone_down"]), ("123.0", "88.5"))
        self.assertEqual((bbb["latitude"], bbb["longitude"], bbb["position_exact"]), (34.0, -112.0, 1))
        self.assertEqual((bbb["icom_mode"], bbb["modes"], bbb["state"]), ("FM", "FM Fusion", "Arizona"))
        dcs, = self.rows(location="Testville Peak")
        self.assertEqual((dcs["callsign"], dcs["tone_up"], dcs["position_exact"]), ("KX0AAA", "D023", 0))
        nocall, = self.rows(callsign=None)
        self.assertEqual((nocall["tone_up"], nocall["tone_down"], nocall["icom_mode"]), (None, None, "FM-N"))

    def test_keeps_every_band_and_mode_the_operator_exported(self):
        import_route(list(write_route(self.dir)), self.db)
        dstar, = self.rows(callsign="KX0CCC")
        self.assertEqual((dstar["icom_mode"], dstar["modes"], dstar["output_hz"]), ("DV", "DSTAR", 440_100_000))
        self.assertEqual((dstar["dstar_repeater"], dstar["dstar_gateway"]), ("KX0CCC B", "KX0CCC G"))
        self.assertEqual({(r["dstar_repeater"], r["dstar_gateway"]) for r in self.rows(icom_mode="FM")},
                         {(None, None)})
        six, = self.rows(callsign="KX0DDD")
        self.assertEqual(six["output_hz"], 52_810_000)
        dmr, = self.rows(callsign="KX0GGG")
        self.assertEqual((dmr["modes"], dmr["tone_up"], dmr["tone_down"]), ("DMR", "CC1", None))

    def test_files_can_come_in_either_order(self):
        csv_path, group_path = write_route(self.dir)
        self.assertEqual(import_route([group_path, csv_path], self.db).imported, EVERY_ROW)

    def test_two_sites_sharing_frequency_and_callsign_are_two_listings(self):
        import_route(list(write_route(self.dir)), self.db)
        self.assertEqual(len(self.rows(callsign="KX0EEE")), 2)

    def test_reimport_updates_in_place_and_keeps_ids(self):
        import_route(list(write_route(self.dir)), self.db)
        ids = {(r["callsign"], r["location"], r["latitude"]): r["id"] for r in self.rows()}
        changed = [r[:2] + ("127.3",) + r[3:] if r[4] == "KX0BBB" else r for r in ROUTE]
        report = import_route(list(write_route(self.dir, changed)), self.db)
        self.assertEqual((report.new, report.total), (0, EVERY_ROW))
        self.assertEqual({(r["callsign"], r["location"], r["latitude"]): r["id"] for r in self.rows()}, ids)
        self.assertEqual(self.rows(callsign="KX0BBB")[0]["tone_up"], "127.3")

    def test_a_second_route_adds_to_the_first(self):
        import_route(list(write_route(self.dir)), self.db)
        other = [("146.520000", "147.12000", "77.0", "77.0", "KX0FFF", "Far Away", "Zeta", "Utah", "FM ",
                  "KX0FFF", "FM", "Exact", "40.000000", "-111.000000")]
        report = import_route(list(write_route(self.dir, ROUTE[:2] + other, "second")), self.db)
        self.assertEqual((report.imported, report.new, report.total), (3, 1, EVERY_ROW + 1))

    def test_mismatched_row_is_refused_and_nothing_is_written(self):
        for bad in (("146.950000",) + ROUTE[3][1:],                   # frequency differs
                    ROUTE[3][:9] + ("KX0BBC",) + ROUTE[3][10:]):      # callsign differs
            csv_path, group_path = write_route(self.dir, ROUTE)
            _, bad_groups = write_route(self.dir, ROUTE[:3] + [bad] + ROUTE[4:], "bad")
            with self.assertRaisesRegex(ImportRefused, "Line 5 doesn't match"):
                import_route([csv_path, bad_groups], self.db)
            self.assertFalse(self.db.exists())

    def test_csv_alone_is_refused_for_lacking_position(self):
        csv_path, _ = write_route(self.dir)
        with self.assertRaisesRegex(ImportRefused, "Group List.*position"):
            import_route([csv_path], self.db)

    def test_group_list_alone_is_refused(self):
        _, group_path = write_route(self.dir)
        with self.assertRaisesRegex(ImportRefused, "Missing the CSV export"):
            import_route([group_path], self.db)

    def test_other_export_formats_are_refused(self):
        memory = self.dir / "radio-memory.csv"
        memory.write_text(",".join(MEMORY_HEADER) + "\n01,146.940000,DUP-,0.6,5k,FM,KX0AAA,OFF,OFF\n")
        csv_path, _ = write_route(self.dir)
        with self.assertRaisesRegex(ImportRefused, "radio-memory.csv isn't a RepeaterBook CSV export"):
            import_route([csv_path, memory], self.db)

    def test_row_counts_must_agree(self):
        csv_path, _ = write_route(self.dir)
        _, short_groups = write_route(self.dir, ROUTE[:-1], "short")
        with self.assertRaisesRegex(ImportRefused, "has 9 repeaters but short_groups.csv has 8"):
            import_route([csv_path, short_groups], self.db)

    def test_command_line_reports_the_import_and_credits_repeaterbook(self):
        csv_path, group_path = write_route(self.dir)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = listings.main(["import", str(csv_path), str(group_path), "--db", str(self.db),
                                  "--routes", str(self.dir / "no-routes")])
        self.assertEqual(code, 0)
        self.assertIn("Imported 9 listings (9 new, 0 already there).", out.getvalue())
        self.assertIn("now holds 9: 1 on 6 m, 3 on 2 m, 5 on 70 cm.", out.getvalue())
        self.assertIn("Data courtesy of RepeaterBook.com.", out.getvalue())
        self.assertIn("No saved route to check this import against.", out.getvalue())

    def test_command_line_checks_the_import_against_each_saved_route(self):
        # A route the import covers, and one a Route Search on other roads would miss
        near = tuple(geo.destination(45.0, -122.2, 0, km * 1000) for km in range(31))
        far = tuple(geo.destination(42.0, -100.0, 90, km * 1000) for km in range(101))
        routes.save(routes.Route("covered", (near,), ()), self.db.parent / "routes")
        routes.save(routes.Route("elsewhere", (far,), ()), self.db.parent / "routes")
        csv_path, group_path = write_route(self.dir)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = listings.main(["import", str(csv_path), str(group_path), "--db", str(self.db),
                                  "--routes", str(self.db.parent / "routes")])
        self.assertEqual(code, 0)
        self.assertIn("Route covered: a repeater is within 25 km (16 mi) of the road along 30 of its 30 km (100%).",
                      out.getvalue())
        self.assertIn("Route elsewhere: a repeater is within 25 km (16 mi) of the road along 0 of its 100 km (0%).",
                      out.getvalue())
        self.assertIn("    km 0 to 100 (100 km), from 42.000,-100.000 to ", out.getvalue())
        self.assertNotIn("No saved route", out.getvalue())

    def test_a_broken_route_file_doesnt_undo_the_import(self):
        broken = self.dir / "routes"
        broken.mkdir()
        (broken / "half.geojson").write_text('{"type": "Feature", "geometry"')
        csv_path, group_path = write_route(self.dir)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = listings.main(["import", str(csv_path), str(group_path), "--db", str(self.db),
                                  "--routes", str(broken)])
        self.assertEqual(code, 0)
        self.assertIn("Imported 9 listings", out.getvalue())
        self.assertIn("couldn't be checked against your routes", err.getvalue())
        self.assertIn("half.geojson isn't a saved route", err.getvalue())
        self.assertEqual(len(listings.load(self.db)), 9)

    def test_routes_are_read_from_the_ignored_data_folder_by_default(self):
        self.assertEqual(routes.DEFAULT_DIR.relative_to(ROOT).parts[:2], ("data", "routes"))

    def test_command_line_refusal_exits_1_with_the_reason(self):
        csv_path, _ = write_route(self.dir)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = listings.main(["import", str(csv_path), "--db", str(self.db)])
        self.assertEqual(code, 1)
        self.assertIn("Import refused: Missing the Icom Repeater Group List", err.getvalue())

    def test_a_listed_tone_reads_as_a_radio_sends_it(self):
        self.assertEqual([listings.parse_tone(t) for t in ("107.2", "D023", "254.1", "D754")],
                         [listings.Ctcss(107.2), listings.Dcs("023"), listings.Ctcss(254.1), listings.Dcs("754")])
        for text in (None, "", "100", "1000.5", "88.50", "D099", "D23", "d023", "CC1"):
            self.assertIsNone(listings.parse_tone(text), text)

    def test_default_database_lives_in_the_data_folder(self):
        self.assertEqual(listings.DEFAULT_DB.relative_to(ROOT).parts[0], "data")


if __name__ == "__main__":
    unittest.main()
