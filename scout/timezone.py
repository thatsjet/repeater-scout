"""Keeps the Pi on the time zone it's driving through, with no internet.

The GPS says where the Pi is, and scout/borders/time-zones.json.gz says which
zone that is. The Pi's own zone rules then handle daylight saving time by date:
America/Denver moves its clocks and America/Phoenix doesn't. The log keeps UTC
either way; the zone decides the dates Scout shows and the times in the journal.

tools/build_time_zones.py makes the border file.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import os
import time
from itertools import accumulate
from pathlib import Path
from typing import Awaitable, Callable

from scout.position import PositionService, sleep_or_stop

BORDERS = Path(__file__).with_name("borders") / "time-zones.json.gz"
CHECK_S = 30.0
log = logging.getLogger(__name__)


class Zones:
    """The world's time zones on land and close to shore. Each is a list of
    rings, and a point in an odd number of a zone's rings is in that zone, so
    a hole is just one more ring."""

    def __init__(self, path: Path = BORDERS):
        with gzip.open(path, "rt") as f:
            data = json.load(f)
        self._per_degree = data["per_degree"]
        self._rings = []
        for name, rings in data["zones"].items():
            for steps_x, steps_y in rings:
                xs, ys = list(accumulate(steps_x)), list(accumulate(steps_y))
                self._rings.append((name, min(xs), max(xs), min(ys), max(ys), xs, ys))

    def at(self, lat: float, lon: float) -> str | None:
        """The zone's name, such as America/Phoenix, or None out at sea."""
        x, y = lon * self._per_degree, lat * self._per_degree
        inside: set[str] = set()
        for name, west, east, south, north, xs, ys in self._rings:
            if west <= x <= east and south <= y <= north and _encloses(xs, ys, x, y):
                inside ^= {name}
        return min(inside, default=None)


def _encloses(xs: list[int], ys: list[int], x: float, y: float) -> bool:
    odd = False
    x1, y1 = xs[-1], ys[-1]
    for x2, y2 in zip(xs, ys):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            odd = not odd
        x1, y1 = x2, y2
    return odd


def system_zone() -> str | None:
    """The zone the Pi is set to, or None if it doesn't say."""
    try:
        return os.readlink("/etc/localtime").partition("zoneinfo/")[2] or None
    except OSError:
        return None


async def set_system_zone(zone: str) -> None:
    """Sets the Pi's zone, for every program on it. Raises OSError if it can't."""
    process = await asyncio.create_subprocess_exec(
        "timedatectl", "--no-ask-password", "set-timezone", zone,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await process.communicate()
    if process.returncode:
        raise OSError(err.decode(errors="replace").strip() or f"timedatectl exited {process.returncode}")
    time.tzset()               # this program read the old zone when it started


async def follow_time_zone(position: PositionService, stop: asyncio.Event, *, zones: Zones | None = None,
                           current: Callable[[], str | None] = system_zone,
                           switch: Callable[[str], Awaitable[None]] = set_system_zone,
                           check_s: float = CHECK_S) -> None:
    """Switches the Pi's zone once two checks in a row put it in the same new
    one, so a fix that strays over a border changes nothing. With no GPS fix
    the zone stays as it was. A zone the Pi refuses isn't tried again until
    the service restarts."""
    zones = zones or Zones()
    seen, refused = None, set()
    while not stop.is_set():
        fix = position.current()
        zone = None if fix is None or fix.bench else zones.at(fix.lat, fix.lon)
        if zone is not None and zone == seen and zone != current() and zone not in refused:
            try:
                await switch(zone)
            except OSError as e:
                refused.add(zone)
                log.warning("couldn't set the time zone to %s (%s); running pi/scout-install.sh again "
                            "gives Scout permission", zone, e)
            else:
                log.info("the time zone is now %s", zone)
        seen = zone
        await sleep_or_stop(stop, check_s)
