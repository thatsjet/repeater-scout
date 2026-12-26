"""Repeater Scout's service: the asyncio shell around ScoutCore.

Edges, each its own supervised task: gpsd (position), a fast radio poll, SDR
sweeps and listens through rtl_tcp, and the phone view's web server. Once a
second the main loop hands the core what the edges gathered and keeps the
result for the phone view. A task that fails is logged and started again;
nothing an edge does can stop the service mid-drive. Nothing here needs the
network beyond localhost.

Run from the repo:  python3 -m scout.daemon [--config PATH]
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Awaitable, Callable

from scout import config as config_module
from scout import geo, listings as listings_module
from scout.confirm import build as build_confirmer
from scout.core import Inputs, Output, ScoutCore
from scout.observations import ObservationLog
from scout.position import PositionService, follow_gpsd, sleep_or_stop
from scout.radio import choose
from scout.state import Calling, Mode
from scout.subband import SubBandController
from scout.supervisor import ModeSupervisor
from scout.timezone import follow_time_zone

log = logging.getLogger("scout")
STEP_S = 1.0
RESTART_S = 5.0
TIME_ERROR = 5            # the kernel's answer while nothing has set the clock (ntp_gettime(3))


def clock_is_set() -> bool:
    """Whether GPS or internet time has set this computer's clock since it
    started. The Pi has no clock battery, so until then it has an old date."""
    return ctypes.CDLL(None).ntp_gettime(ctypes.create_string_buffer(256)) != TIME_ERROR


class Scout:
    def __init__(self, cfg: config_module.Config):
        self.cfg = cfg
        self.profile, driver = choose.radio(cfg)
        self.listings = listings_module.load(Path(cfg.paths.listings_db))
        self.log = ObservationLog(Path(cfg.paths.observations_db))
        self.position = PositionService(bench=tuple(cfg.gps.bench_position) or None)
        self.supervisor = ModeSupervisor(driver)
        self.subband = SubBandController(driver)
        self.core = ScoutCore(cfg, self.listings, self.log, self.profile, self.subband, now=time.monotonic())
        self.gathered = Inputs(fix=None)     # what the edges collect for the next step; the main loop swaps it out
        self.stop = asyncio.Event()
        self.latest: Output | None = None
        self._tx_seen = False      # a transmission seen by the fast poll since the last step
        self.phoneview = None
        self._loop: asyncio.AbstractEventLoop | None = None   # for the phone view's thread (request_tune)

    async def run(self) -> int:
        if not clock_is_set():
            log.info("logging waits for GPS or internet time to set the clock")
        loop = self._loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stop.set)
        tasks = [self._supervised("gpsd", lambda: follow_gpsd(self.position, self.cfg.gps.host, self.cfg.gps.port,
                                                               self.stop)),
                 self._supervised("radio poll", self._fast_radio_poll)]
        if self.cfg.sdr.enabled:
            tasks.append(self._supervised("SDR", self._sdr_loop))
        if self.cfg.gps.set_time_zone:
            tasks.append(self._supervised("time zone", lambda: follow_time_zone(self.position, self.stop)))
        self.start_phoneview()
        halted = False
        try:
            halted = await self._main_loop()
        finally:
            self.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.supervisor.close()
            self.core.close()
            self.log.close()
            if self.phoneview is not None:
                self.phoneview.stop()
        if halted:
            subprocess.run(["systemctl", "poweroff"], check=False)
        return 0

    def _supervised(self, name: str, start: Callable[[], Awaitable[None]]) -> asyncio.Task:
        """Runs an edge as a task that's started again whenever it fails."""
        async def forever() -> None:
            while not self.stop.is_set():
                try:
                    await start()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - an edge must never take the service down
                    log.exception("%s failed; starting it again in %g s", name, RESTART_S)
                await sleep_or_stop(self.stop, RESTART_S)
        return asyncio.create_task(forever(), name=name)

    async def _main_loop(self) -> bool:
        next_step = time.monotonic()
        while not self.stop.is_set():
            now = time.monotonic()
            try:
                out = await self._step(now)
            except Exception:  # noqa: BLE001 - log it and keep driving
                log.exception("a step failed")
                out = None
            if out is not None and out.halt:
                return True
            next_step = max(next_step + STEP_S, time.monotonic())
            await sleep_or_stop(self.stop, max(0.0, next_step - time.monotonic()))
        return False

    async def _step(self, now: float) -> Output:
        await self.supervisor.tick(now)
        if self.log.session_id is None and clock_is_set():
            self.core.start_logging()
            log.info("the clock is set: logging session %d", self.log.session_id)
        got, self.gathered = self.gathered, Inputs(fix=None)
        radio_state = self.supervisor.last_state
        if self._tx_seen and radio_state.link_up:
            radio_state = replace(radio_state, transmitting=True)   # a key-up shorter than a step still counts
        self._tx_seen = False
        out = await self.core.step(now, replace(got, fix=self.position.current(), fix_age_s=self.position.fix_age(),
                                                radio_state=radio_state, mode=self.supervisor.mode))
        self.latest = out
        return out

    def _near(self) -> list:
        """Listings within the look-ahead of the last fix."""
        fix = self.position.last()
        if fix is None:
            return []
        reach = self.cfg.proposer.lookahead_km * 1000
        return [x for x in self.listings if geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= reach]

    async def _fast_radio_poll(self) -> None:
        """Polls the radio every 0.4 s in full mode, so a transmission is seen
        within 500 ms of PTT and latched until the next step."""
        while not self.stop.is_set():
            driver = self.supervisor.driver
            if driver is not None and self.supervisor.mode is Mode.FULL:
                try:
                    state = await driver.poll()
                except Exception as e:  # noqa: BLE001 - a poll must never take the service down
                    log.debug("fast poll failed: %s", e)
                else:
                    if state.link_up and state.transmitting:
                        self._tx_seen = True
            await sleep_or_stop(self.stop, 0.4)

    async def _sdr_loop(self) -> None:
        from scout.listen import Listener                    # here, so the service runs without numpy with no SDR
        from scout.sdr import Discovery, RtlTcpClient
        s = self.cfg.sdr
        client = RtlTcpClient(s.rtl_tcp_host, s.rtl_tcp_port, gain_tenths_db=int(s.gain_db * 10))
        discovery = Discovery(client, threshold_db=s.threshold_db, dwell_s=s.dwell_s)
        listener = Listener(client, build_confirmer(self.cfg))
        down = False
        try:
            while not self.stop.is_set():
                near = self._near()
                try:
                    heard, blinded, listened = await discovery.sweep({x.output_hz for x in near})
                    if down:
                        log.info("SDR back")
                        down = False
                    self._report(heard, blinded, listened)            # at once: a listen can take seconds
                    if heard and not blinded:
                        more: dict[int, float] = {}
                        found = await listener.after_sweep(heard, self._candidates_by_hz(near, heard),
                                                           self.core.confirmed_now, more)
                        self._report({}, False, more)
                        self.gathered.confirmations.extend(found)
                except (OSError, EOFError, TimeoutError, ConnectionError, asyncio.IncompleteReadError) as e:
                    if not down:
                        log.warning("SDR unavailable (%r); retrying every 5 s", e)   # once per outage
                        down = True
                    await client.close()
                    await asyncio.sleep(5.0)
        finally:
            await client.close()

    def _report(self, heard, blinded: bool, listened: dict[int, float]) -> None:
        """Adds what the SDR heard and listened to, to what the next step gets."""
        g = self.gathered
        g.blinded = g.blinded or blinded
        for hz, snr in heard.items():
            g.heard[hz] = max(snr, g.heard.get(hz, -999.0))
        for hz, seconds in listened.items():
            g.listened[hz] = g.listened.get(hz, 0.0) + seconds

    @staticmethod
    def _candidates_by_hz(near: list, heard) -> dict[int, list]:
        """The nearby listings that could be what was heard, by output frequency."""
        out: dict[int, list] = {}
        for x in near:
            if x.output_hz in heard:
                out.setdefault(x.output_hz, []).append(x)
        return out

    def request_tune(self, pick: int | Calling) -> tuple[int, str]:
        """From the phone view's thread, once the phone is known: hands the next
        step what was picked, a repeater by its listing's id or a calling
        frequency. Returns an HTTP status and what to tell the phone."""
        out = self.latest
        if out is None or out.state.mode is not Mode.FULL or self._loop is None:
            return 409, "No radio connected. Scout is only listening, so tune it by hand."
        if isinstance(pick, Calling):
            if pick not in out.state.calling:
                return 404, "That isn't one of scout's calling frequencies."
            wanted = pick
        else:
            wanted = next((x for x in self.listings if x.id == pick), None)
            if wanted is None:
                return 404, "That isn't a listed repeater."
            if self.profile.mode_for(wanted) is None:
                return 422, f"The {self.profile.name} can't use that repeater."
        self._loop.call_soon_threadsafe(lambda: self.gathered.picks.append(pick))
        return 202, f"Tuning to {wanted.output_hz / 1e6:.3f}."

    def start_phoneview(self) -> None:
        if not self.cfg.phoneview.enabled:
            return
        from scout.phoneview import attach
        self.phoneview = attach(self)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m scout.daemon", description="Repeater Scout's service.")
    parser.add_argument("--config", type=Path, default=config_module.DEFAULT_PATH)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    try:
        cfg = config_module.load(args.config)
        scout = Scout(cfg)
    except config_module.ConfigError as e:
        print(f"Config problem: {e}", file=sys.stderr)
        return 2
    if not scout.listings:
        log.warning("no listings in %s: import a route first (docs/data-setup.md)", cfg.paths.listings_db)
    return asyncio.run(scout.run())


if __name__ == "__main__":
    sys.exit(main())
