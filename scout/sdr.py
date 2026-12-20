"""SDR discovery (ISC-20, ISC-56): which repeater outputs carry a signal right
now, and whether the SDR is blinded.

rtl_tcp runs the dongle and streams 8-bit IQ over TCP; Repeater Scout retunes
it with rtl_tcp's 5-byte commands, so one server process serves every
capture. Each capture window spans up to 2.3 MHz of a 2.4 MS/s stream, which
covers the 2 m repeater output segment, 145.1 to 147.4 MHz, in one capture
(ISC-20). The 70 cm listings near the truck get windows of their own.

For each window the SDR reads about a second of samples, averages a power
spectrum, and compares each listing's channel with the noise: the window's,
or the noise just beside the channel if that's higher, so a patch of noise
much wider than a channel isn't taken for a repeater (ISC-82). Samples
pinned at the ADC's limits mean a strong nearby transmission is overloading
the SDR: that window is blinded and its detections are thrown away (ISC-56).

numpy does the arithmetic; Debian's python3-numpy package provides it.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import struct
from dataclasses import dataclass, field
from typing import Iterable

try:
    import numpy as np
except ImportError:  # the rest of Repeater Scout runs without it; SDR discovery doesn't
    np = None

log = logging.getLogger(__name__)

SAMPLE_RATE = 2_400_000
USABLE_HZ = 2_300_000          # of the 2.4 MHz, away from the band edges
TWO_M_OUTPUTS = (145_100_000, 147_400_000)
DC_GUARD_HZ = 15_000           # the RTL-SDR has a spike at its centre frequency
CHANNEL_HALF_WIDTH_HZ = 6_000  # look this far either side of a listed output for its carrier
BESIDE_HZ = (15_000, 100_000)  # the stretch either side of a channel that shows how noisy the band is there
CLIP_FRACTION = 0.005          # this share of samples at the ADC's limits means blinded


@dataclass(frozen=True)
class Window:
    center_hz: int
    freqs_hz: tuple[int, ...]   # listing outputs inside it


def plan_windows(freqs_hz: Iterable[int], usable_hz: int = USABLE_HZ,
                 always: tuple[int, int] | None = TWO_M_OUTPUTS) -> list[Window]:
    """Groups output frequencies into as few capture windows as fit. The 2 m
    output segment always gets one window of its own (ISC-20)."""
    freqs = sorted(set(freqs_hz))
    windows: list[Window] = []
    if always is not None:
        lo, hi = always
        inside = tuple(f for f in freqs if lo <= f <= hi)
        windows.append(Window(_centre(lo, hi, inside), inside))
        freqs = [f for f in freqs if not lo <= f <= hi]
    group: list[int] = []
    for f in freqs:
        if group and f - group[0] > usable_hz:
            windows.append(Window(_centre(group[0], group[-1], group), tuple(group)))
            group = []
        group.append(f)
    if group:
        windows.append(Window(_centre(group[0], group[-1], group), tuple(group)))
    return windows


def _centre(lo: int, hi: int, freqs: Iterable[int]) -> int:
    """The middle of lo..hi, nudged so no listed output sits on the DC spike."""
    c = (lo + hi) // 2
    freqs = list(freqs)
    for nudge in (0, 25_000, -25_000, 50_000, -50_000, 75_000, -75_000):
        if all(abs(f - (c + nudge)) > DC_GUARD_HZ for f in freqs):
            return c + nudge
    return c


def _need_numpy() -> None:
    if np is None:
        raise RuntimeError("SDR discovery needs numpy: sudo apt install python3-numpy")


def iq_from_u8(raw: bytes):
    """rtl_tcp's interleaved unsigned 8-bit I and Q, as complex samples in -1..1."""
    _need_numpy()
    a = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
    a = (a - 127.5) / 127.5
    return a[0::2] + 1j * a[1::2]


def clipped_fraction(raw: bytes) -> float:
    """The share of 8-bit samples pinned at 0 or 255."""
    if not raw:
        return 0.0
    return (raw.count(b"\x00") + raw.count(b"\xff")) / len(raw)


@dataclass(frozen=True)
class ChannelReading:
    freq_hz: int
    level_db: float          # strongest bin in the channel, dB relative to full scale
    snr_db: float            # above the noise: the window's floor, or the noise beside the channel if higher


