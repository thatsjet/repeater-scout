"""Tests for the phone view: scout/phoneview/.

Every repeater here is made up: invented places, KX0 callsigns, and
frequencies picked for the test. No RepeaterBook data lives in this repo.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import config as config_module  # noqa: E402
from scout import geo  # noqa: E402
from scout.core import Output  # noqa: E402
from scout.phoneview import attach  # noqa: E402
from scout.pairing import Phones  # noqa: E402
from scout.phoneview.server import STATIC_ROOT, PhoneViewServer, state_json  # noqa: E402
from scout.state import Calling, Mode, NearbySite, Position, ScoutState, Target, Tune  # noqa: E402

THIS_YEAR = date.today().year


def target(listing_id, out_mhz, offset_mhz, tone, name, miles, last_heard, mode="FM"):
    lat, lon = geo.destination(42.40, -123.35, 0.0, (miles or 0) * geo.METRES_PER_MILE)
    return Target(
        listing_id=listing_id, output_hz=round(out_mhz * 1e6), input_hz=round((out_mhz + offset_mhz) * 1e6),
        mode=mode, tone=tone, name=name, lat=lat, lon=lon,
        distance_m=None if miles is None else miles * geo.METRES_PER_MILE, last_heard=last_heard,
        callsign=f"KX0T{listing_id}")


TARGETS = (
    target(11, 147.250, 0.6, "136.5", "Testville", 12, date(THIS_YEAR, 1, 2).isoformat()),
    target(12, 146.840, -0.6, "100.0", "Sample City", 31, date(THIS_YEAR - 1, 11, 28).isoformat()),
    target(13, 443.775, 5.0, "D023", "Example Peak", 48, None),
    target(14, 147.000, 0.6, "136.5", "Nowhere Junction", 63, date(THIS_YEAR, 3, 4).isoformat()),
    target(15, 145.310, -0.6, "88.5", "Far Butte", 70, date(THIS_YEAR, 3, 4).isoformat()),
)
HERE = Position(lat=42.40, lon=-123.35, track_deg=2.0)


def proposing(proposal=TARGETS[0], fix_age_s=2.0) -> ScoutState:
    return ScoutState(Mode.FULL, fix_age_s, proposal=proposal, targets_ahead=TARGETS, position=HERE)


def tuned(waiting=None, tone="none", **more) -> ScoutState:
    """proposing(), with its proposal picked on the phone: waiting for the band, or tuned."""
    return replace(proposing(), tune=Tune(TARGETS[0], waiting, tone), **more)


CALLING = (Calling(146_520_000), Calling(446_000_000))


def called(waiting=None) -> ScoutState:
    """proposing(), with the 2 m calling frequency picked on the phone."""
    return replace(proposing(), calling=CALLING, tune=Tune(CALLING[0], waiting, "none"))


def site(listing_id, mhz, miles_north, bearing, km, heard) -> NearbySite:
    """A listing in range: miles_north of HERE, then km off along bearing."""
    lat, lon = geo.destination(*geo.destination(42.40, -123.35, 0.0, miles_north * geo.METRES_PER_MILE),
                               bearing, km * 1000)
    return NearbySite(listing_id, lat, lon, round(mhz * 1e6), f"Site {listing_id}",
                      input_hz=round((mhz + (0.6 if mhz < 200 else 5.0)) * 1e6), tone="100.0",
                      callsign=f"KX0S{listing_id}", heard_now=heard)


NEARBY = (replace(site(21, 145.430, 25, 90, 20, True), times_heard=7), site(22, 442.100, 40, 270, 25, False),
          NearbySite(11, TARGETS[0].lat, TARGETS[0].lon, TARGETS[0].output_hz, "Testville", last_heard="2026-11-28"))


def no_position(fix_age_s=45.0) -> ScoutState:
    unplaced = tuple(replace(t, distance_m=None) for t in TARGETS[:3])
    return ScoutState(Mode.FULL, fix_age_s, targets_ahead=unplaced)


class ApiJsonTest(unittest.TestCase):
    def test_a_proposal(self):
        got = state_json(proposing())
        self.assertFalse(got["no_position"])
        self.assertEqual(got["fix_age_s"], 2.0)
        self.assertEqual(got["position"], {"lat": 42.40, "lon": -123.35, "track_deg": 2.0})
        self.assertEqual([t["listing_id"] for t in got["targets"]], [11, 12, 13, 14])  # nearest four
        first, second, third = got["targets"][:3]
        self.assertEqual(first, {
            "listing_id": 11, "output_hz": 147_250_000, "offset": "+", "mode": "FM", "tone": "136.5",
            "name": "Testville", "callsign": "KX0T11", "lat": TARGETS[0].lat, "lon": TARGETS[0].lon,
            "distance_m": 19312, "bearing_deg": 0, "last_heard": f"{THIS_YEAR}-01-02", "proposed": True})
        self.assertEqual((second["offset"], second["proposed"]), ("−", False))
        self.assertEqual((third["tone"], third["last_heard"]), ("D023", None))

    def test_a_proposal_beyond_the_nearest_four_is_still_listed(self):
        got = state_json(proposing(proposal=TARGETS[4]))
        self.assertEqual([(t["listing_id"], t["proposed"]) for t in got["targets"]],
                         [(11, False), (12, False), (13, False), (15, True)])

    def test_no_position(self):
        got = state_json(no_position())
        self.assertEqual((got["no_position"], got["position"], got["fix_age_s"]), (True, None, 45.0))
        self.assertEqual([t["distance_m"] for t in got["targets"]], [None, None, None])
        self.assertFalse(any(t["proposed"] for t in got["targets"]))

    def test_nearby_listings_for_the_map(self):
        got = state_json(replace(proposing(), nearby=NEARBY))["nearby"]
        self.assertEqual([(s["listing_id"], s["output_hz"], s["heard"]) for s in got],
                         [(21, 145_430_000, True), (22, 442_100_000, False), (11, 147_250_000, True)])
        self.assertEqual({k: got[0][k] for k in ("offset", "tone", "mode", "callsign", "last_heard", "heard_now",
                                                 "times_heard", "distance_m", "bearing_deg")},
                         {"offset": "+", "tone": "100.0", "mode": "FM", "callsign": "KX0S21", "last_heard": None,
                          "heard_now": True, "times_heard": 7,
                          "distance_m": 44930, "bearing_deg": 26})   # 25 mi north, then 20 km east
        self.assertEqual(state_json(replace(no_position(), nearby=NEARBY))["nearby"], [])

    def test_a_bench_position_says_so(self):
        bench = replace(proposing(fix_age_s=0.0), bench=True)
        got = state_json(bench)
        self.assertEqual((got["bench"], got["no_position"]), (True, False))
        self.assertFalse(state_json(proposing())["bench"])

    def test_a_fix_older_than_30_s_is_no_position_even_with_a_position(self):
        """A stale fix shows as no position, never as a stale marker."""
        fresh, stale = state_json(proposing(fix_age_s=30.0)), state_json(proposing(fix_age_s=30.1))
        self.assertFalse(fresh["no_position"])
        self.assertIsNotNone(fresh["position"])
        self.assertTrue(stale["no_position"])
        self.assertIsNone(stale["position"])
        self.assertEqual({t["distance_m"] for t in stale["targets"]}, {None})

    def test_no_fix_since_start(self):
        got = state_json(no_position(fix_age_s=None))
        self.assertEqual((got["no_position"], got["fix_age_s"]), (True, None))

    def test_the_state_says_where_the_last_tune_is(self):
        got = state_json(tuned(tone="unconfirmed"))
        self.assertEqual((got["radio"], got["tune"]), ("full", {"listing_id": 11, "calling_hz": None, "state": "tuned",
                                                                "reason": None, "tone": "unconfirmed"}))
        self.assertIsNone(state_json(proposing())["tune"])

    def test_calling_frequencies(self):
        self.assertEqual(state_json(replace(proposing(), calling=CALLING))["calling_hz"], [146_520_000, 446_000_000])
        got = state_json(called("transmitting"))
        self.assertEqual(got["tune"], {"listing_id": None, "calling_hz": 146_520_000, "state": "waiting",
                                       "reason": "transmitting", "tone": "none"})
        self.assertEqual([t["listing_id"] for t in got["targets"] if t["proposed"]], [11])   # the proposal stays put


class Served:
    """A PhoneViewServer on an ephemeral port, serving whatever state holds. With no
    phones given, it has a folder of its own with none paired."""

    def __init__(self, map_path: Path, **more):
        self.state = proposing()
        more.setdefault("phones", Phones(map_path.parent / "phones"))
        self.server = PhoneViewServer(lambda: self.state, "127.0.0.1", 0, map_path=map_path, **more)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def connect(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)

    def request(self, method, path, headers=None, body=None):
        conn = self.connect()
        try:
            conn.request(method, path, body=body, headers=headers or {})
            res = conn.getresponse()
            return res.status, {k.lower(): v for k, v in res.getheaders()}, res.read()
        finally:
            conn.close()

    def close(self):
        self.server.stop()


MAP_BYTES = bytes(i % 251 for i in range(10_000))


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        map_path = Path(cls.tmp.name) / "map.pmtiles"
        map_path.write_bytes(MAP_BYTES)
        cls.served = Served(map_path)
        cls.no_map = Served(Path(cls.tmp.name) / "missing.pmtiles")

    @classmethod
    def tearDownClass(cls):
        cls.served.close()
        cls.no_map.close()
        cls.tmp.cleanup()

    def setUp(self):
        self.served.state = proposing()

    def test_api_state_is_the_current_state(self):
        status, headers, body = self.served.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(json.loads(body), state_json(proposing()))
        self.served.state = no_position()
        self.assertTrue(json.loads(self.served.request("GET", "/api/state")[2])["no_position"])

    def test_only_get_and_head_are_allowed(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TUNE"):
            for path in ("/api/state", "/", "/map.pmtiles"):
                status, headers, body = self.served.request(method, path, body=b'{"tune": 11}')
                self.assertEqual((status, headers.get("allow"), body), (405, "GET, HEAD", b""), (method, path))
        self.assertEqual(self.served.request("HEAD", "/api/state")[0], 200)

    def test_range_requests_on_the_map(self):
        cases = {
            "bytes=100-199": (100, 199),
            "bytes=9990-": (9990, 9999),
            "bytes=-10": (9990, 9999),
            "bytes=5000-99999": (5000, 9999),
        }
        for header, (first, last) in cases.items():
            status, headers, body = self.served.request("GET", "/map.pmtiles", {"Range": header})
            self.assertEqual(status, 206, header)
            self.assertEqual(headers["content-range"], f"bytes {first}-{last}/10000", header)
            self.assertEqual(body, MAP_BYTES[first:last + 1], header)

    def test_the_whole_map_without_a_range(self):
        status, headers, body = self.served.request("GET", "/map.pmtiles")
        self.assertEqual((status, headers["accept-ranges"], body), (200, "bytes", MAP_BYTES))

    def test_a_range_past_the_end_is_refused(self):
        status, headers, _ = self.served.request("GET", "/map.pmtiles", {"Range": "bytes=10000-10010"})
        self.assertEqual((status, headers["content-range"]), (416, "bytes */10000"))

    def test_head_with_a_range_sends_no_body(self):
        status, headers, body = self.served.request("HEAD", "/map.pmtiles", {"Range": "bytes=0-99"})
        self.assertEqual((status, headers["content-length"], body), (206, "100", b""))

    def test_many_ranges_on_one_connection(self):
        """The map reader makes hundreds of range requests; they share a kept-alive connection."""
        conn = self.served.connect()
        try:
            for start in (0, 4000, 8000):
                conn.request("GET", "/map.pmtiles", headers={"Range": f"bytes={start}-{start + 9}"})
                res = conn.getresponse()
                self.assertEqual((res.status, res.read()), (206, MAP_BYTES[start:start + 10]))
        finally:
            conn.close()

    def test_no_map_file_is_404_and_the_page_still_loads(self):
        self.assertEqual(self.no_map.request("HEAD", "/map.pmtiles")[0], 404)
        self.assertEqual(self.no_map.request("GET", "/")[0], 200)

    def test_paths_outside_the_static_folder_are_refused(self):
        for path in ("/../server.py", "/%2e%2e/server.py", "/vendor/../../server.py", "/..%2fserver.py",
                     "/%2e%2e%2f%2e%2e%2fstate.py", "//etc/passwd", "/%00", "/vendor/"):
            status, _, body = self.served.request("GET", path)
            self.assertEqual((status, body), (404, b""), path)

    def test_the_page_and_its_files(self):
        status, headers, body = self.served.request("GET", "/")
        self.assertEqual((status, headers["content-type"]), (200, "text/html; charset=utf-8"))
        self.assertIn(b"<title>Repeater Scout</title>", body)
        # The browser itself refuses any request that would leave the Pi.
        self.assertIn("default-src 'self'", headers["content-security-policy"])
        self.assertNotIn("http", headers["content-security-policy"])
        for path, kind in (("/app.js", "text/javascript"), ("/style.css", "text/css"),
                           ("/logo.svg", "image/svg+xml")):
            status, headers, body = self.served.request("GET", path)
            self.assertEqual((status, headers["content-type"].split(";")[0], headers["cache-control"]),
                             (200, kind, "no-cache"), path)
            self.assertEqual(body, (STATIC_ROOT / path[1:]).read_bytes())

    def test_unchanged_files_revalidate_to_304(self):
        etag = self.served.request("GET", "/app.js")[1]["etag"]
        status, _, body = self.served.request("GET", "/app.js", {"If-None-Match": etag})
        self.assertEqual((status, body), (304, b""))

    def test_every_vendored_file_the_page_names_is_served_and_cached(self):
        named = set()
        for page in ("index.html", "style.css", "app.js"):
            named |= set(re.findall(r"vendor/[\w.@/-]+\.\w+", (STATIC_ROOT / page).read_text()))
        self.assertEqual(len(named), 5)
        # MapLibre fetches its worker from beside itself, with a version query.
        named.add("vendor/maplibre-gl-6.22.0/maplibre-gl-worker.mjs?v=6.22.0")
        for path in named:
            status, headers, body = self.served.request("GET", "/" + path)
            self.assertEqual(status, 200, path)
            self.assertGreater(len(body), 0, path)
            self.assertEqual(headers["cache-control"], "public, max-age=31536000, immutable", path)


class TuneTest(unittest.TestCase):
    """POST /api/pair and POST /api/tune: a phone pairs with a code made
    for it on the Pi, then tunes with its own key. Nothing else is accepted."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.asked = []
        self.phones = Phones(Path(tmp.name) / "phones")
        self.key = self.phones.pair(self.phones.offer("Test phone")).key
        self.served = Served(Path(tmp.name) / "map.pmtiles", phones=self.phones,
                             tuner=lambda listing_id: self.asked.append(listing_id) or (202, "Tuning to 147.250."))
        self.addCleanup(self.served.close)

    def tune(self, key, body=b'{"listing_id": 11}'):
        headers = {"Content-Type": "application/json"} | ({"X-Scout-Key": key} if key is not None else {})
        status, _, raw = self.served.request("POST", "/api/tune", headers, body)
        return status, json.loads(raw)["message"]

    def pair(self, code):
        status, _, raw = self.served.request("POST", "/api/pair", {"X-Scout-Code": code})
        return status, json.loads(raw)

    def test_a_paired_phone_tunes(self):
        self.assertEqual(self.tune(self.key), (202, "Tuning to 147.250."))
        self.assertEqual(self.asked, [11])

    def test_an_unknown_or_missing_key_tunes_nothing(self):
        for key in ("not-a-key", self.key[:-1], "", None):
            self.assertEqual(self.tune(key), (403, "This phone isn't paired. Enter a code from scout."), key)
        self.assertEqual(self.asked, [])

    def test_a_removed_phone_tunes_nothing(self):
        self.phones.remove("Test phone")
        self.assertEqual(self.tune(self.key)[0], 403)
        self.assertEqual(self.asked, [])

    def test_a_code_pairs_one_phone_once_and_its_key_tunes(self):
        code = self.phones.offer("Pixel")
        status, body = self.pair(code)
        self.assertEqual((status, body["message"]), (200, "Paired as Pixel."))
        self.assertNotEqual(body["key"], self.key)
        self.assertEqual(self.tune(body["key"])[0], 202)
        self.assertEqual(self.pair(code), (403, {"message": "Wrong code, or it's used or expired."}))
        self.assertEqual(self.asked, [11])

    def test_five_wrong_codes_lock_pairing_but_paired_phones_still_tune(self):
        code = self.phones.offer("Pixel")
        for _ in range(5):
            self.pair("000000")
        self.assertEqual(self.pair(code), (429, {"message": "Too many wrong codes. Pairing is locked for 10 min."}))
        self.assertEqual(self.tune(self.key)[0], 202)

    def test_a_code_never_tunes_and_a_key_never_pairs(self):
        code = self.phones.offer("Pixel")
        status, _, _ = self.served.request("POST", "/api/tune", {"X-Scout-Code": code}, b'{"listing_id": 11}')
        self.assertEqual(status, 403)
        status, _, _ = self.served.request("POST", "/api/pair", {"X-Scout-Key": self.key})
        self.assertEqual(status, 403)
        self.assertEqual(self.asked, [])

    def test_a_paired_phone_tunes_a_calling_frequency(self):
        self.assertEqual(self.tune(self.key, b'{"calling_hz": 146520000}')[0], 202)
        self.assertEqual(self.tune("not-a-key", b'{"calling_hz": 446000000}')[0], 403)
        self.assertEqual(self.asked, [Calling(146_520_000)])

    def test_a_body_that_names_nothing_to_tune_is_refused(self):
        for body in (b'{"calling_hz": 146.52}', b'{"listing_id": 11, "calling_hz": 146520000}', b"[]", b'{"listing": 11}', b"not json", b'{"listing_id": "11"}', b'{"listing_id": true}'):
            self.assertEqual(self.tune(self.key, body)[0], 400, body)
        self.assertEqual(self.asked, [])

    def test_every_other_post_is_still_refused(self):
        status, headers, _ = self.served.request("POST", "/api/state", {"X-Scout-Key": self.key}, b"{}")
        self.assertEqual((status, headers.get("allow")), (405, "GET, HEAD"))

    def test_without_a_tuner_the_phone_view_never_pairs_or_tunes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        served = Served(Path(tmp.name) / "map.pmtiles", phones=self.phones)
        self.addCleanup(served.close)
        code = self.phones.offer("Pixel")
        for path, header in (("/api/tune", {"X-Scout-Key": self.key}), ("/api/pair", {"X-Scout-Code": code})):
            status, _, _ = served.request("POST", path, header, b'{"listing_id": 11}')
            self.assertEqual(status, 405, path)


