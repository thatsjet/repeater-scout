"""The interface every radio driver implements (ISC-67), and the one request
Repeater Scout ever sends a radio: put a band on a repeater.

There is deliberately no way to key the transmitter (ISC-30), and no way for a
caller to pick the band: the operator's config does that once, when the driver
is made (ISC-84). The other band is never written (ISC-31).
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
    mode: str                        # FM, FM-N or DV (others as drivers add them)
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


class ToneNotConfirmed(Exception):
    """Raised by tune_request() when asked to send a tone that isn't confirmed."""


def tune_request(listing: ListingLike, profile: RadioProfile, tone_confirmed: bool,
                 label: str = "", operator_pick: bool = False) -> TuneRequest:
    """The request that puts a radio with this profile on the listing.

    tone_confirmed says whether the repeater's ID or decoded tone matched this
    listing (ISC-18). Without that, the request carries no tone at all: a
    frequency match alone never writes a tone (ISC-32), and the operator can
    still listen for the repeater's ID. operator_pick is the exception: the
    operator chose this repeater on the phone's map, so its listed tone goes
    out, shown as unconfirmed (ISC-78).
    """
    mode = profile.mode_for(listing)
    if mode is None:
        raise ValueError(f"{profile.name} can't use the listing on {listing.output_hz} Hz")
    input_hz = getattr(listing, "input_hz")
    if mode == "DV":
        return TuneRequest(listing.output_hz, input_hz, mode,
                           dv_rpt1=getattr(listing, "dstar_repeater", None),
                           dv_rpt2=getattr(listing, "dstar_gateway", None), label=label)
    tone = getattr(listing, "tone_up", None) if tone_confirmed or operator_pick else None
    ctcss = float(tone) if tone and _CTCSS.fullmatch(tone) else None
    dcs = m.group(1) if tone and (m := _DCS.fullmatch(tone)) else None
    return TuneRequest(listing.output_hz, input_hz, mode, ctcss_hz=ctcss, dcs_code=dcs, label=label)


@dataclass(frozen=True)
class RadioState:
    """What a driver last learned from its radio. None means the radio
    doesn't report it, or hasn't yet."""
    link_up: bool
    tuned_hz: int | None = None          # the band Accept tunes, as last read
    main_hz: int | None = None           # the selected band, which is the one you talk on
    squelch_open: bool | None = None     # on the band Accept tunes
    transmitting: bool | None = None


class RadioDriver(Protocol):
    """One supported radio. Methods are async: a driver talks to real hardware.

    A driver lives as long as the service. It opens its own link, and opens it
    again after a loss, so poll() is the only thing a caller needs to repeat."""

    profile: RadioProfile
    tunes: Band | None     # the band Accept tunes, whichever one you're on; None: the radio has only one
    checks_squelch: bool   # tune() itself refuses while the band receives, so poll() needn't know (ISC-8)
    reports_tx: bool       # False: this radio can't say when it transmits, so nobody can wait for it to stop

    async def poll(self) -> RadioState:
        """Reads the radio's current state; link_up is False when it doesn't answer."""
        ...

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        """Puts the band the operator chose on the request's repeater. Raises
        RadioError on failure. only_if_there: raises MovedOff, and writes
        nothing, when that band isn't on the repeater's frequency already."""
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
