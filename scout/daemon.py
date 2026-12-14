"""Repeater Scout's service: the asyncio shell around ScoutCore.

Edges, each its own task: gpsd (position), the radio supervisor (collect or
full mode), SDR sweeps through rtl_tcp, the head unit's serial link and the
phone view's web server. Once a second the main loop hands the core what the
edges gathered and passes the result to the head unit and the phone view.
Nothing here needs the network beyond localhost (ISC-25).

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
from pathlib import Path

from scout import config as config_module
from scout import geo, listings as listings_module
from scout.core import Inputs, Output, ScoutCore
from scout.headunit import Action
from scout.observations import ObservationLog
from scout.position import PositionService, follow_gpsd
from scout.radio.driver import RadioDriver
from scout.radio.profile import PROFILES
from scout.state import Link, Mode, Sdr
from scout.subband import SubBandController
from scout.supervisor import ModeSupervisor

log = logging.getLogger("scout")
STEP_S = 1.0


@dataclass
class Gathered:
    """What the edges collected since the last step. The main loop swaps it out."""
    heard: dict[int, float] = field(default_factory=dict)
    blinded: bool = False
    confirmations: list[tuple[int, str, str]] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    sdr: Sdr = Sdr.NONE


class Scout:
    def __init__(self, cfg: config_module.Config):
        self.cfg = cfg
        self.profile = PROFILES[cfg.radio.profile]
        self.listings = listings_module.load(Path(cfg.paths.listings_db))
        self.log = ObservationLog(Path(cfg.paths.observations_db))
        self.position = PositionService()
        self.supervisor = ModeSupervisor(open_driver=self._open_radio)
        self.subband = SubBandController(None)
        self.core = ScoutCore(cfg, self.listings, self.log, self.profile, self.subband, now=time.monotonic())
        self.gathered = Gathered()
        self.stop = asyncio.Event()
        self.latest: Output | None = None
        self._tx_seen = False      # a transmission seen by the fast poll since the last step
        self.headunit = None       # set by start_headunit() when a head unit is plugged in
        self.phoneview = None

    async def _open_radio(self) -> RadioDriver | None:
        path = self.cfg.radio.civ_device
        if not path or not os.path.exists(path):
            return None
        try:
            from scout.radio.id5100 import ID5100Driver
        except ImportError:
            log.warning("no CI-V driver installed; staying in collect mode")
            return None
        try:
            driver = ID5100Driver(path, address=self.cfg.radio.civ_address, baud=self.cfg.radio.civ_baud)
            opener = getattr(driver, "open", None)
            if opener is not None:
                await opener()
            return driver
        except OSError as e:
            log.warning("CI-V port %s didn't open: %s", path, e)
            return None

    async def run(self) -> int:
        self.log.start_session()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stop.set)
        tasks = [asyncio.create_task(follow_gpsd(self.position, self.cfg.gps.host, self.cfg.gps.port, self.stop)),
                 asyncio.create_task(self._fast_radio_poll())]
        if self.cfg.sdr.enabled:
            tasks.append(asyncio.create_task(self._sdr_loop()))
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

    async def _main_loop(self) -> bool:
        next_step = time.monotonic()
        while not self.stop.is_set():
            now = time.monotonic()
            events = await self.supervisor.tick(now)
            self.subband.radio = self.supervisor.driver if self.supervisor.mode is Mode.FULL else None
            got, self.gathered = self.gathered, Gathered(sdr=self.gathered.sdr)
            radio_state = self.supervisor.last_state
            if self._tx_seen and radio_state.link_up:
                radio_state = replace(radio_state, transmitting=True)   # a key-up shorter than a step still counts
            self._tx_seen = False
            fix = self.position.current()
            out = await self.core.step(now, Inputs(
                fix=fix, fix_age_s=self.position.fix_age(), heard=got.heard, blinded=got.blinded,
                confirmations=got.confirmations, actions=got.actions, radio_events=events,
                radio_state=radio_state, mode=self.supervisor.mode, link=self.supervisor.link,
                sdr=got.sdr, night=self._night(fix)))
            self.latest = out
            if self.headunit is not None:
                await self.headunit.show(out)
            if out.halt:
                await asyncio.sleep(2.0)    # let the head unit show "Shutting down"
                return True
            next_step += STEP_S
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=max(0.0, next_step - time.monotonic()))
            except asyncio.TimeoutError:
                pass
        return False

    def _night(self, fix) -> bool:
        if fix is None:
            return False
        try:
            from datetime import datetime, timezone

            from scout.sun import is_night
        except ImportError:
            return False
        return is_night(fix.lat, fix.lon, datetime.now(timezone.utc))

    def _sdr_targets(self) -> list[int]:
        """Output frequencies worth listening for: listings within the look-ahead."""
        fix = self.position.last()
        if fix is None:
            return []
        reach = self.cfg.proposer.lookahead_km * 1000
        return [x.output_hz for x in self.listings
                if geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= reach]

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
            await _sleep_or(self.stop, 0.4)

    async def _sdr_loop(self) -> None:
        try:
            from scout.sdr import Discovery, RtlTcpClient
        except ImportError:
            return
        from scout.listen import Listener
        s = self.cfg.sdr
        client = RtlTcpClient(s.rtl_tcp_host, s.rtl_tcp_port, gain_tenths_db=int(s.gain_db * 10))
        discovery = Discovery(client, threshold_db=s.threshold_db, dwell_s=s.dwell_s)
        confirmer = self.build_confirmer()
        listener = Listener(client, confirmer) if confirmer is not None else None
        down = False
        while not self.stop.is_set():
            try:
                heard, blinded = await discovery.sweep(self._sdr_targets())
            except (OSError, asyncio.IncompleteReadError, RuntimeError) as e:
                self.gathered.sdr = Sdr.NONE
                if not down:
                    log.warning("SDR unavailable (%s); retrying every 5 s", e)   # once per outage
                    down = True
                await client.close()
                await _sleep_or(self.stop, 5.0)
                continue
            if down:
                log.info("SDR back")
                down = False
            self.gathered.sdr = Sdr.BLINDED if blinded else Sdr.OK
            self.gathered.blinded = self.gathered.blinded or blinded
            for hz, reading in heard.items():
                self.gathered.heard[hz] = max(reading.snr_db, self.gathered.heard.get(hz, -999.0))
            if listener is not None and heard and not blinded:
                try:
                    found = await listener.after_sweep(heard, self._candidates_by_hz(heard), self.core.confirmed_now)
                except (OSError, asyncio.IncompleteReadError, RuntimeError) as e:
                    log.warning("listening for an ID failed (%s)", e)
                    continue
                self.gathered.confirmations.extend(found)
        await client.close()

    def _candidates_by_hz(self, heard) -> dict[int, list]:
        """The listings near enough to be what was heard, by output frequency."""
        fix = self.position.last()
        reach = self.cfg.proposer.lookahead_km * 1000
        out: dict[int, list] = {}
        for x in self.listings:
            if x.output_hz in heard and (fix is None or geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude) <= reach):
                out.setdefault(x.output_hz, []).append(x)
        return out

    def build_confirmer(self):
        """The audio confirmer from the ID and tone modules, or None when they aren't installed."""
        try:
            from scout.confirm import build
        except ImportError:
            return None
        return build(self.cfg)

    def act(self, action: Action) -> None:
        """Called by the head unit link for each press that does something."""
        self.gathered.actions.append(action)

    def start_headunit(self, tasks: list) -> None:
        """Attaches the head unit link when its module is installed (see scout/headunit.py)."""
        try:
            from scout import headunit_link
        except ImportError:
            return
        self.headunit = headunit_link.attach(self, self.cfg.headunit.device, tasks)

    def start_phoneview(self) -> None:
        """Starts the phone view server when its module is installed (see scout/phoneview)."""
        if not self.cfg.phoneview.enabled:
            return
        try:
            from scout.phoneview import attach
        except ImportError:
            return
        self.phoneview = attach(self)


async def _sleep_or(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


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
