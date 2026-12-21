"""Stand-ins for gpsd and rtl_tcp, for tests and for watching a simulated
drive with no hardware: a gpsd that drives a path, and an rtl_tcp that puts a
carrier, with the listing's CTCSS tone, on every repeater near the simulated
truck. For tests, also a D-STAR transmitter."""

from __future__ import annotations

import asyncio
import json
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Sequence

import numpy as np

from scout import dstar, geo
from scout.listings import Ctcss, parse_tone

SAMPLE_RATE = 2_400_000


@dataclass
class Truck:
    """A truck driving a polyline of (lat, lon) points."""
    path: list[tuple[float, float]]
    speed_mps: float = 27.0           # what GPS reports
    sim_speed_mps: float = 27.0       # how fast it really moves along the path (faster for a quick demo)
    lat: float = 0.0
    lon: float = 0.0
    track: float = 0.0
    _leg: int = 0
    _along: float = 0.0
    done: bool = False

    def __post_init__(self) -> None:
        self.lat, self.lon = self.path[0]

    def advance(self, seconds: float) -> None:
        remaining = self.sim_speed_mps * seconds
        while remaining > 0 and self._leg < len(self.path) - 1:
            (a_lat, a_lon), (b_lat, b_lon) = self.path[self._leg], self.path[self._leg + 1]
            leg_len = geo.distance_m(a_lat, a_lon, b_lat, b_lon)
            self.track = geo.bearing_deg(a_lat, a_lon, b_lat, b_lon)
            if self._along + remaining < leg_len:
                self._along += remaining
                self.lat, self.lon = geo.destination(a_lat, a_lon, self.track, self._along)
                return
            remaining -= leg_len - self._along
            self._leg, self._along = self._leg + 1, 0.0
        self.lat, self.lon = self.path[-1]
        self.done = True


@dataclass
class FakeGpsd:
    truck: Truck
    period_s: float = 1.0

    async def handle(self, reader, writer) -> None:
        await reader.readline()
        try:
            while True:
                report = {"class": "TPV", "mode": 3,
                          "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                          "lat": self.truck.lat, "lon": self.truck.lon,
                          "speed": 0.0 if self.truck.done else self.truck.speed_mps, "track": self.truck.track}
                writer.write(json.dumps(report).encode() + b"\n")
                await writer.drain()
                await asyncio.sleep(self.period_s)
                self.truck.advance(self.period_s)
        except ConnectionError:
            pass


_NOISE = None   # one second of complex noise, made once and reused


def _noise(n: int, start: int):
    global _NOISE
    if _NOISE is None:
        rng = np.random.default_rng(1)
        _NOISE = (rng.normal(0, 1, SAMPLE_RATE) + 1j * rng.normal(0, 1, SAMPLE_RATE)).astype(np.complex64)
    start %= len(_NOISE)
    idx = (start + np.arange(n)) % len(_NOISE)
    return _NOISE[idx]


def on_air(center_hz: int, carriers: list[tuple[int, float | None]], seconds: float, t0: float = 0.0,
           noise: float = 0.02, amplitude: float = 0.3, deviation_hz: float = 600.0):
    """Complex IQ in -1..1 around center_hz, from t0 on: noise, and each
    carrier (frequency, CTCSS tone or None) FM-modulated by its tone.
    Carriers share the amplitude budget, so a handful together don't overflow
    the 8-bit samples the way a strong nearby transmitter would."""
    n = int(SAMPLE_RATE * seconds)
    k = np.arange(n, dtype=np.float32) / np.float32(SAMPLE_RATE)       # 0 .. seconds, small: float32 is enough
    x = _noise(n, int(t0 * SAMPLE_RATE)) * np.float32(noise)
    each = np.float32(min(amplitude, 0.8 / max(1, len(carriers))))
    two_pi = 2 * np.pi
    for f, tone in carriers:
        df = f - center_hz
        phase = np.float32((two_pi * df * t0) % two_pi) + np.float32(two_pi * df) * k   # wrapped start phase
        if tone:
            start = np.float32((two_pi * tone * t0) % two_pi)
            phase += np.float32(deviation_hz / tone) * np.sin(start + np.float32(two_pi * tone) * k)
        x = x + each * (np.cos(phase) + 1j * np.sin(phase)).astype(np.complex64)
    return x


