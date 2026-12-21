"""The repo is public: RepeaterBook data, secrets, recordings of real
repeaters and route files never get into it."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_GIT = (ROOT / ".git").exists() and shutil.which("git")


def ignored(*paths: str) -> list[str]:
    done = subprocess.run(["git", "-c", "core.ignorecase=false", "check-ignore", "--no-index", *paths],
                          cwd=ROOT, capture_output=True, text=True)
    return sorted(done.stdout.split())


@unittest.skipUnless(IN_GIT, "needs a git checkout")
class GitignoreTest(unittest.TestCase):
    def test_data_and_secrets_are_ignored(self):
        paths = ["data/x", "exports/x", ".env", ".env.local"]
        self.assertEqual(ignored(*paths), sorted(paths))

    def test_recordings_are_ignored_wherever_they_are_saved(self):
        paths = ["data/recordings/146.940-cw-id.wav", "tests/fixtures/clip.wav", "capture.cu8",
                 "tools/notes/kx0aaa.iq", "voice.flac", "id.mp3", "id.ogg", "capture.cs8"]
        self.assertEqual(ignored(*paths), sorted(paths))

    def test_routes_are_ignored_wherever_they_are_saved(self):
        paths = ["data/routes/or-az.geojson", "exports/OR-AZ.kmz", "OR-AZ.kml", "docs/trip.gpx",
                 "tests/fixtures/route.KML", "Garmin/TRACK.GPX"]
        self.assertEqual(ignored(*paths), sorted(paths))


if __name__ == "__main__":
    unittest.main()
