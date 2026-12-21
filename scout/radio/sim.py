"""A simulated radio for tests and replays. It records every command
it receives, so a test can prove what was and wasn't sent."""

from __future__ import annotations

from dataclasses import dataclass, field

from scout.radio.driver import Band, MovedOff, RadioBusy, RadioError, RadioState, TuneRequest


@dataclass
class SimulatedRadio:
    tunes: Band | None = Band.B
    reports_tx: bool = True
    link_up: bool = True
    tuned_hz: int = 446_000_000      # what the band Scout tunes is on
    squelch_open: bool = False       # on that band: tune() refuses, as a real driver does
    transmitting: bool = False
    commands: list[tuple[str, object]] = field(default_factory=list)
    tuned: TuneRequest | None = None

    async def poll(self) -> RadioState:
        if not self.link_up:
            return RadioState(link_up=False)
        return RadioState(True, self.transmitting)

    async def tune(self, request: TuneRequest, only_if_there: bool = False) -> None:
        if not self.link_up:
            raise RadioError("no reply from the radio")
        if only_if_there and self.tuned_hz != request.output_hz:
            raise MovedOff(f"it's on {self.tuned_hz} Hz")
        if self.squelch_open:
            raise RadioBusy("the band is receiving a signal")
        self.commands.append(("tune", request))
        self.tuned = request
        self.tuned_hz = request.output_hz

    async def close(self) -> None:
        self.commands.append(("close", None))
