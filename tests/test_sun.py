"""Tests for scout/sun.py (ISC-47). Expected times are the US Naval
Observatory's published rise and set times (aa.usno.navy.mil, fetched
2026-12-13), converted to UTC; the bar is ±2 minutes."""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.sun import is_night, sunrise_sunset  # noqa: E402

UTC = timezone.utc
TOLERANCE = timedelta(minutes=2)

# (place, lat, lon, local date, USNO sunrise UTC, USNO sunset UTC)
PUBLISHED = [
    ("Greenwich, June solstice", 51.4779, 0.0, date(2026, 6, 21),
     datetime(2026, 6, 21, 3, 43, tzinfo=UTC), datetime(2026, 6, 21, 20, 21, tzinfo=UTC)),
    # 07:28 and 17:25 MST; sunset is on the next UTC date
    ("Phoenix, December solstice", 33.4484, -112.0740, date(2026, 12, 21),
     datetime(2026, 12, 21, 14, 28, tzinfo=UTC), datetime(2026, 12, 22, 0, 25, tzinfo=UTC)),
    # 04:41 and 19:05 AEST; sunrise is on the previous UTC date
    ("Sydney, December solstice", -33.8688, 151.2093, date(2026, 12, 21),
     datetime(2026, 12, 20, 18, 41, tzinfo=UTC), datetime(2026, 12, 21, 9, 5, tzinfo=UTC)),
    ("Reykjavik, March equinox", 64.1466, -21.9426, date(2026, 3, 20),
     datetime(2026, 3, 20, 7, 29, tzinfo=UTC), datetime(2026, 3, 20, 19, 43, tzinfo=UTC)),
]

TROMSO = (69.6496, 18.9560)


class SunriseSunsetTest(unittest.TestCase):
    def test_matches_published_times(self):
        for place, lat, lon, day, rise, set_ in PUBLISHED:
            with self.subTest(place):
                got_rise, got_set = sunrise_sunset(lat, lon, day)
                self.assertLessEqual(abs(got_rise - rise), TOLERANCE, f"sunrise {got_rise}")
                self.assertLessEqual(abs(got_set - set_), TOLERANCE, f"sunset {got_set}")

    def test_polar_night_and_midnight_sun_have_no_rise_or_set(self):
        # USNO: "continuously below the horizon" on 21 Dec, "above" on 21 Jun
        self.assertEqual(sunrise_sunset(*TROMSO, date(2026, 12, 21)), (None, None))
        self.assertEqual(sunrise_sunset(*TROMSO, date(2026, 6, 21)), (None, None))


class IsNightTest(unittest.TestCase):
    def test_night_flips_at_published_sunrise_and_sunset(self):
        for place, lat, lon, _, rise, set_ in PUBLISHED:
            with self.subTest(place):
                self.assertTrue(is_night(lat, lon, rise - TOLERANCE))
                self.assertFalse(is_night(lat, lon, rise + TOLERANCE))
                self.assertFalse(is_night(lat, lon, set_ - TOLERANCE))
                self.assertTrue(is_night(lat, lon, set_ + TOLERANCE))

    def test_midday_and_midnight(self):
        # Phoenix: solar noon about 19:27 UTC, solar midnight about 07:27 UTC
        self.assertFalse(is_night(33.4484, -112.0740, datetime(2026, 12, 21, 19, 27, tzinfo=UTC)))
        self.assertTrue(is_night(33.4484, -112.0740, datetime(2026, 12, 21, 7, 27, tzinfo=UTC)))

    def test_polar_night_is_night_at_noon_and_midnight_sun_is_day_at_midnight(self):
        # USNO upper transit 11:46 CET on 21 Dec; lower transit 23:46 CEST on 21 Jun
        self.assertTrue(is_night(*TROMSO, datetime(2026, 12, 21, 10, 46, tzinfo=UTC)))
        self.assertFalse(is_night(*TROMSO, datetime(2026, 6, 21, 21, 46, tzinfo=UTC)))

    def test_any_time_zone_gives_the_same_answer(self):
        mst = timezone(timedelta(hours=-7))
        local = datetime(2026, 12, 21, 17, 30, tzinfo=mst)  # just after Phoenix sunset
        self.assertTrue(is_night(33.4484, -112.0740, local))
        self.assertEqual(is_night(33.4484, -112.0740, local),
                         is_night(33.4484, -112.0740, local.astimezone(UTC)))

    def test_naive_datetime_is_refused(self):
        with self.assertRaises(ValueError):
            is_night(33.4484, -112.0740, datetime(2026, 12, 21, 12, 0))


if __name__ == "__main__":
    unittest.main()
