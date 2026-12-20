"""Drive-end shutdown (ISC-29, ISC-41, ISC-42).

The drive has ended when GPS has shown no movement for 15 minutes, or when a
radio that was connected this session drops off CI-V. Then a 60 s countdown
starts; any button press cancels it (ISC-41), and so does the truck moving.
It never starts while GPS shows the truck moving faster than 5 mph (ISC-42).

In a garage the GPS fix usually goes away. Time with no fix counts as parked
only if the last fix showed the truck slower than 5 mph, so losing the sky
while driving never starts a countdown.

A drive must have happened first: neither trigger applies until GPS fixes have
shown the truck faster than 5 mph for a minute running, and 300 m from where
that minute began. A GPS indoors can look like it's driving for a few seconds:
on 2026-12-20 a jump of 73 m in a window passed the old test, 10 s over 5 mph,
and the scout shut itself down on the bench 16 minutes later. Any reading over
5 mph still cancels a countdown and restarts the parked time.

With a bench position in the config, scout/core.py never asks this at all.
"""

from __future__ import annotations

from dataclasses import dataclass

from scout.geo import MPS_PER_MPH, distance_m
from scout.position import Fix

PARKED_S = 15 * 60
COUNTDOWN_S = 60
MOVING_MPS = 5 * MPS_PER_MPH
DRIVE_S = 60
DRIVE_M = 300


@dataclass
class DriveEnd:
    parked_s: float = PARKED_S
    countdown_s: float = COUNTDOWN_S
    moving_mps: float = MOVING_MPS
    _still_since: float | None = None
    _last_speed: float | None = None
    _countdown_ends: float | None = None
    _radio_dropped: bool = False
    _run_from: tuple[float, Fix] | None = None   # when and where the fixes running over 5 mph began
    _moved: bool = False              # has the truck driven this session?
    reason: str | None = None

    def radio_dropped(self) -> None:
        """A radio connected earlier this session stopped answering."""
        self._radio_dropped = True

    def cancel(self, now: float) -> None:
        """Any button press (ISC-41). Parked time starts over."""
        self._countdown_ends = None
        self._radio_dropped = False
        self._still_since = now
        self.reason = None

    @property
    def counting(self) -> bool:
        return self._countdown_ends is not None

    def update(self, now: float, fix: Fix | None) -> str | None:
        """One tick. Returns "countdown" when the countdown starts, "halt" when
        it reaches zero, "cancelled" when movement cancels it, else None."""
        if fix is not None and fix.speed_mps is not None:
            self._last_speed = fix.speed_mps
            if fix.speed_mps < self.moving_mps:
                self._run_from = None
            else:
                began, start = self._run_from = self._run_from or (now, fix)
                if now - began >= DRIVE_S and distance_m(start.lat, start.lon, fix.lat, fix.lon) >= DRIVE_M:
                    self._moved = True
        moving = self._last_speed is not None and self._last_speed >= self.moving_mps
        if moving:
            self._still_since = None
            self._radio_dropped = False       # a radio dropping mid-drive is a fault, not the drive ending
            if self.counting:
                self._countdown_ends, self.reason = None, None
                return "cancelled"
            return None
        if self._last_speed is None or not self._moved:
            return None                       # no drive yet this session: nothing has ended
        if self._still_since is None:
            self._still_since = now
        if self.counting:
            if now >= self._countdown_ends:
                self._countdown_ends = None
                return "halt"
            return None
        if self._radio_dropped:
            self.reason = "radio"
        elif now - self._still_since >= self.parked_s:
            self.reason = "parked"
        else:
            return None
        self._countdown_ends = now + self.countdown_s
        return "countdown"

    def remaining(self, now: float) -> int | None:
        if self._countdown_ends is None:
            return None
        return max(0, int(round(self._countdown_ends - now)))
