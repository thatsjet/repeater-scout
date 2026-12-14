"""Listening for confirmation (ISC-15 to ISC-17, ISC-66): turns a heard
carrier into an ID or tone match.

After each sweep, a carrier on a listing not yet confirmed this session gets
a closer listen: the SDR stays on that one channel for a few seconds, the
channel is FM-demodulated to audio, and the confirmer checks the audio for a
CTCSS tone, a CW ID, a voice ID or a D-STAR header. A frequency is listened
to at most once every two minutes, so sweeps keep moving.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from scout.sdr import ChannelReading, RtlTcpClient, Window, fm_audio

AUDIO_RATE = 16_000
LISTEN_OFFSET_HZ = 100_000      # tune beside the channel, so it's clear of the DC spike

# (audio PCM, sample rate, listings on that frequency) -> [(listing id, method, value)]
Confirmer = Callable[[bytes, int, list], Awaitable[list[tuple[int, str, str]]]]


@dataclass
class Listener:
    client: RtlTcpClient
    confirmer: Confirmer
    listen_s: float = 8.0
    retry_s: float = 120.0
    clock: Callable[[], float] = time.monotonic
    _last: dict[int, float] = field(default_factory=dict)

    async def after_sweep(self, heard: dict[int, ChannelReading], candidates_by_hz: dict[int, list],
                          confirmed: set[int]) -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []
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
            loop = asyncio.get_running_loop()
            audio = await loop.run_in_executor(None, fm_audio, cap.iq, self.client.sample_rate,
                                               cap.window.center_hz, hz, AUDIO_RATE)
            found += await self.confirmer(audio, AUDIO_RATE, candidates)
        return found
