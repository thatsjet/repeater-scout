"""Listening for confirmation (ISC-15 to ISC-17, ISC-66): turns a heard
carrier into an ID or tone match.

After each sweep, a carrier on a listing not yet confirmed this session gets
a closer listen: the SDR stays on that one channel for a few seconds, and
the confirmer (scout/confirm.py) checks the IQ for a CTCSS tone, a CW ID, a
voice ID or a D-STAR header. A frequency is listened to at most once every
two minutes, so sweeps keep moving. The listen also counts as listening time
on that frequency for the pass tracker.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from scout.confirm import Clip, Confirmation
from scout.sdr import ChannelReading, RtlTcpClient, Window

LISTEN_OFFSET_HZ = 100_000      # tune beside the channel, so it's clear of the DC spike

# (one listen's IQ, the listings on that frequency) -> what it confirmed
Confirmer = Callable[[Clip, list], Awaitable[list[Confirmation]]]


@dataclass
class Listener:
    client: RtlTcpClient
    confirmer: Confirmer
    listen_s: float = 8.0
    retry_s: float = 120.0
    clock: Callable[[], float] = time.monotonic
    _last: dict[int, float] = field(default_factory=dict)

    async def after_sweep(self, heard: dict[int, ChannelReading], candidates_by_hz: dict[int, list],
                          confirmed: set[int], listened: dict[int, float] | None = None) -> list[Confirmation]:
        """Listens to each heard, unconfirmed frequency; adds the listening
        time to listened, and returns what the listens confirmed."""
        found: list[Confirmation] = []
        for hz in sorted(heard, key=lambda h: -heard[h].snr_db):
            candidates = candidates_by_hz.get(hz, [])
            if not candidates or all(x.id in confirmed for x in candidates):
                continue
            now = self.clock()
            if now - self._last.get(hz, float("-inf")) < self.retry_s:
                continue
            self._last[hz] = now
            cap = await self.client.capture(Window(hz + LISTEN_OFFSET_HZ, (hz,)), self.listen_s, keep_iq=True)
            if cap.blinded or cap.iq is None:
                continue
            if listened is not None:
                listened[hz] = listened.get(hz, 0.0) + self.listen_s
            found += await self.confirmer(Clip(cap.iq, self.client.sample_rate, cap.window.center_hz, hz), candidates)
        return found
