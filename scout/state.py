"""What Repeater Scout is doing right now, in one immutable snapshot. The head
unit and the phone view both draw from a ScoutState; neither reaches into the
rest of the program. The phases map one to one onto the screens in the
approved G1 design pack (Direction A)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Phase(Enum):
    STARTING = "starting"            # listings, SDR, radio and GPS coming up
    WATCHING = "watching"            # nothing better ahead
    PROPOSING = "proposing"          # a repeater ahead is proposed (Accept pulses)
    NOT_YET = "not_yet"              # accepted, waiting for the band to be quiet (ISC-8, ISC-9)
    TUNED = "tuned"                  # the band just went to the accepted repeater (a few seconds)
    NO_POSITION = "no_position"      # GPS fix older than 30 s (ISC-12)
    COUNTDOWN = "countdown"          # drive-end countdown; any button cancels (ISC-29, ISC-41)
    SHUTTING_DOWN = "shutting_down"  # halting; the screen goes dark when it's safe


class Mode(Enum):
    COLLECT = "collect"              # no radio: listen, confirm, log, propose for hand tuning
    FULL = "full"                    # radio answering: Accept tunes it


class Link(Enum):
    OK = "ok"
    NONE = "none"                    # no radio this session (collect mode)
    LOST = "lost"                    # it was there and stopped answering (ISC-7)


class Sdr(Enum):
    OK = "ok"
    NONE = "none"                    # no SDR plugged in
    BLINDED = "blinded"              # a nearby transmission is clipping it (ISC-56)
    FAULT = "fault"


@dataclass(frozen=True)
class Target:
    """One repeater ahead, as the operator sees it."""
    listing_id: int
    output_hz: int
    input_hz: int
    mode: str                        # what the radio would use: FM, FM-N, DV
    tone: str | None                 # as listed: "136.5", "D023"; None for no tone
    tone_confirmed: bool             # ID or decoded tone matched this listing (ISC-18)
    name: str                        # RepeaterBook's location, "Grants Pass"
    callsign: str | None
    dv_rpt1: str | None
    lat: float
    lon: float
    distance_m: float | None         # None with no position
    heard_trips: int                 # trips on which it was heard
    trips: int                       # trips that passed through its coverage
    last_heard: str | None           # date it was last heard, ISO 8601; None if never
    tone_set_unconfirmed: bool = False  # the operator picked it on the phone's map: its listed tone went out unconfirmed (ISC-78)

    @property
    def offset_sign(self) -> str:
        d = self.input_hz - self.output_hz
        return "+" if d > 0 else "−" if d < 0 else ""


@dataclass(frozen=True)
class Health:
    gps_fix_age_s: float | None      # None: no fix since start
    radio: Link
    sdr: Sdr
    radio_name: str | None = None    # "ID-5100A" when one answers
    gps_bench: bool = False          # the position is the configured bench position, not a fix


@dataclass(frozen=True)
class NearbySite:
    """A listed repeater the truck is in range of, for the phone view's map."""
    listing_id: int
    lat: float
    lon: float
    output_hz: int
    name: str
    heard: bool        # heard on this pass, as the pass tracker counts heard (ISC-21), or on an earlier trip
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
    same_frequency: tuple[Target, ...] = ()   # other listings on the proposal's frequency (ISC-19)
    more_candidates: int = 0                  # how many Skip could step through
    targets_ahead: tuple[Target, ...] = ()    # nearest first, for the phone view and "next up"
    position: Position | None = None
    countdown_s: int | None = None
    quiet: bool = False                       # Quiet is on (ISC-70)
    night: bool = False                       # between sunset and sunrise (ISC-47)
    not_yet_reason: str | None = None         # "band busy" or "just transmitted"
    band: str = "Sub"                         # the band Accept tunes: "Main" if the operator chose it, or has only one
    listings_count: int = 0
    nearby: tuple[NearbySite, ...] = ()       # every listing in range, for the phone view's map
    notes: dict = field(default_factory=dict) # anything else a screen may show, by name
