"""A simulated radio for tests and replays (ISC-53). It records every command
it receives, so a test can prove what was and wasn't sent (ISC-30, ISC-31)."""

from __future__ import annotations

from dataclasses import dataclass, field

from scout.radio.driver import Band, MovedOff, RadioError, RadioState, TuneRequest
from scout.radio.profile import ID_5100A, RadioProfile


@dataclass
class SimulatedRadio:
    profile: RadioProfile = ID_5100A
    tunes: Band | None = Band.B
    checks_squelch: bool = False
    reports_tx: bool = True
    link_up: bool = True
    main_hz: int = 146_520_000
    tuned_hz: int = 446_000_000
    squelch_open: bool = False
    transmitting: bool = False
    commands: list[tuple[str, object]] = field(default_factory=list)
    tuned: TuneRequest | None = None

    async def poll(self) -> RadioState:
        if not self.link_up:
            return RadioState(link_up=False)
        return RadioState(True, self.tuned_hz, self.main_hz, self.squelch_open, self.transmitting)

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        if not self.link_up:
            raise RadioError("no reply from the radio")
        if only_if_there and self.tuned_hz != request.output_hz:
            raise MovedOff(f"it's on {self.tuned_hz} Hz")
        self.commands.append(("tune", request))
        self.tuned = request
        self.tuned_hz = request.output_hz

    async def close(self) -> None:
        self.commands.append(("close", None))