def channel_levels(iq, sample_rate: int, center_hz: int, freqs_hz: Iterable[int], nfft: int = 4096
                   ) -> list[ChannelReading]:
    """Averaged power spectrum (Welch, Hann window), then each channel's peak
    against the noise: the highest of three medians, the whole window's and
    those of the stretches just below and just above the channel. An FM signal
    fills its own channel and leaves both stretches quiet. Noise from a power
    supply fills at least one of them too. A median, because a busy repeater
    in a stretch fills too little of it to move one."""
    _need_numpy()
    n = (len(iq) // nfft) * nfft
    if n == 0:
        return []
    frames = iq[:n].reshape(-1, nfft) * np.hanning(nfft).astype(np.float32)
    power = np.mean(np.abs(np.fft.fftshift(np.fft.fft(frames, axis=1), axes=1)) ** 2, axis=0)
    power_db = 10 * np.log10(power / (nfft ** 2) + 1e-20)
    bin_hz = sample_rate / nfft
    bins = (np.arange(nfft) - nfft // 2) * bin_hz + center_hz
    usable = np.abs(bins - center_hz) <= USABLE_HZ / 2
    dc = np.abs(bins - center_hz) <= DC_GUARD_HZ
    quiet = usable & ~dc
    floor = float(np.median(power_db[quiet]))
    near, far = BESIDE_HZ
    out = []
    for f in freqs_hz:
        sel = (np.abs(bins - f) <= CHANNEL_HALF_WIDTH_HZ) & ~dc
        if not sel.any():
            continue
        level = float(power_db[sel].max())
        offset = bins - f
        sides = [quiet & (offset >= -far) & (offset <= -near), quiet & (offset >= near) & (offset <= far)]
        noise = max([floor] + [float(np.median(power_db[s])) for s in sides if s.any()])
        out.append(ChannelReading(f, round(level, 1), round(level - noise, 1)))
    return out


def fm_audio(iq, sample_rate: int, center_hz: int, freq_hz: int, audio_rate: int = 16_000):
    """FM-demodulates one channel to 16-bit PCM audio (bytes) for the ID and
    tone confirmers: shift the channel to 0 Hz, filter and decimate in two
    stages, discriminate, then filter and decimate to the audio rate."""
    _need_numpy()
    t = np.arange(len(iq), dtype=np.float64) / sample_rate
    x = iq * np.exp(-2j * np.pi * (freq_hz - center_hz) * t).astype(np.complex64)
    stage1 = sample_rate // 240_000 or 1                    # to 240 kHz
    x = _lowpass_decimate(x, sample_rate, 100_000, stage1)
    rate = sample_rate // stage1
    stage2 = max(1, rate // 48_000)                          # to 48 kHz
    x = _lowpass_decimate(x, rate, 12_500, stage2)
    rate //= stage2
    audio = np.angle(x[1:] * np.conj(x[:-1])).astype(np.float32)
    stage3 = max(1, rate // audio_rate)                      # to the audio rate
    audio = _lowpass_decimate(audio, rate, audio_rate * 0.45, stage3)
    peak = float(np.max(np.abs(audio))) or 1.0
    return (np.clip(audio / peak * 0.9, -1, 1) * 32767).astype("<i2").tobytes()


def _lowpass_decimate(x, rate: float, cutoff: float, factor: int, taps: int = 63):
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cutoff / rate * n) * np.hamming(taps)
    h = (h / h.sum()).astype(np.float32)
    y = np.convolve(x, h, mode="same")
    return y[::factor]


# rtl_tcp's command bytes: one byte of command, four bytes big-endian argument.
CMD_FREQ, CMD_SAMPLE_RATE, CMD_GAIN_MODE, CMD_GAIN, CMD_AGC = 0x01, 0x02, 0x03, 0x04, 0x08


def rtl_tcp_command(cmd: int, value: int) -> bytes:
    return struct.pack(">BI", cmd, value & 0xFFFFFFFF)


@dataclass
class Capture:
    window: Window
    readings: list[ChannelReading]
    clipped: float
    blinded: bool
    iq: object = None            # kept only when audio is wanted


@dataclass
class RtlTcpClient:
    """Talks to an rtl_tcp server: tune, set gain, read IQ.

    A pump task reads the stream all the time, so rtl_tcp's own queue never
    builds up: if it did, samples taken before a retune would arrive after it
    and show up as carriers on the wrong frequencies. After a retune, only
    samples that arrived settle_s later or more are used. The spectrum work
    runs in a worker thread, so the pump never stalls behind it, and every
    wait has a timeout, so a hung rtl_tcp can't freeze a sweep."""
    host: str = "127.0.0.1"
    port: int = 1234
    sample_rate: int = SAMPLE_RATE
    gain_tenths_db: int = 445     # 44.5 dB, as config.SdrConfig.gain_db explains
    settle_s: float = 0.2         # samples arriving sooner after a retune may be from before it
    keep_s: float = 2.0           # the pump keeps at most this much unread
    _reader: asyncio.StreamReader | None = None
    _writer: asyncio.StreamWriter | None = None
    _pump_task: asyncio.Task | None = None
    _chunks: collections.deque = field(default_factory=collections.deque)
    _buffered: int = 0
    _arrived: asyncio.Event | None = None
    _error: BaseException | None = None

    async def connect(self) -> None:
        self._reader, self._writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 5)
        header = await asyncio.wait_for(self._reader.readexactly(12), 5)   # "RTL0", tuner type, gain count
        if header[:4] != b"RTL0":
            raise ConnectionError("not an rtl_tcp server")
        for cmd, value in ((CMD_SAMPLE_RATE, self.sample_rate), (CMD_AGC, 0), (CMD_GAIN_MODE, 1),
                           (CMD_GAIN, self.gain_tenths_db)):
            self._writer.write(rtl_tcp_command(cmd, value))
        await self._writer.drain()
        self._chunks.clear()
        self._buffered, self._error = 0, None
        self._arrived = asyncio.Event()
        self._pump_task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        loop = asyncio.get_running_loop()
        limit = int(self.sample_rate * self.keep_s) * 2
        try:
            while True:
                data = await self._reader.read(1 << 16)
                if not data:
                    raise ConnectionError("rtl_tcp closed the connection")
                self._chunks.append((loop.time(), data))
                self._buffered += len(data)
                while self._buffered > limit:
                    _, old = self._chunks.popleft()
                    self._buffered -= len(old)
                self._arrived.set()
        except asyncio.CancelledError:
            raise
        except BaseException as e:      # noqa: BLE001 - handed to the next capture to raise
            self._error = e
            self._arrived.set()

    async def capture(self, window: Window, seconds: float, keep_iq: bool = False) -> Capture:
        if self._writer is None:
            await self.connect()
        loop = asyncio.get_running_loop()
        self._writer.write(rtl_tcp_command(CMD_FREQ, window.center_hz))
        await self._writer.drain()
        fresh_from = loop.time() + self.settle_s
        need = int(self.sample_rate * seconds) * 2
        async with asyncio.timeout(self.settle_s + seconds + 5.0):
            raw = await self._collect(fresh_from, need)
        return await loop.run_in_executor(None, self._analyse, window, raw, keep_iq)

    async def _collect(self, fresh_from: float, need: int) -> bytes:
        got = bytearray()
        while len(got) < need:
            while self._chunks and len(got) < need:
                t, data = self._chunks.popleft()
                self._buffered -= len(data)
                if t >= fresh_from:
                    got += data
            if len(got) >= need:
                break
            if self._error is not None:
                raise ConnectionError(f"rtl_tcp stream failed: {self._error!r}")
            self._arrived.clear()
            await self._arrived.wait()
        return bytes(got[:need - need % 2])

    def _analyse(self, window: Window, raw: bytes, keep_iq: bool) -> Capture:
        clipped = clipped_fraction(raw)
        blinded = clipped >= CLIP_FRACTION
        iq = iq_from_u8(raw)
        readings = [] if blinded else channel_levels(iq, self.sample_rate, window.center_hz, window.freqs_hz)
        return Capture(window, readings, clipped, blinded, iq if keep_iq and not blinded else None)

    async def close(self) -> None:
        if self._pump_task is not None:
            self._pump_task.cancel()
            await asyncio.gather(self._pump_task, return_exceptions=True)
        if self._writer is not None:
            self._writer.close()
        self._reader = self._writer = self._pump_task = None


@dataclass
class Discovery:
    """One sweep of the planned windows: the outputs heard, how long each
    output was listened to unblinded, and whether any window was blinded."""
    client: RtlTcpClient
    threshold_db: float = 10.0
    dwell_s: float = 1.0
    heard: dict[int, ChannelReading] = field(default_factory=dict)

    async def sweep(self, freqs_hz: Iterable[int]) -> tuple[dict[int, ChannelReading], bool, dict[int, float]]:
        heard: dict[int, ChannelReading] = {}
        listened: dict[int, float] = {}
        blinded = False
        for window in plan_windows(freqs_hz):
            cap = await self.client.capture(window, self.dwell_s)
            if cap.blinded:
                blinded = True
                continue
            for f in window.freqs_hz:
                listened[f] = listened.get(f, 0.0) + self.dwell_s
            for r in cap.readings:
                if r.snr_db >= self.threshold_db:
                    heard[r.freq_hz] = r
        self.heard = heard
        return heard, blinded, listened
