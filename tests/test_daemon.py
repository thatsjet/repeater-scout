"""Integration test for scout/daemon.py: the real daemon against a fake gpsd
and a fake rtl_tcp, for a few seconds. Needs numpy for the SDR side."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout import config as config_module  # noqa: E402
from scout import sdr  # noqa: E402
from scout.daemon import Scout  # noqa: E402
from scout.listings import import_route  # noqa: E402
from tests import test_listings  # noqa: E402

np = sdr.np


async def fake_gpsd(reader, writer):
    """A truck heading north near the made-up route's first repeater."""
    await reader.readline()
    lat = 45.05
    try:
        while True:
            report = {"class": "TPV", "mode": 3, "time": "2026-12-13T20:00:00.000Z", "lat": lat,
                      "lon": -122.2, "speed": 27.0, "track": 0.0}
            writer.write(json.dumps(report).encode() + b"\n")
            await writer.drain()
            lat += 0.0005
            await asyncio.sleep(0.2)
    except ConnectionError:
        pass


@unittest.skipIf(np is None, "needs numpy")
class DaemonTest(unittest.TestCase):
    def test_runs_steps_and_logs_a_detection(self):
        from tests.test_sdr import FakeRtlTcp
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        importer = test_listings.ListingsImportTest("test_files_can_come_in_either_order")
        importer.setUp()
        self.addCleanup(importer.doCleanups)
        listings_db = Path(tmp.name) / "listings.sqlite"
        import_route(list(importer.write_route(test_listings.ROUTE)), listings_db)

        async def go():
            gps = await asyncio.start_server(fake_gpsd, "127.0.0.1", 0)
            rtl = await asyncio.start_server(FakeRtlTcp([146_940_000]).handle, "127.0.0.1", 0)
            cfg = config_module.Config()
            cfg = replace(cfg,
                          gps=replace(cfg.gps, port=gps.sockets[0].getsockname()[1]),
                          sdr=replace(cfg.sdr, rtl_tcp_port=rtl.sockets[0].getsockname()[1], dwell_s=0.2),
                          phoneview=replace(cfg.phoneview, enabled=False),
                          paths=replace(cfg.paths, listings_db=str(listings_db),
                                        observations_db=str(Path(tmp.name) / "obs.sqlite")))
            scout = Scout(cfg)
            run = asyncio.create_task(scout.run())
            await asyncio.sleep(4.0)
            scout.stop.set()
            code = await asyncio.wait_for(run, 10)
            gps.close()
            rtl.close()
            return code, scout

        code, scout = asyncio.run(go())
        self.assertEqual(code, 0)
        self.assertIsNotNone(scout.latest)
        con = sqlite3.connect(Path(tmp.name) / "obs.sqlite")
        try:
            detections = con.execute("SELECT output_hz, lat FROM detections").fetchall()
            sessions = con.execute("SELECT ended_at FROM sessions").fetchall()
        finally:
            con.close()
        self.assertIn(146_940_000, {hz for hz, _ in detections})
        self.assertTrue(all(lat is not None for _, lat in detections))
        self.assertEqual(len(sessions), 1)
        self.assertIsNotNone(sessions[0][0])


if __name__ == "__main__":
    unittest.main()
