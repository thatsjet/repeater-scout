"""The controller of the band Accept tunes (ISC-8, ISC-9, ISC-11, ISC-28,
ISC-31, ISC-55, ISC-85). That's always the same band, B unless the config's
accept_tunes says "A", whichever one you're on (ISC-84). A radio with one band
has that one tuned. The guards apply to whichever it is.

Accept is the only thing that moves the band (the approved G1 design). An
accepted repeater goes on it at once unless a guard holds it back, and then it
waits as "not yet" until the guards clear or Skip cancels it:

- never while the band's squelch is open (ISC-8);
- never within 10 s after a transmission ends, or during one (ISC-9);
- never when the radio fails to say whether either is happening: on doubt,
  do nothing (the "fail quiet and safe" principle). A radio that has no way to
  say it's transmitting (reports_tx) can't be held to that, and stays tunable;
- never in collect mode, where no button sends anything to a radio (ISC-55).

Some radios can only read the band's squelch in the middle of a tune (the
ID-5100A). Their drivers set checks_squelch and refuse the tune with RadioBusy
when the band is receiving; the controller then keeps the request waiting and
tries again, so the rule holds either way.

A radio that was off can come back with its tone switched off. So once a lost
link returns, the last repeater tuned is put back in full, behind the same
guards (ISC-85). On A, or a radio's only band, that happens only if the band
is still on the repeater's frequency: what you talk on changes only with your
touch.

The controller only ever calls RadioDriver.tune, which can't reach the
transmitter (ISC-30) or a band the config didn't choose (ISC-31).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

from scout.radio.driver import Band, MovedOff, RadioBusy, RadioDriver, RadioError, RadioState, TuneRequest

log = logging.getLogger(__name__)
RETRY_BUSY_S = 2.0
RESTORE_TRIES = 3
QUIET_AFTER_TX_S = 10.0


class Outcome(Enum):
    TUNED = "tuned"          # the band is on it: buzz one short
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
    _restore_tries: int = 0      # above 0: the tuned repeater still has to be put back after a lost link

    @property
    def band(self) -> str:
        """The band Accept tunes, as the screens name it: "Tune B", "On B now"."""
        tunes = Band.B if self.radio is None else self.radio.tunes
        return "channel" if tunes is None else tunes.value

    def observe(self, state: RadioState, now: float) -> None:
        """Feed every poll result here, so the guards know squelch and TX state."""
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
        if (s.transmitting is None and self.radio.reports_tx) or (
                s.squelch_open is None and not self.radio.checks_squelch):
            return "radio state unknown"
        if s.transmitting:
            return "transmitting"
        if self._tx_ended_at is not None and now - self._tx_ended_at < self.quiet_after_tx_s:
            return "just transmitted"
        if s.squelch_open:
            return "band busy"
        if now < self._busy_until:
            return self.busy_reason or "band busy"    # the radio refused a moment ago: wait before asking again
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
            await self.radio.tune(self.tuned, only_if_there=self.radio.tunes is not Band.B)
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
