"""Tests for scout/position.py (ISC-12, ISC-13) and scout/geo.py."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import geo  # noqa: E402
from scout.position import PositionService, follow_gpsd, parse_tpv  # noqa: E402

TPV = {"class": "TPV", "mode": 3, "time": "2026-12-13T20:00:00.000Z", "lat": 45.52, "lon": -122.68,
       "speed": 26.8, "track": 178.5}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class ParseTest(unittest.TestCase):
    def test_a_3d_fix(self):
        fix = parse_tpv(TPV, received=5.0)
        self.assertEqual((fix.lat, fix.lon, fix.mode, fix.received), (45.52, -122.68, 3, 5.0))
        self.assertEqual((fix.speed_mps, fix.track_deg), (26.8, 178.5))

    def test_reports_without_a_fix_are_ignored(self):
        for report in ({**TPV, "mode": 1}, {k: v for k, v in TPV.items() if k != "lat"},
                       {**TPV, "class": "SKY"}, {**TPV, "lat": 95.0}, {**TPV, "time": "garbage"},
                       {k: v for k, v in TPV.items() if k != "time"}):
            self.assertIsNone(parse_tpv(report, 0.0), report)

    def test_speed_and_track_are_optional(self):
        fix = parse_tpv({k: v for k, v in TPV.items() if k not in ("speed", "track")}, 0.0)
        self.assertEqual((fix.speed_mps, fix.track_deg), (None, None))


class StaleFixTest(unittest.TestCase):
    def test_a_fix_older_than_30_s_is_no_position(self):
        clock = Clock()
        service = PositionService(clock=clock)
        service.feed(TPV)
        clock.t += 30.0
        self.assertIsNotNone(service.current())
        clock.t += 0.1
        self.assertIsNone(service.current())
        self.assertIsNone(service.stamp())
        self.assertAlmostEqual(service.fix_age(), 30.1)
        self.assertIsNotNone(service.last())

    def test_a_report_without_a_fix_keeps_the_last_fix_ageing(self):
        clock = Clock()
        service = PositionService(clock=clock)
        service.feed(TPV)
        clock.t += 20
        service.feed({**TPV, "mode": 1})
        clock.t += 11
        self.assertIsNone(service.current())

    def test_no_fix_yet_is_no_position(self):
        service = PositionService(clock=Clock())
        self.assertIsNone(service.current())
        self.assertIsNone(service.fix_age())

    def test_a_bench_position_stands_in_until_the_first_fix(self):
        service = PositionService(clock=Clock(), bench=(40.0, -105.0))
        fix = service.current()
        self.assertEqual((fix.lat, fix.lon, fix.speed_mps, fix.bench), (40.0, -105.0, 0.0, True))
        self.assertEqual(service.stamp(), {"lat": 40.0, "lon": -105.0, "fix_age_s": 0.0, "fix_time": "bench"})
        self.assertEqual(service.fix_age(), 0.0)
        self.assertTrue(service.last().bench)   # the SDR picks the listings to sweep from last()

    def test_after_the_first_fix_the_bench_position_is_never_used_again(self):
        # A bench position left set in the truck can't put a drive at home when the sky goes.
        clock = Clock()
        service = PositionService(clock=clock, bench=(40.0, -105.0))
        service.feed(TPV)
        self.assertFalse(service.current().bench)
        self.assertEqual(service.stamp()["fix_time"], "2026-12-13T20:00:00.000Z")
        clock.t += 30.1
        self.assertIsNone(service.current())
        self.assertIsNone(service.stamp())
        self.assertAlmostEqual(service.fix_age(), 30.1)

    def test_stamp_carries_position_fix_age_and_fix_time(self):
        clock = Clock()
        service = PositionService(clock=clock)
        service.feed(TPV)
        clock.t += 2.04
        self.assertEqual(service.stamp(), {"lat": 45.52, "lon": -122.68, "fix_age_s": 2.0,
                                           "fix_time": "2026-12-13T20:00:00.000Z"})


class GpsdStreamTest(unittest.TestCase):
    def test_follows_a_gpsd_server_and_sends_watch(self):
        async def run():
            got_watch = asyncio.Event()

            async def handler(reader, writer):
                line = await reader.readline()
                if line.startswith(b"?WATCH="):
                    got_watch.set()
                for report in ({"class": "VERSION"}, {**TPV, "mode": 1}, TPV, "not json"):
                    payload = report if isinstance(report, str) else json.dumps(report)
                    writer.write(payload.encode() + b"\n")
                await writer.drain()
                await asyncio.sleep(0.5)
                writer.close()

            server = await asyncio.start_server(handler, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            service, stop = PositionService(), asyncio.Event()
            task = asyncio.create_task(follow_gpsd(service, port=port, stop=stop, retry_s=0.1))
            for _ in range(100):
                if service.current() is not None:
                    break
                await asyncio.sleep(0.01)
            stop.set()
            await asyncio.wait_for(task, 2)
            server.close()
            return got_watch.is_set(), service.current()

        watched, fix = asyncio.run(run())
        self.assertTrue(watched)
        self.assertEqual((fix.lat, fix.lon), (45.52, -122.68))

    def test_retries_when_gpsd_is_down(self):
        async def run():
            stop = asyncio.Event()
            task = asyncio.create_task(follow_gpsd(PositionService(), port=1, stop=stop, retry_s=0.05))
            await asyncio.sleep(0.2)
            stop.set()
            await asyncio.wait_for(task, 2)
            return task.done()

        with self.assertLogs("scout.position", level="WARNING") as logs:
            self.assertTrue(asyncio.run(run()))
        self.assertIn("gpsd not reachable", logs.output[0])


class GeoTest(unittest.TestCase):
    def test_distance_portland_to_grants_pass(self):
        km = geo.distance_m(45.5152, -122.6784, 42.4390, -123.3284) / 1000
        self.assertAlmostEqual(km, 345.4, delta=1.5)

    def test_bearing_and_destination_round_trip(self):
        lat, lon = geo.destination(45.0, -122.0, 135.0, 10_000)
        self.assertAlmostEqual(geo.distance_m(45.0, -122.0, lat, lon), 10_000, delta=1)
        self.assertAlmostEqual(geo.bearing_deg(45.0, -122.0, lat, lon), 135.0, delta=0.1)

    def test_angle_between_wraps(self):
        self.assertEqual(geo.angle_between(350, 10), 20)
        self.assertEqual(geo.angle_between(90, 270), 180)


if __name__ == "__main__":
    unittest.main()
