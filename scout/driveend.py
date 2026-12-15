"""Drive-end shutdown (ISC-29, ISC-41, ISC-42).

The drive has ended when GPS has shown no movement for 15 minutes, or when a
radio that was connected this session drops off CI-V. Then a 60 s countdown
starts; any button press cancels it (ISC-41), and so does the truck moving.
It never starts while GPS shows the truck moving faster than 5 mph (ISC-42).

In a garage the GPS fix usually goes away. Time with no fix counts as parked
only if the last fix showed the truck slower than 5 mph, so losing the sky
while driving never starts a countdown.

A drive must have happened first: neither trigger applies until GPS fixes have
shown the truck faster than 5 mph for 10 s running this session, so a Pi on
the bench with its GPS attached never shuts itself down. A parked GPS's speed
jitters (in a window the scout's read up to 4.1 mph in 3 minutes), so one
reading over 5 mph isn't a drive. Any reading over 5 mph still cancels a
countdown and restarts the parked time.
"""

from __future__ import annotations

from dataclasses import dataclass

from scout.geo import MPS_PER_MPH
from scout.position import Fix

PARKED_S = 15 * 60
COUNTDOWN_S = 60
MOVING_MPS = 5 * MPS_PER_MPH
DRIVE_S = 10


@dataclass
class DriveEnd:
    parked_s: float = PARKED_S
    countdown_s: float = COUNTDOWN_S
    moving_mps: float = MOVING_MPS
    _still_since: float | None = None
    _last_speed: float | None = None
    _countdown_ends: float | None = None
    _radio_dropped: bool = False
    _fast_since: float | None = None  # first of the fixes running over 5 mph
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
                self._fast_since = None
            else:
                if self._fast_since is None:
                    self._fast_since = now
                if now - self._fast_since >= DRIVE_S:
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