class VendoredFilesTest(unittest.TestCase):
    VENDORED = {
        "maplibre-gl-6.22.0": (("maplibre-gl.mjs", "maplibre-gl-worker.mjs", "maplibre-gl.css"),
                               {"LICENSE.txt": "MapLibre contributors"}),
        "pmtiles-4.5.0": (("pmtiles.js",), {"LICENSE": "BSD-3", "fflate-LICENSE": "MIT License"}),
        "atkinson-hyperlegible-5.3.1": (("atkinson-hyperlegible-latin-400-normal.woff2",
                                         "atkinson-hyperlegible-latin-700-normal.woff2"),
                                        {"LICENSE": "SIL Open Font License"}),
    }

    def test_each_vendored_build_has_its_license_beside_it(self):
        for folder, (files, licenses) in self.VENDORED.items():
            base = STATIC_ROOT / "vendor" / folder
            for name in files:
                self.assertGreater((base / name).stat().st_size, 1000, f"{folder}/{name}")
            for name, marker in licenses.items():
                self.assertIn(marker, (base / name).read_text(), f"{folder}/{name}")


class AttachTest(unittest.TestCase):
    """The daemon starts the phone view with scout.phoneview.attach (scout/daemon.py)."""

    def scout(self, port: int, tmp: str) -> SimpleNamespace:
        cfg = config_module.Config()
        cfg = replace(cfg, phoneview=replace(cfg.phoneview, bind="127.0.0.1", port=port),
                      paths=replace(cfg.paths, map_pmtiles=str(Path(tmp) / "map.pmtiles"),
                                    phones=str(Path(tmp) / "phones")))
        return SimpleNamespace(cfg=cfg, latest=None, request_tune=lambda listing_id: (202, "Tuning."))

    def get(self, port: int, path: str) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", path)
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    def test_serves_the_daemons_latest_state_until_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            scout = self.scout(0, tmp)
            server = attach(scout)
            port = server.server_address[1]
            try:
                self.assertEqual(self.get(port, "/api/state"), (503, b""))  # before the first step
                scout.latest = Output(state=proposing(), halt=False)
                status, body = self.get(port, "/api/state")
                self.assertEqual((status, json.loads(body)), (200, state_json(proposing())))
            finally:
                server.stop()
            with self.assertRaises(OSError):
                self.get(port, "/")

    def test_a_port_it_cant_listen_on_leaves_the_scout_running_without_it(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            with self.assertLogs("scout.phoneview", "WARNING"):
                self.assertIsNone(attach(self.scout(taken.getsockname()[1], tmp)))


def find_chrome() -> str | None:
    for c in (os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              shutil.which("chromium"), shutil.which("chromium-browser"), shutil.which("google-chrome")):
        if c and Path(c).is_file():
            return c
    return None


class LegibilityTest(unittest.TestCase):
    """27 px on an iPhone makes capitals 3 mm tall."""

    def test_only_the_data_credits_are_smaller_than_27_px(self):
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "scout/phoneview/static/style.css").read_text(), flags=re.S)
        self.assertIn("--small: 27px", css)
        small = set()
        for selector, rules in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            for size in re.findall(r"font-size:\s*([^;]+);", rules):
                px = [float(n) for n in re.findall(r"([\d.]+)px", size)]
                if size != "var(--small)" and px[0] < 27:
                    small.add(selector.strip())
        self.assertEqual(small, {".credit", "footer"})


