"""The mode supervisor (ISC-7, ISC-51, ISC-52): collect mode with no radio,
full mode when the radio answers, and the switch between them without a
restart.

Every tick it polls the radio, if the config names one. The driver opens its
own link and opens it again after a loss, so the cable may be plugged in at
any time. It's the same driver all session: a Bluetooth radio's serial service
jams when its link is opened and closed over and over. The radio counts as
gone when it hasn't answered for 5 s (ISC-7). The events it returns are
announced once each: no radio at start (ISC-51), radio connected, radio lost.
A driver that raises counts as a lost link: a radio problem never stops the
service (ISC-7).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from scout.radio.driver import RadioDriver, RadioState
from scout.state import Link, Mode

log = logging.getLogger(__name__)
LOST_AFTER_S = 5.0
START_GRACE_S = 10.0     # how long a radio may take to answer before it's announced as missing


@dataclass
class ModeSupervisor:
    driver: RadioDriver | None
    lost_after_s: float = LOST_AFTER_S
    start_grace_s: float = START_GRACE_S
    mode: Mode = Mode.COLLECT
    link: Link = Link.NONE
    ever_connected: bool = False
    last_state: RadioState = field(default_factory=lambda: RadioState(link_up=False))
    _last_ok: float | None = None
    _started: float | None = None
    _announced_none: bool = False

    async def tick(self, now: float) -> list[str]:
        """One check. Returns events: "no_radio", "radio_connected", "radio_lost"."""
        events: list[str] = []
        if self._started is None:
            self._started = now
        if self.driver is not None:
            try:
                self.last_state = await self.driver.poll()
            except Exception as e:  # noqa: BLE001 - a pulled cable can raise anything
                log.debug("radio poll failed: %s", e)
                self.last_state = RadioState(link_up=False)
            if self.last_state.link_up:
                self._last_ok = now
                if self.mode is Mode.COLLECT:
                    self.mode, self.link, self.ever_connected = Mode.FULL, Link.OK, True
                    events.append("radio_connected")
            elif self.mode is Mode.FULL and (self._last_ok is None or now - self._last_ok >= self.lost_after_s):
                self.mode, self.link = Mode.COLLECT, Link.LOST
                events.append("radio_lost")
        missing = self.driver is None or now - self._started >= self.start_grace_s
        if missing and not self.ever_connected and not self._announced_none:
            self._announced_none = True
            events.append("no_radio")
        return events

    async def close(self) -> None:
        """Closes the radio's link when the service stops."""
        if self.driver is not None:
            try:
                await self.driver.close()
            except Exception as e:  # noqa: BLE001
                log.debug("closing the radio failed: %s", e)
