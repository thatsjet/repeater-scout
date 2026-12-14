"""Sunrise, sunset and night from a GPS position and time (ISC-47: the head
unit dims between sunset and sunrise), by NOAA's solar calculator algorithm.

Sunrise and sunset are when the sun's centre is 0.833° below the horizon
(refraction plus the sun's radius), the definition NOAA and the US Naval
Observatory both use.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

_HORIZON_ZENITH = 90.833


def _julian_century(when: datetime) -> float:
    julian_day = when.timestamp() / 86400 + 2440587.5
    return (julian_day - 2451545) / 36525


def _declination_and_equation_of_time(t: float) -> tuple[float, float]:
    """The sun's declination in degrees and the equation of time in minutes,
    t Julian centuries from J2000."""
    mean_long = math.radians((280.46646 + t * (36000.76983 + t * 0.0003032)) % 360)
    mean_anom = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    ecc = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    centre = (math.sin(mean_anom) * (1.914602 - t * (0.004817 + 0.000014 * t))
              + math.sin(2 * mean_anom) * (0.019993 - 0.000101 * t)
              + math.sin(3 * mean_anom) * 0.000289)
    omega = math.radians(125.04 - 1934.136 * t)
    apparent_long = mean_long + math.radians(centre - 0.00569 - 0.00478 * math.sin(omega))
    mean_obliq = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    obliq = math.radians(mean_obliq + 0.00256 * math.cos(omega))
    declination = math.asin(math.sin(obliq) * math.sin(apparent_long))
    y = math.tan(obliq / 2) ** 2
    eq_time = 4 * math.degrees(
        y * math.sin(2 * mean_long)
        - 2 * ecc * math.sin(mean_anom)
        + 4 * ecc * y * math.sin(mean_anom) * math.cos(2 * mean_long)
        - 0.5 * y * y * math.sin(4 * mean_long)
        - 1.25 * ecc * ecc * math.sin(2 * mean_anom))
    return math.degrees(declination), eq_time


def _event(lat: float, lon: float, day: date, sign: int) -> datetime | None:
    """Sunrise (sign -1) or sunset (sign +1) in UTC, or None if the sun stays
    up or down all day. Each pass recomputes the sun's position at the
    previous pass's answer."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    minutes = 720 - 4 * lon
    for _ in range(3):
        decl, eq_time = _declination_and_equation_of_time(
            _julian_century(midnight + timedelta(minutes=minutes)))
        lat_r, decl_r = math.radians(lat), math.radians(decl)
        cos_ha = (math.cos(math.radians(_HORIZON_ZENITH)) / (math.cos(lat_r) * math.cos(decl_r))
                  - math.tan(lat_r) * math.tan(decl_r))
        if not -1 <= cos_ha <= 1:
            return None
        hour_angle = math.degrees(math.acos(cos_ha))
        minutes = 720 - 4 * (lon - sign * hour_angle) - eq_time
    return midnight + timedelta(minutes=minutes)


def sunrise_sunset(lat: float, lon: float, day: date) -> tuple[datetime | None, datetime | None]:
    """Sunrise and sunset in UTC for the local day `day` at a position
    (degrees, east and north positive). Either is None when the sun doesn't
    rise or set that day. West of Greenwich, sunset often falls on the next
    UTC date."""
    return _event(lat, lon, day, -1), _event(lat, lon, day, +1)


def is_night(lat: float, lon: float, when: datetime) -> bool:
    """True between sunset and sunrise: the sun's centre is more than 0.833°
    below the horizon at this position and moment. `when` must carry a time
    zone; GPS time is UTC."""
    if when.tzinfo is None:
        raise ValueError("is_night needs a timezone-aware datetime")
    utc = when.astimezone(timezone.utc)
    decl, eq_time = _declination_and_equation_of_time(_julian_century(utc))
    minutes = utc.hour * 60 + utc.minute + (utc.second + utc.microsecond / 1e6) / 60
    hour_angle = math.radians((minutes + eq_time + 4 * lon) % 1440 / 4 - 180)
    lat_r, decl_r = math.radians(lat), math.radians(decl)
    cos_zenith = (math.sin(lat_r) * math.sin(decl_r)
                  + math.cos(lat_r) * math.cos(decl_r) * math.cos(hour_angle))
    zenith = math.degrees(math.acos(max(-1.0, min(1.0, cos_zenith))))
    return zenith > _HORIZON_ZENITH