@unittest.skipUnless(find_chrome(), "needs Chrome or Chromium (set CHROME to its path)")
class PageRenderTest(unittest.TestCase):
    """Loads the page in headless Chrome, with no map file, and reads back what it drew."""

    def render(self, state: ScoutState, tapped: int | None = None) -> str:
        """The page's DOM. tapped: the repeater whose card is open."""
        return self.act("" if tapped is None else f"openCard({tapped});", state)

    def dump(self, tmp: str, served: Served) -> str:
        return subprocess.run(
            [find_chrome(), "--headless=new", "--no-first-run", "--no-default-browser-check",
             f"--user-data-dir={tmp}/profile", "--window-size=500,1000", "--virtual-time-budget=5000", "--dump-dom",
             f"http://127.0.0.1:{served.port}/"],
            capture_output=True, text=True, timeout=60, check=True).stdout

    def test_a_proposal(self):
        dom = self.render(proposing())
        for text in ('class="freq" style="--n: 9;">147.250 +<', '"town">Testville<', '"facts">12 mi · 136.5 · Jan 2<',
                     '"town">Sample City<', '"distance">31 mi<', f'"when heard">Nov 28, {THIS_YEAR - 1}<',
                     '"town">Example Peak<', '"when">never<', ">No map<", 'transform="rotate(2 22 22)"'):
            self.assertIn(text, dom)
        self.assertEqual(dom.count('class="row"'), 3)   # the proposal has its own place above the rows
        # .detail is the pop-up card, placed over the page: a row using it lands on the card's spot
        self.assertEqual(len(re.findall(r'class="detail[ "]', dom)), 1)

    def test_the_card_asks_for_the_band_to_be_selected_on_the_radio_first(self):
        first = '<div id="tune-first" class="tune-first">Select the band to tune on your radio first.</div>'
        card = self.render(proposing(), tapped=11)
        self.assertIn(first + '\n  <button id="tune" class="tune" type="button">Tune radio</button>', card)
        self.assertNotIn(first, self.render(replace(proposing(), mode=Mode.COLLECT), tapped=11))
        for waiting, text in (("transmitting", "Waiting: you're transmitting"), ("radio busy", "Waiting for the radio")):
            self.assertIn(f">{text}<", self.render(tuned(waiting), tapped=11))
        self.assertIn(">Tuned · no tone set<", self.render(tuned(), tapped=11))

    def press_tune(self, ends: ScoutState | None, phone: str = "paired", more: str = "", **waits) -> str:
        """The page 5 s after Tune is pressed on an open card. `ends` is the
        scout's state once it has the request, or None when it stays as it was.
        more: script to run after the press. waits: the page's own times to change, in ms."""
        return self.act("""
                  selectedId = 11;
                  render();
                  $("tune").click();""" + more, ends=ends, phone=phone, **waits)

    def act(self, steps: str, state: ScoutState | None = None, ends: ScoutState | None = None,
            phone: str = "paired", **waits) -> str:
        """The page 5 s after the script `steps` ran on it, once it had the scout's state:
        `state`, or proposing() by default. phone: "paired" (it holds a key), "new" (no key)
        or "removed" (a key scout no longer knows). TEST_CODE in steps is a code waiting for
        a phone called New phone; self.paired has the phones paired once the page is done."""
        self.asked = []
        with tempfile.TemporaryDirectory() as tmp:
            static = Path(shutil.copytree(STATIC_ROOT, Path(tmp) / "static"))
            script = (static / "app.js").read_text()
            for name, ms in waits.items():
                script, found = re.subn(rf"const {name} = \d+;", f"const {name} = {ms};", script)
                self.assertEqual(found, 1, name)
            self.phones = Phones(Path(tmp) / "phones")
            key = self.phones.pair(self.phones.offer("Test phone")).key
            if phone == "removed":
                self.phones.remove("Test phone")
            held = "" if phone == "new" else f'localStorage.setItem(PHONE_KEY, "{key}");'
            (static / "app.js").write_text(script + f"""
                const TEST_CODE = "{self.phones.offer('New phone')}";
                {held}""" + """
                const loaded = setInterval(() => {
                  if (!latest) return;
                  clearInterval(loaded);""" + steps + """
                }, 50);
            """)

            def tune(listing_id):
                self.asked.append(listing_id)
                served.state = ends or served.state
                return 202, "Tuning."
            served = Served(Path(tmp) / "missing.pmtiles", static_root=static, tuner=tune, phones=self.phones)
            served.state = state or served.state
            try:
                return self.dump(tmp, served)
            finally:
                served.close()
                self.paired = [p.name for p in self.phones.phones()]

    def test_a_finished_tune_says_so_then_closes_the_card(self):
        shown = self.press_tune(tuned(), TUNED_SHOW_MS=60_000)
        self.assertIn(">✓ Tuned</button>", shown)
        self.assertRegex(shown, r'id="tune" class="tune done"')
        self.assertNotRegex(shown, r'id="detail" class="detail" hidden')
        closed = self.press_tune(tuned(), TUNED_SHOW_MS=500)
        self.assertRegex(closed, r'id="detail" class="detail" hidden')

    def test_an_unfinished_tune_keeps_the_card_open_and_gives_up_in_time(self):
        self.assertIn(">Tuning…</button>", self.press_tune(None))
        self.assertIn("Can't tell if it tuned. Check the radio, then try again.", self.press_tune(None, TUNE_GIVE_UP_MS=1000))
        held = self.press_tune(tuned("transmitting"), TUNE_GIVE_UP_MS=2500)   # the page asks again 2 s after the press at the latest
        self.assertIn(">Waiting: you're transmitting<", held)
        self.assertIn(">Tuning…</button>", held)

    CALL = """document.querySelector("#call").click();
        const band = (i) => document.querySelectorAll("#calls button")[i];
        """

    def test_call_opens_a_card_with_a_button_for_each_calling_frequency(self):
        offering = replace(proposing(), calling=CALLING)
        dom = self.act(self.CALL, offering)
        self.assertIn('class="detail-title">Calling frequencies<', dom)
        for band, freq in (("2 m", "146.520"), ("70 cm", "446.000")):
            self.assertIn(f'<button class="tune" type="button"><span class="band">{band}</span><span class="freq">{freq}<', dom)
        self.assertIn('id="tune-first" class="tune-first">Select the band', dom)
        self.assertRegex(dom, r'id="tune" class="tune" type="button" hidden')
        self.assertEqual(self.asked, [])
        self.act(self.CALL + "setTimeout(() => band(0).click(), 150);", offering)
        self.assertEqual(self.asked, [])                                      # a double tap tunes nothing
        self.act(self.CALL + "setTimeout(() => band(1).click(), 600);", offering)
        self.assertEqual(self.asked, [CALLING[1]])

    def test_a_calling_frequency_says_its_tuned_then_closes_the_card(self):
        press = self.CALL + "setTimeout(() => band(0).click(), 600);"
        offering = replace(proposing(), calling=CALLING)
        shown = self.act(press, offering, called(), TUNED_SHOW_MS=60_000)
        self.assertIn('<button class="tune done" type="button" disabled=""><span class="band">2 m</span><span class="freq">✓ Tuned<', shown)
        self.assertIn('>446.000<', shown)
        self.assertRegex(self.act(press, offering, called(), TUNED_SHOW_MS=500), r'id="detail" class="detail[^"]*" hidden')
        held = self.act(press, offering, called("transmitting"))
        self.assertIn(">Waiting: you're transmitting<", held)

    def test_a_new_phone_pairs_from_the_calling_card(self):
        self.act(self.CALL + """setTimeout(() => {
            band(0).click(); $("pair-code").value = TEST_CODE; $("pair-go").click(); }, 600);""",
                 replace(proposing(), calling=CALLING), phone="new")
        self.assertEqual((self.asked, self.paired), ([CALLING[0]], ["Test phone", "New phone"]))

    def test_the_calling_buttons_stay_put_between_polls(self):
        """One replaced under a finger would never be clicked."""
        dom = self.act(self.CALL + "band(0).title = 'same button';", replace(proposing(), calling=CALLING))
        self.assertIn('title="same button"', dom)

    def test_calling_works_with_no_position_and_shows_the_frequencies_with_no_radio(self):
        self.act(self.CALL + "setTimeout(() => band(0).click(), 600);", replace(no_position(), calling=CALLING))
        self.assertEqual(self.asked, [CALLING[0]])
        dom = self.act(self.CALL, replace(proposing(), calling=CALLING, mode=Mode.COLLECT))
        self.assertIn('type="button" disabled=""><span class="band">2 m</span><span class="freq">146.520<', dom)
        self.assertIn(">Tuning needs the radio connected.<", dom)

    def test_with_no_calling_frequencies_there_is_no_call_button(self):
        self.assertIn('id="call" class="corner call" type="button" hidden', self.render(proposing()))

    def test_a_new_phone_pairs_with_its_code_then_tunes(self):
        enter = """
                  setTimeout(() => {{ $("pair-code").value = {}; $("pair-go").click(); }}, 200);"""
        asked = self.press_tune(None, phone="new", more=enter.format("TEST_CODE"))
        self.assertEqual(self.asked, [11])
        self.assertIn(">Tuning…</button>", asked)
        self.assertRegex(asked, r'id="pair" class="pair" hidden')
        self.assertEqual(self.paired, ["Test phone", "New phone"])
        wrong = self.press_tune(None, phone="new", more=enter.format('"000000"'))
        self.assertEqual(self.asked, [])
        self.assertIn(">Wrong code, or it's used or expired.<", wrong)
        self.assertRegex(wrong, r'id="pair" class="pair">')
        self.assertEqual(self.paired, ["Test phone"])

    def test_a_removed_phone_is_asked_to_pair_again(self):
        dom = self.press_tune(None, phone="removed")
        self.assertEqual(self.asked, [])
        self.assertIn(">This phone isn't paired. Enter a code from scout.<", dom)
        self.assertRegex(dom, r'id="pair" class="pair">')

    def test_a_tap_in_the_list_opens_the_card_to_tune_from(self):
        cards = (('#next .freq', 11, "147.250 +", "12 mi north · 136.5 · KX0T11 · heard Jan 2"),
                 ('.row[data-id="12"] .town', 12, "146.840 −",
                  f"31 mi north · 100.0 · KX0T12 · heard Nov 28, {THIS_YEAR - 1}"))
        for tapped, listing_id, freq, text in cards:
            dom = self.act(f"document.querySelector('{tapped}').click();")
            self.assertNotRegex(dom, r'id="detail" class="detail" hidden')
            self.assertIn(f'class="detail-title">{freq}<', dom)
            self.assertIn(f'class="detail-text">{text}<', dom)
            self.assertEqual(self.asked, [])
            self.act(f"document.querySelector('{tapped}').click(); setTimeout(() => $('tune').click(), 600);")
            self.assertEqual(self.asked, [listing_id])

    def test_a_double_tap_in_the_list_tunes_nothing(self):
        self.act("document.querySelector('.row').click(); setTimeout(() => $('tune').click(), 150);")
        self.assertEqual(self.asked, [])

    def test_the_list_waits_for_a_finger_to_lift(self):
        """A row replaced under a finger would never be clicked."""
        press = "document.querySelector('.row').dispatchEvent(new PointerEvent('{}', {{bubbles: true}}));"
        mark = "document.querySelector('.row').title = 'same row';"
        going_stale = proposing(fix_age_s=29.5)   # half a second after the page has it, every distance becomes "—"
        held = self.act(press.format("pointerdown") + mark, going_stale)
        self.assertIn('title="same row"', held)
        lifted = self.act(press.format("pointerdown") + mark + press.format("pointerup"), going_stale)
        self.assertNotIn('title="same row"', lifted)

    def test_an_unchanged_list_is_drawn_once(self):
        count = """
            let drawn = 0;
            document.title = "0 redraws";
            new MutationObserver(() => { drawn += 1; document.title = `${drawn} redraws`; }).observe($("targets"), {childList: true});"""
        dom = self.act(count)
        self.assertIn("<title>0 redraws</title>", dom)   # in the 5 s of the page's time after the first rows
        self.assertEqual(dom.count('class="row"'), 3)

    def test_a_town_and_its_site_get_a_line_each(self):
        dom = self.render(replace(proposing(), targets_ahead=(replace(TARGETS[0], name="Testville - Sample Butte"),)))
        self.assertIn('"town">Testville</div><div class="site">Sample Butte<', dom)

    def test_map_labels_never_cover_each_other_and_the_proposal_always_has_one(self):
        crowd = tuple(replace(site(30 + i, 146.0 + i / 50, 12 + i / 2, 90, 3 + i, True), times_heard=5) for i in range(8))
        measure = """
                  document.fonts.ready.then(() => {
                    render();
                    document.title = JSON.stringify([...document.querySelectorAll("#marks .label")].map((e) => {
                      const r = e.getBoundingClientRect();
                      return [r.left, r.top, r.right, r.bottom, e.textContent];
                    }));
                  });"""
        dom = self.act(measure, replace(proposing(), nearby=crowd))
        boxes = json.loads(re.search(r"<title>(.*)</title>", dom)[1])
        self.assertIn("147.250", [b[4] for b in boxes])
        self.assertGreater(len(boxes), 2)
        for i, a in enumerate(boxes):
            for b in boxes[:i]:
                self.assertTrue(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b))

    def test_nearby_repeaters_are_dots_lit_once_heard(self):
        dom = self.render(replace(proposing(), nearby=NEARBY))
        # The target already has its pin, so only the two others become dots.
        self.assertEqual((dom.count('class="dot heard"'), dom.count('class="dot unheard"')), (1, 1))
        self.assertIn('class="label heard"', dom)
        self.assertIn(">145.430<", dom)
        self.assertIn('id="fit" class="corner fit" type="button" hidden', dom)   # nothing moved yet: no Fit button

    def test_it_says_when_scout_isnt_logging_yet(self):
        self.assertIn(">Not logging<", self.render(replace(proposing(), logging=False)))
        self.assertNotIn(">Not logging<", self.render(proposing()))

    def test_a_dots_card_says_how_far_and_which_way(self):
        dom = self.render(replace(proposing(), nearby=NEARBY), tapped=21)
        text = "28 mi northeast · 100.0 · KX0S21 · heard since scout started, 7 times in all"   # 25 mi north, 20 km east
        self.assertIn(f'class="detail-text">{text}<', dom)

    def test_heard_dots_grow_with_the_times_heard_and_go_over_unheard_ones_biggest_first(self):
        busy, once = replace(NEARBY[0], times_heard=500), replace(site(23, 146.700, 30, 0, 20, True), times_heard=1)
        dom = self.render(replace(proposing(), nearby=(once, NEARBY[1], busy)))
        dots = [(int(re.search(r'data-id="(\d+)"', tag)[1]), re.search(r'class="dot (\w+)', tag)[1],
                 int(re.search(r"--d: (\d+)px", tag)[1])) for tag in re.findall(r'<div class="dot [^>]*>', dom)]
        # In drawing order. 24 px is the cap (50 times or more); once is 14 px; never heard is 10 px.
        self.assertEqual(dots, [(22, "unheard", 10), (21, "heard", 24), (23, "heard", 14)])

    def test_repeaters_at_one_site_share_a_pin(self):
        twin = replace(TARGETS[1], listing_id=21, output_hz=444_475_000, input_hz=449_475_000)
        dom = self.render(replace(proposing(), targets_ahead=(TARGETS[0], TARGETS[1], twin)))
        self.assertEqual(dom.count('class="pin '), 2)
        self.assertIn(">146.840 +1<", dom)
        self.assertEqual(dom.count('class="row"'), 2)

    def test_no_position(self):
        dom = self.render(no_position())
        self.assertRegex(dom, r"Last GPS fix 4[5-7] s ago<")
        self.assertIn(">No position<", dom)
        self.assertEqual(dom.count('<div class="distance">—</div>'), 3)
        self.assertRegex(dom, r'<section id="next"[^>]* hidden')
        self.assertNotIn('class="truck"', dom)


if __name__ == "__main__":
    unittest.main()
