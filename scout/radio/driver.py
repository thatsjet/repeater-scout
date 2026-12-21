"""The interface every radio driver implements, and the one request
Repeater Scout ever sends a radio: put a band on a repeater.

There is deliberately no way to key the transmitter, and no way for a
caller to pick the band: the operator's config does that once, when the driver
is made. The other band is never written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from scout.radio.profile import ListingLike, RadioProfile

_CTCSS = re.compile(r"\d{2,3}\.\d")
_DCS = re.compile(r"D([0-7]{3})")


class Band(Enum):
    """A radio's two bands, as most radios' own screens name them. Where a
    radio says Main and Sub, A is Main."""
    A = "A"
    B = "B"

    @property
    def other(self) -> Band:
        return Band.B if self is Band.A else Band.A


@dataclass(frozen=True)
class TuneRequest:
    """Everything a radio needs to put one band on one repeater."""
    output_hz: int
    input_hz: int
    mode: str                        # FM, FM-N or DV
    ctcss_hz: float | None = None    # tone to send (TONE mode); None sends no CTCSS
    dcs_code: str | None = None      # DCS code to send, such as "023"
    dv_rpt1: str | None = None       # D-STAR: the repeater's callsign and module, "W7ABC  B"
    dv_rpt2: str | None = None       # D-STAR: its gateway, "W7ABC  G"
    label: str = ""                  # for logs: "147.250+ Grants Pass"

    @property
    def offset_hz(self) -> int:
        """Input minus output: negative for a minus offset, 0 for simplex."""
        return self.input_hz - self.output_hz

    def __post_init__(self) -> None:
        if self.ctcss_hz is not None and self.dcs_code is not None:
            raise ValueError("a tune request carries a CTCSS tone or a DCS code, not both")
        if self.mode == "DV" and (self.ctcss_hz is not None or self.dcs_code is not None):
            raise ValueError("a D-STAR tune request carries no tone")


def tune_request(listing: ListingLike, profile: RadioProfile, send_tone: bool, label: str = "") -> TuneRequest:
    """The request that puts a radio with this profile on the listing. Without
    send_tone it carries no tone at all, and the operator can still listen
    for the repeater's ID."""
    mode = profile.mode_for(listing)
    if mode is None:
        raise ValueError(f"{profile.name} can't use the listing on {listing.output_hz} Hz")
    if mode == "DV":
        return TuneRequest(listing.output_hz, listing.input_hz, mode, dv_rpt1=listing.dstar_repeater,
                           dv_rpt2=listing.dstar_gateway, label=label)
    tone = listing.tone_up if send_tone else None
    ctcss = float(tone) if tone and _CTCSS.fullmatch(tone) else None
    dcs = m.group(1) if tone and (m := _DCS.fullmatch(tone)) else None
    return TuneRequest(listing.output_hz, listing.input_hz, mode, ctcss_hz=ctcss, dcs_code=dcs, label=label)


@dataclass(frozen=True)
class RadioState:
    """What a driver last learned from its radio."""
    link_up: bool
    transmitting: bool | None = None     # None: the radio doesn't report it, or hasn't yet


class RadioDriver(Protocol):
    """One supported radio. Methods are async: a driver talks to real hardware.

    A driver lives as long as the service. It opens its own link, and opens it
    again after a loss, so poll() is the only thing a caller needs to repeat."""

    tunes: Band | None     # the band Scout tunes, whichever one you're on; None: the radio has only one
    reports_tx: bool       # False: this radio can't say when it transmits, so nobody can wait for it to stop

    async def poll(self) -> RadioState:
        """Reads the radio's current state; link_up is False when it doesn't answer."""
        ...

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        """Puts the band the operator chose on the request's repeater. Raises
        RadioError on failure, and RadioBusy, writing nothing, while the radio
        transmits or that band receives a signal. only_if_there: raises
        MovedOff, and writes nothing, when that band isn't on the repeater's
        frequency already."""
        ...

    async def close(self) -> None:
        ...


class RadioError(Exception):
    """The radio didn't do what was asked: no reply, a NAK, or a lost link."""


class NoReply(RadioError):
    """The radio didn't answer in time, or the link to it failed."""


class Rejected(RadioError):
    """The radio refused the command, or doesn't have it."""


class MovedOff(RadioError):
    """The band isn't on the frequency it was expected on: the operator moved it."""


class RadioBusy(RadioError):
    """The radio refused for now: it's transmitting, or the band is receiving a
    signal. The same request can be tried again once that passes."""

    def __init__(self, message: str, reason: str = "band busy"):
        super().__init__(message)
        self.reason = reason          # "transmitting" or "band busy"
