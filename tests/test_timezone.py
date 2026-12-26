"""Tests for scout/timezone.py: the zone a place is in, and switching the Pi to it."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo, available_timezones

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.position import PositionService  # noqa: E402
from scout.timezone import Zones, follow_time_zone, set_system_zone, system_zone  # noqa: E402

PORTLAND, PHOENIX = (45.52, -122.68), (33.45, -112.07)


class ZonesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zones = Zones()

    def test_places_get_their_own_zone(self):
        for place, lat, lon, zone in (
                ("Portland, Oregon", *PORTLAND, "America/Los_Angeles"),
                ("Ontario, Oregon, on Mountain time", 44.03, -116.96, "America/Denver"),
                ("Las Vegas", 36.17, -115.14, "America/Los_Angeles"),
                ("Phoenix", *PHOENIX, "America/Phoenix"),
                ("Window Rock, Navajo Nation, Arizona", 35.68, -109.05, "America/Denver"),
                ("Second Mesa, Hopi land inside the Navajo Nation", 35.80, -110.50, "America/Phoenix"),
                ("El Paso", 31.76, -106.49, "America/Denver"),
                ("Chicago", 41.88, -87.63, "America/Chicago"),
                ("New York", 40.71, -74.01, "America/New_York"),
                ("Anchorage", 61.22, -149.90, "America/Anchorage"),
                ("Honolulu", 21.31, -157.86, "Pacific/Honolulu"),
                ("London", 51.51, -0.13, "Europe/London"),
                ("Sydney", -33.87, 151.21, "Australia/Sydney")):
            with self.subTest(place):
                self.assertEqual(self.zones.at(lat, lon), zone)

    def test_the_open_ocean_has_none(self):
        self.assertIsNone(self.zones.at(35.0, -140.0))

    def test_every_zone_is_one_the_system_knows(self):
        self.assertLessEqual({ring[0] for ring in self.zones._rings}, available_timezones())

    def test_daylight_saving_follows_the_date_where_the_zone_has_it(self):
        def offsets(place):
            zone = ZoneInfo(self.zones.at(*place))
            return [datetime(2027, month, 1, 12, tzinfo=zone).utcoffset().total_seconds() / 3600 for month in (1, 7)]
        self.assertEqual(offsets(PORTLAND), [-8, -7])
        self.assertEqual(offsets(PHOENIX), [-7, -7])


class FollowTest(unittest.TestCase):
    """Runs one check after another, with a position for each."""

    def follow(self, places, *, start="America/Phoenix", refuse=False, bench=()):
        self.zone, asked = start, []
        position = PositionService(bench=bench or None)
        places = iter(places)

        class Position:
            def current(_):
                place = next(places, "end")
                if place == "end":
                    stop.set()
                elif place is not None:
                    position.feed({"class": "TPV", "mode": 3, "time": "2026-12-13T20:00:00.000Z",
                                   "lat": place[0], "lon": place[1]})
                    return position.current()
                return position.current() if bench else None

        async def switch(zone):
            asked.append(zone)
            if refuse:
                raise OSError("Interactive authentication required.")
            self.zone = zone

        async def go():
            await asyncio.wait_for(follow_time_zone(Position(), stop, zones=ZonesTest.zones, switch=switch,
                                                    current=lambda: self.zone, check_s=0.0), 10)
        stop = asyncio.Event()
        asyncio.run(go())
        return asked

    @classmethod
    def setUpClass(cls):
        ZonesTest.zones = getattr(ZonesTest, "zones", None) or Zones()

    def test_it_switches_once_two_checks_agree(self):
        with self.assertLogs("scout.timezone", "INFO") as logs:
            self.assertEqual(self.follow([PORTLAND] * 5), ["America/Los_Angeles"])
        self.assertIn("America/Los_Angeles", logs.output[0])

    def test_it_switches_back_on_the_way_home(self):
        self.assertEqual(self.follow([PORTLAND] * 2 + [PHOENIX] * 2), ["America/Los_Angeles", "America/Phoenix"])

    def test_one_stray_fix_changes_nothing(self):
        self.assertEqual(self.follow([PHOENIX, PORTLAND, PHOENIX, PORTLAND, PHOENIX]), [])

    def test_with_no_fix_the_zone_stays(self):
        self.assertEqual(self.follow([None] * 4), [])

    def test_a_bench_position_is_not_the_gps(self):
        self.assertEqual(self.follow([None] * 4, bench=PORTLAND), [])

    def test_a_refusal_is_logged_once_and_says_what_to_run(self):
        with self.assertLogs("scout.timezone", "WARNING") as logs:
            self.assertEqual(self.follow([PORTLAND] * 6, refuse=True), ["America/Los_Angeles"])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("scout-install.sh", logs.output[0])


class SystemZoneTest(unittest.TestCase):
    def test_it_asks_timedatectl_and_reports_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            asked, tool = Path(tmp) / "asked", Path(tmp) / "timedatectl"
            tool.write_text(f'#!/bin/sh\necho "$@" > "{asked}"\n[ "$3" != Mars/Base ] || {{ echo "no such zone" >&2; exit 1; }}\n')
            tool.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{tmp}:{os.environ['PATH']}"}):
                asyncio.run(set_system_zone("America/Denver"))
                self.assertEqual(asked.read_text().split(), ["--no-ask-password", "set-timezone", "America/Denver"])
                with self.assertRaisesRegex(OSError, "no such zone"):
                    asyncio.run(set_system_zone("Mars/Base"))

    def test_the_zone_comes_from_the_systems_own_link(self):
        for link, zone in (("/usr/share/zoneinfo/America/Phoenix", "America/Phoenix"),
                           ("../usr/share/zoneinfo/Etc/UTC", "Etc/UTC"), ("/somewhere/else", None)):
            with mock.patch("os.readlink", return_value=link):
                self.assertEqual(system_zone(), zone)
        with mock.patch("os.readlink", side_effect=OSError):
            self.assertIsNone(system_zone())


if __name__ == "__main__":
    unittest.main()
