"""Tests for tools/rb_pull.py. Runs with `python3 -m unittest` or pytest.

Every record here is made up. No RepeaterBook data lives in this repo.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import rb_pull  # noqa: E402

TOKEN = "rbuapp_test_token_do_not_log"
CONTACT = "tester@example.com"


def rec(**over) -> dict:
    base = {
        "State ID": "41", "Rptr ID": "1", "Frequency": "147.25000",
        "Input Freq": "147.85000", "PL": "136.5", "TSQ": "136.5",
        "Nearest City": "Grants Pass", "Landmark": "", "County": "Josephine",
        "State": "Oregon", "Country": "United States", "Lat": "42.4390",
        "Long": "-123.3284", "Precise": 0, "Callsign": "n0call", "Use": "OPEN",
        "Operational Status": "On-air", "FM Analog": "Yes",
        "FM Bandwidth": "25 kHz", "Last Update": "2026-01-01",
    }
    base.update(over)
    return base


class NormalizeTests(unittest.TestCase):
    def setUp(self):
        self.result = rb_pull.RegionResult(region="OR")

    def test_two_meter_listing(self):
        row = rb_pull.normalize(rec(), "OR", self.result)
        self.assertEqual(row["band"], "2m")
        self.assertEqual(row["offset_mhz"], 0.6)
        self.assertEqual(row["uplink_ctcss_hz"], 136.5)
        self.assertEqual(row["callsign"], "N0CALL")
        self.assertEqual(row["listing_key"], "rb:41:1")
        self.assertEqual(json.loads(row["raw_json"])["Rptr ID"], "1")

    def test_seventy_cm_negative_offset(self):
        row = rb_pull.normalize(rec(Frequency="444.100", **{"Input Freq": "449.100"}),
                                "OR", self.result)
        self.assertEqual(row["band"], "70cm")
        self.assertEqual(row["offset_mhz"], 5.0)

    def test_skips(self):
        self.assertIsNone(rb_pull.normalize(rec(Frequency="223.940"), "OR", self.result))
        self.assertIsNone(rb_pull.normalize(rec(Frequency="53.050"), "OR", self.result))
        self.assertIsNone(rb_pull.normalize(rec(**{"FM Analog": "No"}), "OR", self.result))
        self.assertIsNone(rb_pull.normalize(rec(Frequency="n/a"), "OR", self.result))
        self.assertEqual(self.result.skipped,
                         {"out_of_band": 2, "not_analog": 1, "unparseable": 1})
        self.assertEqual(self.result.kept, {"2m": 0, "70cm": 0})

    def test_dcs_and_carrier_squelch_keep_raw_text_only(self):
        row = rb_pull.normalize(rec(PL="D023", TSQ="CSQ"), "OR", self.result)
        self.assertEqual(row["uplink_tone_raw"], "D023")
        self.assertIsNone(row["uplink_ctcss_hz"])
        self.assertEqual(row["downlink_tone_raw"], "CSQ")
        self.assertIsNone(row["downlink_ctcss_hz"])

    def test_missing_or_zero_position(self):
        a = rb_pull.normalize(rec(Lat="", Long=""), "OR", self.result)
        b = rb_pull.normalize(rec(Lat="0", Long="0"), "OR", self.result)
        self.assertIsNone(a["lat"])
        self.assertIsNone(b["lon"])
        self.assertEqual(self.result.no_position, 2)

    def test_schema_error_names_the_keys_it_saw(self):
        with self.assertRaises(rb_pull.SchemaError) as ctx:
            rb_pull.check_schema([{"freq_out": "147.0", "call": "N0CALL"}])
        self.assertIn("call, freq_out", str(ctx.exception))


class ConfigTests(unittest.TestCase):
    def test_regions(self):
        self.assertEqual(rb_pull.resolve_regions(["or", "CA", "OR"], ["AB1"]),
                         [("OR", "41"), ("CA", "06"), ("state_id AB1", "AB1")])
        with self.assertRaises(rb_pull.PullError):
            rb_pull.resolve_regions(["XX"], [])
        with self.assertRaises(rb_pull.PullError):
            rb_pull.resolve_regions([], ["1; DROP"])
        with self.assertRaises(rb_pull.PullError):
            rb_pull.resolve_regions([], [])

    def test_token_only_goes_to_repeaterbook_or_localhost(self):
        rb_pull.check_base_url(rb_pull.API_URL)
        rb_pull.check_base_url("http://127.0.0.1:8080/api/export.php")
        for bad in ("http://www.repeaterbook.com/api/export.php",
                    "https://repeaterbook.com.evil.example/api",
                    "https://example.com/api"):
            with self.assertRaises(rb_pull.PullError):
                rb_pull.check_base_url(bad)

    def test_user_agent_needs_a_plain_email(self):
        self.assertIn(CONTACT, rb_pull.user_agent(CONTACT))
        for bad in ("", "not-an-email", "a@b.co\r\nX-Evil: 1"):
            with self.assertRaises(rb_pull.PullError):
                rb_pull.user_agent(bad)

    def test_gitignore_keeps_data_and_secrets_out(self):
        ignored = (ROOT / ".gitignore").read_text().split()
        self.assertIn("data/", ignored)
        self.assertIn("exports/", ignored)
        self.assertIn(".env", ignored)

    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "needs a git checkout")
    def test_recordings_are_ignored_wherever_they_are_saved(self):
        paths = ["data/recordings/146.940-cw-id.wav", "tests/fixtures/clip.wav", "capture.cu8",
                 "tools/notes/kx0aaa.iq", "voice.flac", "id.mp3", "id.ogg", "capture.cs8"]
        done = subprocess.run(["git", "check-ignore", "--no-index", *paths], cwd=ROOT,
                              capture_output=True, text=True)
        self.assertEqual(sorted(done.stdout.split()), sorted(paths))

    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "needs a git checkout")
    def test_routes_are_ignored_wherever_they_are_saved(self):
        paths = ["data/routes/or-az.geojson", "exports/OR-AZ.kmz", "OR-AZ.kml", "docs/trip.gpx",
                 "tests/fixtures/route.KML", "Garmin/TRACK.GPX"]
        done = subprocess.run(["git", "-c", "core.ignorecase=false", "check-ignore", "--no-index", *paths],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(sorted(done.stdout.split()), sorted(paths))


class StubRepeaterBook:
    """Local HTTP server that answers with a scripted list of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                # Header names are case-insensitive; urllib sends X-rb-app-token.
                stub.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                status, headers, body = stub.responses.pop(0) if stub.responses else (500, {}, b"")
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/export.php"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def ok(records):
    return (200, {"Content-Type": "application/json"},
            json.dumps({"count": len(records), "results": records}).encode())


class PullTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "listings.sqlite"
        self.sleeps = []
        env = {"REPEATERBOOK_TOKEN": TOKEN, "REPEATERBOOK_CONTACT": CONTACT}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_main(self, stub, *regions):
        out, err = io.StringIO(), io.StringIO()
        args = [a for r in regions for a in ("--region", r)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rb_pull.main(args + ["--db", str(self.db), "--base-url", stub.url],
                                sleep=self.sleeps.append)
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def rows(self, sql="SELECT COUNT(*) FROM listings"):
        with contextlib.closing(sqlite3.connect(self.db)) as conn:
            return conn.execute(sql).fetchall()

    def test_pull_two_regions_then_upsert(self):
        oregon = [rec(), rec(**{"Rptr ID": "2", "Frequency": "444.100", "Input Freq": "449.100"}),
                  rec(**{"Rptr ID": "3", "Frequency": "223.940"})]
        california = [rec(**{"State ID": "06", "Rptr ID": "9", "State": "California"})]
        responses = [ok(oregon), ok(california), ok(oregon), ok(california)]
        with StubRepeaterBook(responses) as stub:
            code, out, _ = self.run_main(stub, "OR", "CA")
            self.assertEqual(code, 0)
            self.assertIn("OR: 3 returned, kept 1 on 2 m and 1 on 70 cm; skipped 1 out of band", out)
            self.assertIn("Data courtesy of RepeaterBook.com.", out)
            self.assertEqual(self.rows(), [(3,)])

            code, _, _ = self.run_main(stub, "OR", "CA")
            self.assertEqual(code, 0)
            self.assertEqual(self.rows(), [(3,)])
            self.assertEqual(self.rows("SELECT COUNT(*) FROM pulls"), [(4,)])

        path, headers = stub.requests[0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        self.assertEqual(query, {"state_id": ["41"], "mode": ["analog"]})
        self.assertEqual(headers["x-rb-app-token"], TOKEN)
        self.assertIn(CONTACT, headers["user-agent"])
        self.assertEqual(self.sleeps, [5.0, 5.0])

    def test_repull_deletes_listings_repeaterbook_dropped(self):
        before = [rec(), rec(**{"Rptr ID": "2", "Frequency": "146.940", "Input Freq": "146.340"})]
        after = [rec()]
        with StubRepeaterBook([ok(before), ok(after), ok([])]) as stub:
            self.run_main(stub, "OR")
            self.assertEqual(self.rows(), [(2,)])
            self.run_main(stub, "OR")
            self.assertEqual(self.rows("SELECT listing_key FROM listings"), [("rb:41:1",)])
            self.run_main(stub, "OR")  # empty response: warn, prune nothing
            self.assertEqual(self.rows(), [(1,)])

    def test_rate_limit_waits_as_asked_then_retries(self):
        with StubRepeaterBook([(429, {"Retry-After": "7"}, b""), ok([rec()])]) as stub:
            code, _, _ = self.run_main(stub, "OR")
        self.assertEqual(code, 0)
        self.assertEqual(self.sleeps, [7.0])
        self.assertEqual(len(stub.requests), 2)

    def test_auth_error_stops_without_retry(self):
        body = json.dumps({"code": "auth_invalid", "message": "bad token"}).encode()
        with StubRepeaterBook([(401, {}, body), ok([rec()])]) as stub:
            code, _, err = self.run_main(stub, "OR", "CA")
        self.assertEqual(code, 1)
        self.assertEqual(len(stub.requests), 1)
        self.assertIn("auth_invalid", err)
        self.assertIn("REPEATERBOOK_TOKEN", err)

    def test_redirect_is_not_followed(self):
        with StubRepeaterBook([(302, {"Location": "/elsewhere"}, b""), ok([rec()])]) as stub:
            code, _, err = self.run_main(stub, "OR")
        self.assertEqual(code, 1)
        self.assertEqual(len(stub.requests), 1)
        self.assertIn("redirect", err)

    def test_zero_listings_warns(self):
        with StubRepeaterBook([ok([])]) as stub:
            code, _, err = self.run_main(stub, "OR")
        self.assertEqual(code, 0)
        self.assertIn("0 listings", err)


if __name__ == "__main__":
    unittest.main()
