"""What Repeater Scout is doing right now, in one immutable snapshot. The phone
view draws from a ScoutState and never reaches into the rest of the program."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Phase(Enum):
    STARTING = "starting"            # listings, SDR, radio and GPS coming up
    WATCHING = "watching"            # nothing better ahead
    PROPOSING = "proposing"          # a repeater ahead is proposed
    NOT_YET = "not_yet"              # a tune waiting for the band to be quiet
    TUNED = "tuned"                  # the band just went to the picked repeater (a few seconds)
    NO_POSITION = "no_position"      # GPS fix older than 30 s
    COUNTDOWN = "countdown"          # drive-end countdown; only the truck moving cancels it
    SHUTTING_DOWN = "shutting_down"  # halting


class Mode(Enum):
    COLLECT = "collect"              # no radio: listen, confirm, log, propose for hand tuning
    FULL = "full"                    # radio answering: the phone's Tune button tunes it


@dataclass(frozen=True)
class Target:
    """One repeater ahead, as the operator sees it."""
    listing_id: int
    output_hz: int
    input_hz: int
    mode: str                        # what the radio would use: FM, FM-N, DV
    tone: str | None                 # as listed: "136.5", "D023"; None for no tone
    tone_confirmed: bool             # ID or decoded tone matched this listing
    name: str                        # RepeaterBook's location, "Grants Pass"
    lat: float
    lon: float
    distance_m: float | None         # None with no position
    last_heard: str | None           # date it was last heard, ISO 8601; None if never
    tone_set_unconfirmed: bool = False  # the operator picked it on the phone's map: its listed tone went out unconfirmed
    callsign: str | None = None      # None when RepeaterBook lists none

    @property
    def offset_sign(self) -> str:
        d = self.input_hz - self.output_hz
        return "+" if d > 0 else "−" if d < 0 else ""


@dataclass(frozen=True)
class Health:
    gps_fix_age_s: float | None      # None: no fix since start
    gps_bench: bool = False          # the position is the configured bench position, not a fix


@dataclass(frozen=True)
class NearbySite:
    """A listed repeater the truck is in range of, for the phone view's map."""
    listing_id: int
    lat: float
    lon: float
    output_hz: int
    name: str
    heard: bool        # heard on this pass, as the pass tracker counts heard, or on an earlier trip
    input_hz: int = 0
    tone: str | None = None
    mode: str = "FM"
    callsign: str | None = None
    last_heard: str | None = None   # the last earlier trip it was heard on, ISO 8601 date
    heard_now: bool = False         # heard this session
    times_heard: int = 0            # separate signals on its output, every trip (liveness.TimesHeard)

    @property
    def offset_sign(self) -> str:
        d = self.input_hz - self.output_hz
        return "+" if d > 0 else "−" if d < 0 else ""


@dataclass(frozen=True)
class Position:
    lat: float
    lon: float
    speed_mps: float | None
    track_deg: float | None


@dataclass(frozen=True)
class ScoutState:
    phase: Phase
    mode: Mode
    health: Health
    proposal: Target | None = None
    targets_ahead: tuple[Target, ...] = ()    # nearest first
    position: Position | None = None
    not_yet_reason: str | None = None         # "band busy" or "just transmitted"
    band: str = "B"                           # the band Scout tunes: "A", "B", or "channel" on a radio with only one
    nearby: tuple[NearbySite, ...] = ()       # every listing in range, for the phone view's map
