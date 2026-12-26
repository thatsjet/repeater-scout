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
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import numpy  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs numpy") from None

from scout import config as config_module  # noqa: E402
from scout.daemon import Scout  # noqa: E402
from scout.listings import import_route  # noqa: E402
from scout.simulate import FakeRtlTcp  # noqa: E402
from tests import test_listings  # noqa: E402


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


async def gpsd_without_a_fix(reader, writer):
    """A GPS indoors: gpsd answers, but never with a fix."""
    await reader.readline()
    try:
        while True:
            writer.write(json.dumps({"class": "TPV", "mode": 1, "time": "2026-12-13T20:00:00.000Z"}).encode() + b"\n")
            await writer.drain()
            await asyncio.sleep(0.2)
    except ConnectionError:
        pass


class DaemonTest(unittest.TestCase):
    def test_runs_steps_and_logs_a_detection(self):
        detections, sessions = self.run_scout(fake_gpsd)
        self.assertIn(146_940_000, {hz for hz, _, _ in detections})
        self.assertTrue(all(lat is not None for _, lat, _ in detections))
        self.assertEqual(len(sessions), 1)
        self.assertIsNotNone(sessions[0][0])

    def test_with_no_fix_a_bench_position_still_listens_and_logs(self):
        detections, _ = self.run_scout(gpsd_without_a_fix, bench_position=(45.05, -122.2))
        self.assertIn(146_940_000, {hz for hz, _, _ in detections})
        self.assertEqual({fix_time for _, _, fix_time in detections}, {"bench"})

    def test_a_blinded_stretch_still_open_when_the_service_stops_is_logged(self):
        self.run_scout(fake_gpsd, clip=True)       # a strong transmitter nearby overloads the SDR all along
        con = sqlite3.connect(self.obs)
        try:
            self.assertEqual(con.execute("SELECT reason FROM blinded").fetchall(), [("clipping",)])
        finally:
            con.close()

    def test_logging_starts_once_the_clock_is_set(self):
        with self.assertLogs("scout", "INFO") as logs:
            detections, sessions = self.run_scout(fake_gpsd, clock=[False] * 3 + [True])
        self.assertEqual(len(sessions), 1)
        self.assertTrue(detections)
        said = [line for line in logs.output if "clock" in line]
        self.assertEqual(len(said), 2, said)
        self.assertTrue(self.scout.latest.state.logging)

    def test_with_the_clock_never_set_nothing_is_logged(self):
        self.assertEqual(self.run_scout(fake_gpsd, clock=[False]), ([], []))
        self.assertFalse(self.scout.latest.state.logging)
        self.assertIsNotNone(self.scout.latest.state.position)

    def test_the_time_zone_follows_the_gps_only_when_its_on(self):
        where = []

        async def follow(position, stop):
            while not stop.is_set():
                where.append(position.current())
                await asyncio.sleep(0.2)

        with mock.patch("scout.daemon.follow_time_zone", follow):
            self.run_scout(fake_gpsd)
            self.assertEqual(where, [])
            self.run_scout(fake_gpsd, set_time_zone=True)
        self.assertAlmostEqual(where[-1].lon, -122.2)

    def test_a_tune_from_the_phone_reaches_the_next_step_only_with_a_radio(self):
        from scout.core import Output
        from scout.state import Calling, Mode, ScoutState
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        listings_db = Path(tmp.name) / "listings.sqlite"
        import_route(list(test_listings.write_route(Path(tmp.name))), listings_db)
        cfg = config_module.Config()
        cfg = replace(cfg, paths=replace(cfg.paths, listings_db=str(listings_db),
                                         observations_db=str(Path(tmp.name) / "obs.sqlite")))
        scout = Scout(cfg)
        self.addCleanup(scout.log.close)
        listing = scout.listings[0]

        def state(mode):
            return Output(state=ScoutState(mode, 1.0), halt=False)

        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        scout._loop = loop
        scout.latest = state(Mode.COLLECT)
        self.assertEqual(scout.request_tune(listing.id)[0], 409)
        scout.latest = state(Mode.FULL)
        self.assertEqual(scout.request_tune(999_999)[0], 404)
        self.assertEqual(scout.request_tune(listing.id)[0], 202)
        loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(scout.gathered.picks, [listing.id])

        scout.latest = Output(state=ScoutState(Mode.FULL, 1.0, calling=scout.core.calling), halt=False)
        self.assertEqual(scout.request_tune(Calling(147_000_000))[0], 404)
        self.assertEqual(scout.request_tune(Calling(146_520_000)), (202, "Tuning to 146.520."))
        loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(scout.gathered.picks, [listing.id, Calling(146_520_000)])

    def test_a_radio_named_by_model_takes_it_to_full_mode(self):
        from scout.state import Mode
        from tests.fake_rigctld import band, radio
        from tests.test_hamlib import Bench
        bench = Bench(self, radio(band(146_520_000), band(446_000_000)))
        self.run_scout(fake_gpsd, radio={"model": "ID-52A/E PLUS", "device": str(bench.path)}, hamlib_bin=str(bench.bin))
        self.assertIs(self.scout.supervisor.mode, Mode.FULL)
        self.assertTrue(self.scout.supervisor.last_state.link_up)
        self.assertIsNone(self.scout.supervisor.driver._rig)        # closed with the service

    def run_scout(self, gpsd_handler, bench_position=(), radio=None, hamlib_bin="", clip=False,
                  set_time_zone=False,     # off: a made-up drive mustn't change this computer's clock
                  clock=(True,)):          # whether the clock is set, each time it's asked; the last goes on
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        listings_db, self.obs = Path(tmp.name) / "listings.sqlite", Path(tmp.name) / "obs.sqlite"
        import_route(list(test_listings.write_route(Path(tmp.name))), listings_db)

        async def go():
            gps = await asyncio.start_server(gpsd_handler, "127.0.0.1", 0)
            rtl = await asyncio.start_server(FakeRtlTcp(lambda: [(146_940_000, None)], clip=clip).handle,
                                             "127.0.0.1", 0)
            cfg = config_module.Config()
            cfg = replace(cfg,
                          gps=replace(cfg.gps, port=gps.sockets[0].getsockname()[1], bench_position=bench_position,
                                      set_time_zone=set_time_zone),
                          sdr=replace(cfg.sdr, rtl_tcp_port=rtl.sockets[0].getsockname()[1], dwell_s=0.2),
                          phoneview=replace(cfg.phoneview, enabled=False), radio=replace(cfg.radio, **(radio or {})),
                          paths=replace(cfg.paths, hamlib_bin=hamlib_bin, listings_db=str(listings_db),
                                        observations_db=str(self.obs)))
            scout = Scout(cfg)
            run = asyncio.create_task(scout.run())
            await asyncio.sleep(4.0)
            scout.stop.set()
            code = await asyncio.wait_for(run, 10)
            gps.close()
            rtl.close()
            return code, scout

        answers = list(clock)
        with mock.patch("scout.daemon.clock_is_set", lambda: answers.pop(0) if len(answers) > 1 else answers[0]):
            code, scout = asyncio.run(go())
        self.scout = scout
        self.assertEqual(code, 0)
        self.assertIsNotNone(scout.latest)
        con = sqlite3.connect(self.obs)
        try:
            return (con.execute("SELECT output_hz, lat, fix_time FROM detections").fetchall(),
                    con.execute("SELECT ended_at FROM sessions").fetchall())
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