def to_u8(x) -> bytes:
    """Complex IQ in -1..1 as rtl_tcp sends it: interleaved unsigned 8-bit I and Q."""
    out = np.empty(2 * len(x), dtype=np.uint8)
    out[0::2] = np.clip(np.round(127.5 + 127.5 * x.real), 0, 255)
    out[1::2] = np.clip(np.round(127.5 + 127.5 * x.imag), 0, 255)
    return out.tobytes()


@dataclass
class FakeRtlTcp:
    """Streams IQ in real time for whatever centre frequency it was last told.
    carriers() gives the (frequency, CTCSS tone or None) on the air right now.
    clip overloads it, as a strong transmitter nearby would."""
    carriers: Callable[[], list[tuple[int, float | None]]]
    clip: bool = False
    center: int = 100_000_000
    commands: list = field(default_factory=list)
    chunk_s: float = 0.05

    async def handle(self, reader, writer) -> None:
        writer.write(b"RTL0" + struct.pack(">II", 5, 29))
        stop = asyncio.Event()

        async def commands():
            try:
                while True:
                    op, value = struct.unpack(">BI", await reader.readexactly(5))
                    self.commands.append((op, value))
                    if op == 0x01:
                        self.center = value
            except (asyncio.IncompleteReadError, ConnectionError):
                stop.set()

        task = asyncio.create_task(commands())
        t = 0.0
        try:
            while not stop.is_set():
                in_band = [(f, tone) for f, tone in self.carriers() if abs(f - self.center) < 1_100_000]
                x = on_air(self.center, in_band, self.chunk_s, t0=t)
                writer.write(to_u8(x * 50 if self.clip else x))
                t += self.chunk_s
                await writer.drain()
                await asyncio.sleep(self.chunk_s)
        except ConnectionError:
            pass
        finally:
            task.cancel()
            writer.close()


# A D-STAR transmitter, for the decoder's tests and tools/dstar_limit.py.
# Repeater Scout never transmits.

DEVIATION_HZ = 1200            # GMSK is MSK shaped: modulation index 0.5, so +-1/4 of the bit rate


def make_header(rpt1: str, rpt2: str, my: str, ur: str = "CQCQCQ", my_suffix: str = "",
                flags: bytes = b"\x00\x00\x00") -> dstar.Header:
    """A header to transmit, padded with spaces and with its P_FCS computed."""
    values = {"rpt2": rpt2, "rpt1": rpt1, "ur": ur, "my": my, "my_suffix": my_suffix}
    for name, width in dstar.FIELDS:
        if len(values[name]) > width:
            raise ValueError(f"{name} {values[name]!r} is longer than {width} characters")
        values[name] = values[name].ljust(width)
    h = dstar.Header(flags=flags, fcs=0, **values)
    return dstar.Header(flags=flags, fcs=dstar.crc(h.to_bytes()[:-2]), **values)


def encode(data: bytes) -> list[int]:
    """41 header bytes (fields and P_FCS) to the 660 bits sent after the frame sync."""
    if len(data) != dstar.HEADER_BYTES:
        raise ValueError(f"a radio header is {dstar.HEADER_BYTES} bytes, not {len(data)}")
    bits = [(byte >> i) & 1 for byte in data for i in range(8)] + [0, 0]
    coded, state = [], 0
    for b in bits:
        state, g1, g2 = dstar.TRELLIS[state][b]
        coded += (g1, g2)
    return [coded[k] ^ s for k, s in zip(dstar.ORDER, dstar.SCRAMBLE)]


def modulate(bits: Sequence[int], rate: float, bt: float = 0.5):
    """Unit-amplitude complex baseband GMSK at `rate` samples per second: a 1
    is +1200 Hz and a 0 is -1200 Hz, through a Gaussian filter of
    bandwidth-time product `bt`."""
    fine = 32                                             # samples per bit before resampling
    nrz = np.repeat(2.0 * np.asarray(bits, dtype=float) - 1.0, fine)
    t = np.arange(-2 * fine, 2 * fine + 1) / fine         # in bits
    sigma = np.sqrt(np.log(2)) / (2 * np.pi * bt)
    g = np.exp(-t ** 2 / (2 * sigma ** 2))
    freq = np.convolve(nrz, g / g.sum(), "same") * DEVIATION_HZ
    phase = np.concatenate(([0.0], np.cumsum(freq) * 2 * np.pi / (dstar.BIT_RATE * fine)))
    n = int(len(bits) * rate / dstar.BIT_RATE)
    return np.exp(1j * np.interp(np.arange(n) * dstar.BIT_RATE * fine / rate, np.arange(len(phase)), phase))


