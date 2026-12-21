"""The interface every radio driver implements, and the one request
Repeater Scout ever sends a radio: put the band selected on it on a repeater.

There is deliberately no way to key the transmitter, and no way to select a
band: the operator selects the band to tune on the radio, and nothing else
is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from scout.listings import Ctcss, Dcs, parse_tone
from scout.radio.profile import ListingLike, RadioProfile


@dataclass(frozen=True)
class TuneRequest:
    """Everything a radio needs to put one band on one repeater."""
    output_hz: int
    input_hz: int
    mode: str                        # FM or FM-N
    tone: Ctcss | Dcs | None = None  # what to send: a CTCSS tone, a DCS code, or none
    label: str = ""                  # for logs: "147.250+ Grants Pass"

    @property
    def offset_hz(self) -> int:
        """Input minus output: negative for a minus offset, 0 for simplex."""
        return self.input_hz - self.output_hz


def tune_request(listing: ListingLike, profile: RadioProfile, send_tone: bool, label: str = "") -> TuneRequest:
    """The request that puts a radio with this profile on the listing. Without
    send_tone it carries no tone at all, and the operator can still listen
    for the repeater's ID."""
    mode = profile.mode_for(listing)
    if mode is None:
        raise ValueError(f"{profile.name} can't use the listing on {listing.output_hz} Hz")
    return TuneRequest(listing.output_hz, listing.input_hz, mode, parse_tone(listing.tone_up) if send_tone else None,
                       label)


@dataclass(frozen=True)
class RadioState:
    """What a driver last learned from its radio."""
    link_up: bool
    transmitting: bool | None = None     # None: the radio doesn't report it, or hasn't yet


class RadioDriver(Protocol):
    """One supported radio. Methods are async: a driver talks to real hardware.

    A driver lives as long as the service. It opens its own link, and opens it
    again after a loss, so poll() is the only thing a caller needs to repeat."""

    reports_tx: bool       # False: this radio can't say when it transmits, so nobody can wait for it to stop

    async def poll(self) -> RadioState:
        """Reads the radio's current state; link_up is False when it doesn't answer."""
        ...

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        """Puts the band selected on the radio on the request's repeater.
        Raises RadioError on failure, and RadioBusy, writing nothing, while
        the radio transmits or the band receives a signal. only_if_there:
        puts back a repeater the band may have lost some settings of. It
        raises MovedOff, and writes nothing, when the band isn't on the
        repeater's frequency, and otherwise writes all but the frequency."""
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
