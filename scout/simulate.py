"""Stand-ins for gpsd and rtl_tcp, for tests and for watching a simulated
drive with no hardware: a gpsd that drives a path, and an rtl_tcp that puts a
carrier, with the listing's CTCSS tone, on every repeater near the simulated
truck. Needs numpy for the rtl_tcp side."""

from __future__ import annotations

import asyncio
import json
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from scout import geo

try:
    import numpy as np
except ImportError:
    np = None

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


def u8_iq(center_hz: int, carriers: list[tuple[int, float | None]], seconds: float, t0: float = 0.0,
          noise: float = 0.02, amplitude: float = 0.3, deviation_hz: float = 600.0) -> bytes:
    """8-bit IQ as rtl_tcp sends it: each carrier FM-modulated by its CTCSS tone."""
    n = int(SAMPLE_RATE * seconds)
    t = t0 + np.arange(n) / SAMPLE_RATE
    rng = np.random.default_rng()
    x = (rng.normal(0, noise, n) + 1j * rng.normal(0, noise, n)).astype(np.complex64)
    for f, tone in carriers:
        phase = 2 * np.pi * (f - center_hz) * t
        if tone:
            phase = phase + deviation_hz / tone * np.sin(2 * np.pi * tone * t)
        x += amplitude * np.exp(1j * phase)
    out = np.empty(2 * n, dtype=np.uint8)
    out[0::2] = np.clip(np.round(127.5 + 127.5 * x.real), 0, 255)
    out[1::2] = np.clip(np.round(127.5 + 127.5 * x.imag), 0, 255)
    return out.tobytes()


@dataclass
class FakeRtlTcp:
    """Streams IQ in real time for whatever centre frequency it was last told.
    carriers() gives the (frequency, CTCSS tone or None) on the air right now."""
    carriers: Callable[[], list[tuple[int, float | None]]]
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
                writer.write(u8_iq(self.center, in_band, self.chunk_s, t0=t))
                t += self.chunk_s
                await writer.drain()
                await asyncio.sleep(self.chunk_s)
        except ConnectionError:
            pass
        finally:
            task.cancel()
            writer.close()


def tone_of(listing) -> float | None:
    t = listing.tone_up or ""
    try:
        return float(t)
    except ValueError:
        return None


def near_carriers(truck: Truck, listings: list, radius_m: float = 25_000.0) -> Callable[[], list]:
    """Every listing within radius_m of the truck is on the air, with its listed tone."""
    def carriers():
        return [(x.output_hz, tone_of(x)) for x in listings
                if geo.distance_m(truck.lat, truck.lon, x.latitude, x.longitude) <= radius_m]
    return carriers