DSTAR_CENTER, DSTAR_FREQ = 146_100_000, 146_000_000   # the channel 100 kHz off centre, as scout.listen tunes
DSTAR_NOISE_RMS = 0.25          # complex noise rms in the 8-bit range, clear of clipping


def dstar_capture(bits, ebn0_db: float, offset_hz: float, rng, clock_ppm: float = 0.0) -> bytes:
    """8-bit IQ, centred on DSTAR_CENTER, holding a quiet lead-in, the bits
    sent offset_hz off DSTAR_FREQ, and a tail, in white noise across the
    capture. Eb/N0 is the signal's energy per bit over the noise density."""
    sig = modulate(bits, SAMPLE_RATE / (1 + clock_ppm * 1e-6))
    lead, tail = int(0.05 * SAMPLE_RATE), int(0.05 * SAMPLE_RATE)
    n = lead + len(sig) + tail
    x = np.zeros(n, dtype=complex)
    x[lead:lead + len(sig)] = sig
    t = np.arange(n) / SAMPLE_RATE
    amplitude = np.sqrt(10 ** (ebn0_db / 10) * dstar.BIT_RATE / SAMPLE_RATE) * DSTAR_NOISE_RMS
    x *= amplitude * np.exp(2j * np.pi * (DSTAR_FREQ - DSTAR_CENTER + offset_hz) * t)
    x += DSTAR_NOISE_RMS / np.sqrt(2) * (rng.normal(size=n) + 1j * rng.normal(size=n))
    return to_u8(x)


def decode_header(audio, rate: int) -> dstar.Header | None:
    """The first header in the audio whose P_FCS checks, or None."""
    return next((h for h in dstar.find_headers(audio, rate) if h.crc_ok), None)


def tone_of(listing) -> float | None:
    """The CTCSS tone the listing lists, which its simulated repeater sends."""
    tone = parse_tone(listing.tone_up)
    return tone.hz if isinstance(tone, Ctcss) else None


def near_carriers(truck: Truck, listings: list, radius_m: float = 25_000.0) -> Callable[[], list]:
    """Every listing within radius_m of the truck is on the air, with its listed tone."""
    def carriers():
        return [(x.output_hz, tone_of(x)) for x in listings
                if geo.distance_m(truck.lat, truck.lon, x.latitude, x.longitude) <= radius_m]
    return carriers


def route_path(listings: list, every: int = 8) -> list[tuple[float, float]]:
    """A rough path through the listings, north to south, smoothed by
    averaging runs of them."""
    pts = sorted(((x.latitude, x.longitude) for x in listings), key=lambda p: -p[0])
    path = []
    for i in range(0, len(pts), every):
        run = pts[i:i + every]
        path.append((sum(p[0] for p in run) / len(run), sum(p[1] for p in run) / len(run)))
    return path


async def serve(listings: list, speedup: float, gps_port: int, rtl_port: int, radius_km: float = 25.0) -> None:
    """Runs the stand-in gpsd and rtl_tcp on localhost until the truck reaches
    the end of the route."""
    truck = Truck(route_path(listings), speed_mps=27.0, sim_speed_mps=27.0 * speedup)
    gps = await asyncio.start_server(FakeGpsd(truck).handle, "127.0.0.1", gps_port)
    rtl = await asyncio.start_server(FakeRtlTcp(near_carriers(truck, listings, radius_km * 1000)).handle,
                                     "127.0.0.1", rtl_port)
    print(f"simulating: {len(truck.path)} waypoints at {speedup:g}x", flush=True)
    try:
        while not truck.done:
            await asyncio.sleep(1.0)
        await asyncio.sleep(5.0)
        print("simulated truck reached the end of the route", flush=True)
    finally:
        gps.close()
        rtl.close()


def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    from scout import listings as listings_module
    parser = argparse.ArgumentParser(prog="python3 -m scout.simulate",
                                     description="Stand-in gpsd and rtl_tcp for a simulated drive.")
    parser.add_argument("--listings", type=Path, default=listings_module.DEFAULT_DB)
    parser.add_argument("--speedup", type=float, default=20.0)
    parser.add_argument("--gps-port", type=int, required=True)
    parser.add_argument("--rtl-port", type=int, required=True)
    args = parser.parse_args(argv)
    asyncio.run(serve(listings_module.load(args.listings), args.speedup, args.gps_port, args.rtl_port))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
