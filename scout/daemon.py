"""Repeater Scout's service: the asyncio shell around ScoutCore.

Edges, each its own supervised task: gpsd (position), a fast radio poll, SDR
sweeps and listens through rtl_tcp, the head unit's serial link, and the
phone view's web server. Once a second the main loop hands the core what the
edges gathered and passes the result to the head unit and the phone view.
A task that fails is logged and started again; nothing an edge does can stop
the service mid-drive. Nothing here needs the network beyond localhost
(ISC-25).

Run from the repo:  python3 -m scout.daemon [--config PATH]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

from scout import config as config_module
from scout import geo, listings as listings_module
from scout.core import Inputs, Output, ScoutCore
from scout.headunit import Action, TuneTo
from scout.observations import ObservationLog
from scout.position import PositionService, follow_gpsd
from scout.radio.driver import RadioDriver
from scout.radio.profile import PROFILES
from scout.state import Mode, Sdr
from scout.subband import SubBandController
from scout.supervisor import ModeSupervisor

log = logging.getLogger("scout")
STEP_S = 1.0
SDR_STALE_S = 15.0        # no good sweep for this long: the SDR is shown as missing
RESTART_S = 5.0


@dataclass
class Gathered:
    """What the edges collected since the last step. The main loop swaps it out."""
    heard: dict[int, float] = field(default_factory=dict)
    listened: dict[int, float] = field(default_factory=dict)
    blinded: bool = False
    confirmations: list = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)


class Scout:
    def __init__(self, cfg: config_module.Config):
        self.cfg = cfg
        self.profile = PROFILES[cfg.radio.profile]
        self.listings = listings_module.load(Path(cfg.paths.listings_db))
        self.log = ObservationLog(Path(cfg.paths.observations_db))
        self.position = PositionService(bench=tuple(cfg.gps.bench_position) or None)
        self.supervisor = ModeSupervisor(open_driver=self._open_radio)
        self.subband = SubBandController(None)
        self.core = ScoutCore(cfg, self.listings, self.log, self.profile, self.subband, now=time.monotonic())
        self.gathered = Gathered()
        self.stop = asyncio.Event()
        self.latest: Output | None = None
        self.sdr_state = Sdr.NONE
        self._sdr_ok_at: float | None = None
        self._tx_seen = False      # a transmission seen by the fast poll since the last step
        self.headunit = None       # set by start_headunit() when its module is present
        self.phoneview = None
        self._loop: asyncio.AbstractEventLoop | None = None   # for the phone view's thread (request_tune)

    async def _open_radio(self) -> RadioDriver | None:
        path = self.cfg.radio.civ_device
        if not path or not os.path.exists(path):
            return None
        try:
            from scout.radio.id5100 import ID5100Driver
            return ID5100Driver(path, address=self.cfg.radio.civ_address, baud=self.cfg.radio.civ_baud)
        except (ImportError, OSError, ValueError) as e:
            log.warning("CI-V radio at %s not usable: %s", path, e)
            return None

    async def run(self) -> int:
        self.log.start_session(self.cfg.coverage.min_silent_dwell_s)
        loop = self._loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stop.set)
        tasks = [self._supervised("gpsd", lambda: follow_gpsd(self.position, self.cfg.gps.host, self.cfg.gps.port,
                                                               self.stop)),
                 self._supervised("radio poll", self._fast_radio_poll)]
        if self.cfg.sdr.enabled:
            tasks.append(self._supervised("SDR", self._sdr_loop))
        self.start_headunit(tasks)
        self.start_phoneview()
        halted = False
        try:
            halted = await self._main_loop()
        finally:
            self.stop.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.core.tracker.close_all(self.supervisor.mode.value)
            self.log.end_session()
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
                try:
                    await asyncio.wait_for(self.stop.wait(), timeout=RESTART_S)
                except asyncio.TimeoutError:
                    pass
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
                await asyncio.sleep(2.0)    # let the head unit show "Shutting down"
                return True
            next_step = max(next_step + STEP_S, time.monotonic())
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=max(0.0, next_step - time.monotonic()))
            except asyncio.TimeoutError:
                pass
        return False

    async def _step(self, now: float) -> Output:
        events = await self.supervisor.tick(now)
        self.subband.radio = self.supervisor.driver if self.supervisor.mode is Mode.FULL else None
        got, self.gathered = self.gathered, Gathered()
        radio_state = self.supervisor.last_state
        if self._tx_seen and radio_state.link_up:
            radio_state = replace(radio_state, transmitting=True)   # a key-up shorter than a step still counts
        self._tx_seen = False
        if self.cfg.sdr.enabled and (self._sdr_ok_at is None or now - self._sdr_ok_at > SDR_STALE_S):
            self.sdr_state = Sdr.NONE
        fix = self.position.current()
        out = await self.core.step(now, Inputs(
            fix=fix, fix_age_s=self.position.fix_age(), heard=got.heard, listened=got.listened,
            blinded=got.blinded, confirmations=got.confirmations, actions=got.actions, radio_events=events,
            radio_state=radio_state, mode=self.supervisor.mode, link=self.supervisor.link,
            sdr=self.sdr_state, night=self._night(fix)))
        self.latest = out
        if self.headunit is not None:
            await self.headunit.show(out)
        return out

    def _night(self, fix) -> bool:
        if fix is None:
            return False
        from scout.sun import is_night
        return is_night(fix.lat, fix.lon, datetime.now(timezone.utc))

    def _near(self) -> list:
        """Listings within the look-ahead of the last fix."""
        fix = self.position.last()
        if fix is None:
            return []
        reach = self.cfg.proposer.lookahead_km * 1000
        return [x for x in self.listings if geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= reach]

    async def _fast_radio_poll(self) -> None:
        """Polls the radio every 0.4 s in full mode, so a transmission is seen
        within 500 ms of PTT (ISC-6) and latched until the next step."""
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
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=0.4)
            except asyncio.TimeoutError:
                pass

    async def _sdr_loop(self) -> None:
        from scout.listen import Listener
        from scout.sdr import Discovery, RtlTcpClient
        s = self.cfg.sdr
        client = RtlTcpClient(s.rtl_tcp_host, s.rtl_tcp_port, gain_tenths_db=int(s.gain_db * 10))
        discovery = Discovery(client, threshold_db=s.threshold_db, dwell_s=s.dwell_s)
        confirmer = self.build_confirmer()
        listener = Listener(client, confirmer) if confirmer is not None else None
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
                    if listener is not None and heard and not blinded:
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
        self._sdr_ok_at = time.monotonic()
        self.sdr_state = Sdr.BLINDED if blinded else Sdr.OK
        g = self.gathered
        g.blinded = g.blinded or blinded
        for hz, reading in heard.items():
            g.heard[hz] = max(reading.snr_db, g.heard.get(hz, -999.0))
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

    def build_confirmer(self):
        """The audio confirmer from the ID, tone and D-STAR modules."""
        from scout.confirm import build
        return build(self.cfg)

    def act(self, action: Action | TuneTo) -> None:
        """Called by the head unit link for each press that does something."""
        self.gathered.actions.append(action)

    def request_tune(self, listing_id: int) -> tuple[int, str]:
        """From the phone view's thread, once its code checks out: hands the next
        step a repeater picked on the map (ISC-78). Returns an HTTP status and
        what to tell the phone."""
        out = self.latest
        if out is None or out.state.mode is not Mode.FULL or self._loop is None:
            return 409, "No radio connected. Scout is only listening, so tune it by hand."
        listing = next((x for x in self.listings if x.id == listing_id), None)
        if listing is None:
            return 404, "That isn't a listed repeater."
        if self.profile.mode_for(listing) is None:
            return 422, f"The {self.profile.name} can't use that repeater."
        self._loop.call_soon_threadsafe(self.act, TuneTo(listing_id))
        return 202, f"Tuning Sub to {listing.output_hz / 1e6:.3f}."

    def start_headunit(self, tasks: list) -> None:
        from scout import headunit_link
        self.headunit = headunit_link.attach(self, self.cfg.headunit.device, tasks)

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
    except config_module.ConfigError as e:
        print(f"Config problem: {e}", file=sys.stderr)
        return 2
    scout = Scout(cfg)
    if not scout.listings:
        log.warning("no listings in %s: import a route first (docs/data-setup.md)", cfg.paths.listings_db)
    return asyncio.run(scout.run())


if __name__ == "__main__":
    sys.exit(main())
