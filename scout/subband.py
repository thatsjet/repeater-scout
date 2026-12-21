"""The controller of the band Scout tunes: the one selected on the radio. The
operator selects it before pressing Tune radio, and the guards apply to
whichever band that is.

A tune from the phone view is the only thing that moves the band. The
repeater goes on it at the next tick unless a guard holds it back, and then
it waits until the guards clear:

- never while the band's squelch is open;
- never within 10 s after a transmission ends, or during one;
- never when the radio fails to say whether either is happening: on doubt,
  do nothing. A radio that has no way to say it's transmitting (reports_tx)
  can't be held to that, and stays tunable;
- never in collect mode, where nothing is sent to a radio.

The driver reads the band's squelch as a tune starts, and refuses the tune
with RadioBusy when the band is receiving. The controller keeps the request
waiting and tries again.

A radio that was off can come back on the same frequency with its tone
switched off. So once a lost link returns, the last repeater's mode, offset
and tone are sent again, behind the same guards, but only if the selected
band is still on its frequency: what you talk on changes only with your
touch.

The controller only ever calls RadioDriver.tune, which can't reach the
transmitter or select a band.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

from scout.radio.driver import MovedOff, RadioBusy, RadioDriver, RadioError, RadioState, TuneRequest

log = logging.getLogger(__name__)
RETRY_BUSY_S = 2.0
RESTORE_TRIES = 3
QUIET_AFTER_TX_S = 10.0


class Outcome(Enum):
    TUNED = "tuned"          # the band is on it
    FAILED = "failed"        # the radio refused or stopped answering


@dataclass
class SubBandController:
    radio: RadioDriver | None
    pending: TuneRequest | None = None
    tuned: TuneRequest | None = None
    _state: RadioState | None = None
    _tx_ended_at: float | None = None
    _busy_until: float = 0.0
    busy_reason: str | None = None
    _restore_tries: int = 0      # above 0: the tuned repeater still has to be put back after a lost link

    def observe(self, state: RadioState, now: float) -> None:
        """Feed every poll result here, so the guards know the TX state."""
        was_tx = bool(self._state and self._state.transmitting)
        if state.transmitting:
            self._tx_ended_at = None
        elif was_tx:
            self._tx_ended_at = now
        self._state = state

    def blocked(self, now: float) -> str | None:
        """Why the band can't be retuned right now, or None if it can."""
        s = self._state
        if self.radio is None or s is None or not s.link_up:
            return "no radio"
        if s.transmitting is None and self.radio.reports_tx:
            return "radio state unknown"
        if s.transmitting:
            return "transmitting"
        if self._tx_ended_at is not None and now - self._tx_ended_at < QUIET_AFTER_TX_S:
            return "just transmitted"
        if now < self._busy_until:
            return self.busy_reason or "band busy"    # the radio refused a moment ago: wait before asking again
        return None

    def queue(self, request: TuneRequest) -> None:
        """The operator asked for this repeater, in place of any still waiting.
        With no radio answering, nothing waits."""
        up = self.radio is not None and self._state is not None and self._state.link_up
        self.pending = request if up else None

    def cancel(self) -> None:
        """Drops a waiting retune."""
        self.pending = None

    def link_returned(self) -> None:
        """The radio answers again after a loss. It may have been off, so the
        repeater it was on has to be put back in full."""
        if self.tuned is not None:
            self._restore_tries = RESTORE_TRIES

    async def tick(self, now: float) -> Outcome | None:
        """Tunes a waiting request once nothing blocks it. Returns TUNED when
        it did, or FAILED when the radio refused. Putting a repeater back after
        a lost link returns None when it works: nothing the operator did."""
        if self.blocked(now) is not None:
            return None
        if self.pending is None:
            return await self._restore(now) if self._restore_tries else None
        request, self.pending = self.pending, None
        try:
            await self.radio.tune(request)
        except RadioBusy as e:
            self.pending = request                    # still wanted: try again once it passes
            self._wait(now, e.reason)
            return None
        except RadioError as e:
            log.warning("tuning %s failed: %s", request.label or request.output_hz, e)
            return Outcome.FAILED
        self.tuned, self._restore_tries = request, 0
        return Outcome.TUNED

    async def _restore(self, now: float) -> Outcome | None:
        name = self.tuned.label or self.tuned.output_hz
        try:
            await self.radio.tune(self.tuned, only_if_there=True)
        except MovedOff:
            log.info("you've moved off %s, so it isn't put back", name)
            self._restore_tries = 0
            return None
        except RadioBusy as e:
            self._wait(now, e.reason)
            return None
        except RadioError as e:
            self._restore_tries -= 1
            self._wait(now, "band busy")
            log.warning("putting %s back failed, %d tries left: %s", name, self._restore_tries, e)
            return None if self._restore_tries else Outcome.FAILED
        self._restore_tries = 0
        log.info("the radio's link is back, and so is %s", name)
        return None

    def _wait(self, now: float, reason: str) -> None:
        self._busy_until, self.busy_reason = now + RETRY_BUSY_S, reason
