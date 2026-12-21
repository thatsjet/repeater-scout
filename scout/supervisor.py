"""The mode supervisor: collect mode with no radio, full mode when the radio
answers, and the switch between them without a restart.

Every tick it polls the radio, if the config names one. The driver opens its
own link and opens it again after a loss, so the cable may be plugged in at
any time. It's the same driver all session: a Bluetooth radio's serial service
jams when its link is opened and closed over and over. The radio counts as
gone when it hasn't answered for 5 s. Each tick returns its events, radio
connected and radio lost. A driver that raises counts as a lost link: a
radio problem never stops the service.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from scout.radio.driver import RadioDriver, RadioState
from scout.state import Mode

log = logging.getLogger(__name__)
LOST_AFTER_S = 5.0


@dataclass
class ModeSupervisor:
    driver: RadioDriver | None
    lost_after_s: float = LOST_AFTER_S
    mode: Mode = Mode.COLLECT
    last_state: RadioState = field(default_factory=lambda: RadioState(link_up=False))
    _last_ok: float | None = None

    async def tick(self, now: float) -> list[str]:
        """One check. Returns events: "radio_connected", "radio_lost"."""
        events: list[str] = []
        if self.driver is not None:
            try:
                self.last_state = await self.driver.poll()
            except Exception as e:  # noqa: BLE001 - a pulled cable can raise anything
                log.debug("radio poll failed: %s", e)
                self.last_state = RadioState(link_up=False)
            if self.last_state.link_up:
                self._last_ok = now
                if self.mode is Mode.COLLECT:
                    self.mode = Mode.FULL
                    events.append("radio_connected")
            elif self.mode is Mode.FULL and (self._last_ok is None or now - self._last_ok >= self.lost_after_s):
                self.mode = Mode.COLLECT
                events.append("radio_lost")
        return events

    async def close(self) -> None:
        """Closes the radio's link when the service stops."""
        if self.driver is not None:
            try:
                await self.driver.close()
            except Exception as e:  # noqa: BLE001
                log.debug("closing the radio failed: %s", e)
