"""A simulated radio for tests and replays (ISC-53). It records every command
it receives, so a test can prove what was and wasn't sent (ISC-30, ISC-31)."""

from __future__ import annotations

from dataclasses import dataclass, field

from scout.radio.driver import RadioError, RadioState, TuneRequest
from scout.radio.profile import ID_5100A, RadioProfile


@dataclass
class SimulatedRadio:
    profile: RadioProfile = ID_5100A
    link_up: bool = True
    main_hz: int = 146_520_000
    sub_hz: int = 446_000_000
    sub_squelch_open: bool = False
    transmitting: bool = False
    commands: list[tuple[str, object]] = field(default_factory=list)
    sub: TuneRequest | None = None

    async def poll(self) -> RadioState:
        if not self.link_up:
            return RadioState(link_up=False)
        return RadioState(True, self.sub_hz, self.main_hz, self.sub_squelch_open, self.transmitting)

    async def tune_sub(self, request: TuneRequest) -> None:
        if not self.link_up:
            raise RadioError("no reply from the radio")
        self.commands.append(("tune_sub", request))
        self.sub = request
        self.sub_hz = request.output_hz

    async def close(self) -> None:
        self.commands.append(("close", None))
