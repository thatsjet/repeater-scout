"""Drive-end shutdown.

The drive has ended when GPS has shown no movement for 15 minutes, or when a
radio that was connected this session stops answering. Then a 60 s countdown
runs, and only the truck moving cancels it. It never starts while GPS shows
the truck moving faster than 5 mph.

In a garage the GPS fix usually goes away. Time with no fix counts as parked
only if the last fix showed the truck slower than 5 mph, so losing the sky
while driving never starts a countdown.

A drive must have happened first: neither trigger applies until GPS fixes have
shown the truck faster than 5 mph for a minute running, and 300 m from where
that minute began, because a GPS indoors can look like it's driving for a few
seconds. Any reading over 5 mph still cancels a countdown and restarts the
parked time.

With a bench position in the config, scout/core.py never asks this at all.
"""

from __future__ import annotations

from dataclasses import dataclass

from scout.geo import MPS_PER_MPH, distance_m
from scout.position import Fix

MOVING_MPS = 5 * MPS_PER_MPH
DRIVE_S = 60
DRIVE_M = 300


@dataclass
class DriveEnd:
    parked_s: float
    countdown_s: float
    _still_since: float | None = None     # when the truck stopped, after a drive
    _dropped_at: float | None = None      # when the radio stopped answering, since the truck last moved
    _last_speed: float | None = None
    _run_from: tuple[float, Fix] | None = None   # when and where the fixes running over 5 mph began
    _moved: bool = False              # has the truck driven this session?

    def radio_dropped(self, now: float) -> None:
        """A radio connected earlier this session stopped answering."""
        if self._dropped_at is None:
            self._dropped_at = now

    def update(self, now: float, fix: Fix | None) -> bool:
        """One tick. True once the drive has ended and the countdown after it has run out."""
        if fix is not None and fix.speed_mps is not None:
            self._last_speed = fix.speed_mps
            if fix.speed_mps < MOVING_MPS:
                self._run_from = None
            else:
                began, start = self._run_from = self._run_from or (now, fix)
                if now - began >= DRIVE_S and distance_m(start.lat, start.lon, fix.lat, fix.lon) >= DRIVE_M:
                    self._moved = True
        if self._last_speed is not None and self._last_speed >= MOVING_MPS:
            self._still_since = self._dropped_at = None   # a radio dropping mid-drive is a fault, not the drive ending
            return False
        if self._last_speed is None or not self._moved:
            return False                      # no drive yet this session: nothing has ended
        if self._still_since is None:
            self._still_since = now
        ended = self._still_since + self.parked_s
        if self._dropped_at is not None:
            ended = min(ended, self._dropped_at)
        return now >= ended + self.countdown_s
