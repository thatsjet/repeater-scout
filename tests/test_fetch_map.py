"""Tests for tools/fetch_map.sh (ISC-74): the offline map follows the saved
routes. A stand-in pmtiles tool records what the script asks of it, so no
test downloads anything.

Every road here is made up.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import geo, routes  # noqa: E402

FAKE_PMTILES = """#!/usr/bin/env bash
root="$(cd "$(dirname "$0")/../.." && pwd)"
echo "$*" >> "$root/calls.txt"
for a in "$@"; do case "$a" in --region=*) cp "${a#--region=}" "$root/seen-region.geojson" ;; esac; done
case " $* " in
  *" --dry-run "*) echo "fetching... transferred 9 MB (overfetch 0.05) for 1234 tiles, archive size of 8 MB" ;;
  *) printf tiles > "$3" ;;
esac
"""

NORTH = tuple(tuple(round(v, 5) for v in geo.destination(40.0, -105.0, 0, km * 1000)) for km in range(121))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class FetchMap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "tools").mkdir()
        shutil.copy2(ROOT / "tools" / "fetch_map.sh", self.root / "tools")
        (self.root / "scout").symlink_to(ROOT / "scout")
        tool = self.root / "data" / "bin" / "pmtiles-1.31.2"
        tool.parent.mkdir(parents=True)
        tool.write_text(FAKE_PMTILES)
        tool.chmod(0o755)

    def fetch(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.root / "tools" / "fetch_map.sh"), "--build", "20261213", *args],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
                              cwd=tempfile.gettempdir(), env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    def calls(self) -> list[str]:
        path = self.root / "calls.txt"
        return path.read_text().splitlines() if path.exists() else []

    def test_the_map_is_cut_to_a_corridor_along_the_saved_routes(self):
        routes.save(routes.Route("north", (NORTH,), ()), self.root / "data" / "routes")
        got = self.fetch("--yes")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Map: Protomaps build 20261213, a 25 km corridor either side of north (120 km), zoom 0 to 12.",
                      got.stdout)
        self.assertIn("Expected size: 8 MB (a 9 MB download).", got.stdout)
        self.assertEqual((self.root / "data" / "map.pmtiles").read_text(), "tiles")
        dry, real = self.calls()
        for call in (dry, real):
            self.assertRegex(call, r"^extract https://build\.protomaps\.com/20261213\.pmtiles \S+part\.pmtiles "
                                   r"--region=\S+region\.geojson --maxzoom=12")
        self.assertIn("--dry-run", dry)
        self.assertNotIn("--bbox", dry + real)
        expected = routes.corridor_region(routes.load_all(self.root / "data" / "routes"))
        self.assertEqual(json.loads((self.root / "seen-region.geojson").read_text()), expected)

    def test_the_corridor_width_can_change(self):
        routes.save(routes.Route("north", (NORTH,), ()), self.root / "data" / "routes")
        got = self.fetch("--yes", "--corridor-km", "10")
        self.assertIn("a 10 km corridor either side of north (120 km)", got.stdout)
        expected = routes.corridor_region(routes.load_all(self.root / "data" / "routes"), 10_000)
        self.assertEqual(json.loads((self.root / "seen-region.geojson").read_text()), expected)

    def test_with_no_saved_route_it_says_to_add_one_and_fetches_nothing(self):
        got = self.fetch("--yes")
        self.assertEqual(got.returncode, 1)
        self.assertIn("No routes saved. Add one first: python3 -m scout.routes add FILE", got.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "data" / "map.pmtiles").exists())

    def test_a_box_needs_no_route(self):
        got = self.fetch("--yes", "--bbox", "-105.5,39.5,-104.5,41.5")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Map: Protomaps build 20261213, the box -105.5,39.5,-104.5,41.5, zoom 0 to 12.", got.stdout)
        self.assertTrue(all("--bbox=-105.5,39.5,-104.5,41.5" in call for call in self.calls()))

    def test_a_box_takes_no_corridor_width(self):
        got = self.fetch("--yes", "--bbox", "-105.5,39.5,-104.5,41.5", "--corridor-km", "10")
        self.assertEqual(got.returncode, 1)
        self.assertIn("--bbox and --corridor-km don't go together", got.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_broken_saved_route_stops_the_fetch_with_its_name(self):
        routes_dir = self.root / "data" / "routes"
        routes_dir.mkdir(parents=True)
        (routes_dir / "half.geojson").write_text("{")
        got = self.fetch("--yes")
        self.assertEqual(got.returncode, 1)
        self.assertIn("half.geojson isn't a saved route", got.stderr)
        self.assertNotIn("Traceback", got.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_bad_corridor_width_is_refused(self):
        for width in ("abc", "0", "-5"):
            with self.subTest(width):
                got = self.fetch("--yes", "--corridor-km", width)
                self.assertEqual(got.returncode, 1)
                self.assertIn("--corridor-km takes a distance in km", got.stderr)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
