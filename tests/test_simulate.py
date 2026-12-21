"""Tests for scout/simulate.py and tools/demo_drive.py's path. Made-up data."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import numpy  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs numpy") from None

from scout import geo  # noqa: E402
from scout.simulate import FakeGpsd, Truck, near_carriers, route_path, tone_of  # noqa: E402


@dataclass(frozen=True)
class L:
    output_hz: int
    latitude: float
    longitude: float
    tone_up: str | None = "100.0"


class TruckTest(unittest.TestCase):
    def test_drives_the_path_at_its_speed(self):
        truck = Truck([(45.0, -122.0), (45.1, -122.0), (45.1, -121.9)], sim_speed_mps=100.0)
        truck.advance(50)
        self.assertAlmostEqual(geo.distance_m(45.0, -122.0, truck.lat, truck.lon), 5000, delta=5)
        self.assertAlmostEqual(truck.track, 0.0, delta=0.5)
        truck.advance(100)            # past the corner
        self.assertGreater(truck.lon, -122.0)
        truck.advance(10_000)
        self.assertTrue(truck.done)
        self.assertEqual((truck.lat, truck.lon), (45.1, -121.9))

    def test_near_carriers_and_tones(self):
        truck = Truck([(45.0, -122.0), (46.0, -122.0)])
        carriers = near_carriers(truck, [L(1, 45.1, -122.0), L(2, 45.5, -122.0, "D023")])()
        self.assertEqual(carriers, [(1, 100.0)])
        self.assertEqual([tone_of(L(2, 0, 0, t)) for t in ("D023", "100", None)], [None] * 3)

    def test_fake_gpsd_reports_the_truck(self):
        async def go():
            truck = Truck([(45.0, -122.0), (46.0, -122.0)], sim_speed_mps=1000.0)
            server = await asyncio.start_server(FakeGpsd(truck, period_s=0.05).handle, "127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            writer.write(b'?WATCH={"enable":true}\n')
            reports = [json.loads(await reader.readline()) for _ in range(3)]
            writer.close()
            server.close()
            return reports
        reports = asyncio.run(go())
        self.assertEqual({r["class"] for r in reports}, {"TPV"})
        self.assertLess(reports[0]["lat"], reports[2]["lat"])

    def test_demo_route_path_runs_north_to_south(self):
        path = route_path([L(0, 45.0 - i * 0.1, -122.0 + (i % 3) * 0.01) for i in range(30)], every=5)
        self.assertEqual(len(path), 6)
        self.assertEqual(path, sorted(path, key=lambda p: -p[0]))


if __name__ == "__main__":
    unittest.main()
