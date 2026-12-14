"""The Sub band controller (ISC-8, ISC-9, ISC-11, ISC-28, ISC-31, ISC-55).

Accept is the only thing that moves Sub (the approved G1 design). An accepted
repeater goes on Sub at once unless a guard holds it back, and then it waits
as "not yet" until the guards clear or Skip cancels it:

- never while Sub's squelch is open (ISC-8);
- never within 10 s after a transmission ends, or during one (ISC-9);
- never when the radio can't say whether either is happening: on doubt,
  do nothing (the "fail quiet and safe" principle);
- never in collect mode, where no button sends anything to a radio (ISC-55).

Some radios can only read Sub's squelch in the middle of a tune (the
ID-5100A). Their drivers set checks_sub_squelch and refuse the tune with
RadioBusy when Sub is receiving; the controller then keeps the request
waiting and tries again, so the rule holds either way.

The controller only ever calls RadioDriver.tune_sub, which can't reach the
Main band (ISC-31) or the transmitter (ISC-30).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from scout.radio.driver import RadioBusy, RadioDriver, RadioError, RadioState, TuneRequest

RETRY_BUSY_S = 2.0

QUIET_AFTER_TX_S = 10.0


class Outcome(Enum):
    TUNED = "tuned"          # Sub is on it: buzz one short
    NOT_YET = "not_yet"      # waiting for the guards: buzz one long
    NO_RADIO = "no_radio"    # collect mode, or the link is down: nothing sent
    FAILED = "failed"        # the radio refused or stopped answering


@dataclass
class SubBandController:
    radio: RadioDriver | None
    quiet_after_tx_s: float = QUIET_AFTER_TX_S
    pending: TuneRequest | None = None
    tuned: TuneRequest | None = None
    _state: RadioState | None = None
    _tx_ended_at: float | None = None
    _busy_until: float = 0.0
    busy_reason: str | None = None

    def observe(self, state: RadioState, now: float) -> None:
        """Feed every poll result here, so the guards know squelch and TX state."""
        was_tx = bool(self._state and self._state.transmitting)
        if state.transmitting:
            self._tx_ended_at = None
        elif was_tx:
            self._tx_ended_at = now
        self._state = state

    def blocked(self, now: float) -> str | None:
        """Why Sub can't be retuned right now, or None if it can."""
        s = self._state
        if self.radio is None or s is None or not s.link_up:
            return "no radio"
        squelch_checked_on_tune = getattr(self.radio, "checks_sub_squelch", False)
        if s.transmitting is None or (s.sub_squelch_open is None and not squelch_checked_on_tune):
            return "radio state unknown"
        if s.transmitting:
            return "transmitting"
        if self._tx_ended_at is not None and now - self._tx_ended_at < self.quiet_after_tx_s:
            return "just transmitted"
        if s.sub_squelch_open:
            return "sub busy"
        if now < self._busy_until:
            return self.busy_reason or "sub busy"     # the radio refused a moment ago: wait before asking again
        return None

    async def accept(self, request: TuneRequest, now: float) -> Outcome:
        """The operator pressed Accept on a proposal."""
        if self.radio is None or self._state is None or not self._state.link_up:
            return Outcome.NO_RADIO
        self.pending = request
        return await self.tick(now) or Outcome.NOT_YET

    def cancel(self) -> None:
        """Skip, or the proposal went away: drop a waiting retune."""
        self.pending = None

    async def tick(self, now: float) -> Outcome | None:
        """Tunes a waiting request once nothing blocks it. Returns TUNED when it did."""
        if self.pending is None or self.blocked(now) is not None:
            return None
        request, self.pending = self.pending, None
        try:
            await self.radio.tune_sub(request)
        except RadioBusy as e:
            self.pending = request                    # still wanted: try again once it passes
            self._busy_until = now + RETRY_BUSY_S
            self.busy_reason = e.reason
            return None
        except RadioError:
            return Outcome.FAILED
        self.tuned = request
        return Outcome.TUNED
