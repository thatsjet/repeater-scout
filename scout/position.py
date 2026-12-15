"""Position service (ISC-12, ISC-13): the latest GPS fix from gpsd, and the
rule that a fix older than 30 s counts as no position at all.

gpsd speaks JSON over TCP (default 127.0.0.1:2947). After a WATCH request it
sends a TPV report about once a second; a report with mode 2 or 3 and a
latitude and longitude is a fix. Fix age is measured from when the fix
arrived, on the monotonic clock, so a wrong or jumping system clock can't make
a stale fix look fresh.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

MAX_FIX_AGE_S = 30.0
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fix:
    lat: float
    lon: float
    fix_time: str              # the GPS time of the fix, ISO 8601 UTC, as gpsd gives it
    received: float            # monotonic clock reading when the fix arrived
    speed_mps: float | None    # over the ground
    track_deg: float | None    # direction of travel, degrees from true north
    mode: int                  # 2 = 2D fix, 3 = 3D fix; 0 for the bench position
    bench: bool = False        # the configured bench position, not a GPS fix

    def age(self, now: float) -> float:
        return max(0.0, now - self.received)


def parse_tpv(report: dict, received: float) -> Fix | None:
    """A Fix from one gpsd TPV report, or None if the report holds no fix."""
    if report.get("class") != "TPV" or report.get("mode", 0) < 2:
        return None
    lat, lon = report.get("lat"), report.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    fix_time = report.get("time")
    if not isinstance(fix_time, str):
        return None
    try:
        datetime.fromisoformat(fix_time.replace("Z", "+00:00"))
    except ValueError:
        return None
    speed, track = report.get("speed"), report.get("track")
    return Fix(
        lat=float(lat), lon=float(lon), fix_time=fix_time, received=received,
        speed_mps=float(speed) if isinstance(speed, (int, float)) else None,
        track_deg=float(track) % 360.0 if isinstance(track, (int, float)) else None,
        mode=int(report["mode"]),
    )


class PositionService:
    """Holds the latest fix. current() hands out only a fix younger than 30 s.

    A bench position, from [gps] bench_position, stands in only until the GPS's
    first fix: indoors a GPS may never get one, and an observation needs a
    position. After the first fix it's never used again, so a bench position
    left set in the truck can't place a drive at home when the sky is lost.
    Its observations carry fix_time "bench"."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_age_s: float = MAX_FIX_AGE_S,
                 bench: tuple[float, float] | None = None):
        self._clock = clock
        self._max_age = max_age_s
        self._fix: Fix | None = None
        self._bench = bench

    def feed(self, report: dict) -> Fix | None:
        """Takes one gpsd report; returns the new fix if the report was one."""
        fix = parse_tpv(report, self._clock())
        if fix is not None:
            self._fix = fix
        return fix

    def current(self) -> Fix | None:
        """The latest fix, or None when there's none or it's older than 30 s (ISC-12).
        Before the first fix, the bench position if one is set."""
        fix = self.last()
        if fix is None or fix.age(self._clock()) > self._max_age:
            return None
        return fix

    def last(self) -> Fix | None:
        """The latest fix however old, or before the first fix the bench position if one is set."""
        if self._fix is None and self._bench is not None:
            return Fix(self._bench[0], self._bench[1], "bench", self._clock(), 0.0, None, 0, bench=True)
        return self._fix

    def fix_age(self) -> float | None:
        if self._fix is None:
            return 0.0 if self._bench is not None else None
        return self._fix.age(self._clock())

    def stamp(self) -> dict | None:
        """The position columns every observation row carries (ISC-13), or None
        with no valid fix: an observation with no position isn't recorded."""
        fix = self.current()
        if fix is None:
            return None
        return {"lat": fix.lat, "lon": fix.lon, "fix_age_s": round(fix.age(self._clock()), 1),
                "fix_time": fix.fix_time}


async def follow_gpsd(service: PositionService, host: str = "127.0.0.1", port: int = 2947,
                      stop: asyncio.Event | None = None, retry_s: float = 5.0) -> None:
    """Feeds service from gpsd until stop is set, reconnecting after any failure."""
    stop = stop or asyncio.Event()
    while not stop.is_set():
        try:
            reader, writer = await asyncio.open_connection(host, port)
        except OSError as e:
            log.warning("gpsd not reachable at %s:%d (%s); retrying", host, port, e)
            await _sleep_or_stop(stop, retry_s)
            continue
        try:
            writer.write(b'?WATCH={"enable":true,"json":true};\n')
            await writer.drain()
            while not stop.is_set():
                line = await _readline_or_stop(reader, stop)
                if not line:
                    break
                try:
                    service.feed(json.loads(line))
                except (ValueError, TypeError):
                    continue
        except OSError as e:
            log.warning("gpsd connection lost (%s); reconnecting", e)
        finally:
            writer.close()
        await _sleep_or_stop(stop, retry_s)


async def _readline_or_stop(reader: asyncio.StreamReader, stop: asyncio.Event) -> bytes:
    read = asyncio.ensure_future(reader.readline())
    halt = asyncio.ensure_future(stop.wait())
    done, pending = await asyncio.wait({read, halt}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    return read.result() if read in done else b""


async def _sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass
