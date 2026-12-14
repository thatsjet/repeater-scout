#!/usr/bin/env python3
"""Watch Repeater Scout work on a simulated drive, with no GPS, SDR or radio.

A stand-in gpsd drives a path through your imported listings (north to
south), sped up, and a stand-in rtl_tcp puts each repeater within 25 km on
the air with its listed CTCSS tone. They run as their own process, as the
real gpsd and rtl_tcp do, and the real service runs against them in collect
mode with its own observation log (data/demo-observations.sqlite), so your
real log is untouched. Open the phone view to watch it hear, confirm by tone
and propose.

From the repo:  python3 tools/demo_drive.py [--speedup 20] [--port 8080] [--seconds N]
Needs numpy and an imported route (docs/data-setup.md).
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import config as config_module  # noqa: E402
from scout import listings as listings_module  # noqa: E402
from scout.daemon import Scout  # noqa: E402
from scout.simulate import route_path  # noqa: E402,F401  (tests import it from here)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def main_async(args) -> int:
    cfg = config_module.load(args.config)
    if len(listings_module.load(Path(cfg.paths.listings_db))) < 2:
        print("Import a route first: docs/data-setup.md", file=sys.stderr)
        return 1
    gps_port, rtl_port = free_port(), free_port()
    sim = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "scout.simulate", "--listings", cfg.paths.listings_db, "--speedup", str(args.speedup),
        "--gps-port", str(gps_port), "--rtl-port", str(rtl_port), cwd=str(ROOT))
    await asyncio.sleep(2.0)            # let the stand-ins start listening
    demo_log = ROOT / "data" / "demo-observations.sqlite"
    cfg = replace(cfg,
                  radio=replace(cfg.radio, civ_device=""),
                  gps=replace(cfg.gps, host="127.0.0.1", port=gps_port),
                  sdr=replace(cfg.sdr, enabled=True, rtl_tcp_host="127.0.0.1", rtl_tcp_port=rtl_port, dwell_s=0.5),
                  phoneview=replace(cfg.phoneview, enabled=True, port=args.port),
                  headunit=replace(cfg.headunit, device="/nonexistent"),
                  paths=replace(cfg.paths, observations_db=str(demo_log)))
    print(f"Simulated drive at {args.speedup:g}x. Phone view: http://scout.local:{args.port}/  (Ctrl-C to stop)",
          flush=True)
    scout = Scout(cfg)
    run = asyncio.create_task(scout.run())
    finished = asyncio.create_task(sim.wait())
    try:
        started = asyncio.get_running_loop().time()
        while not run.done() and not finished.done():
            if args.seconds and asyncio.get_running_loop().time() - started >= args.seconds:
                break
            await asyncio.sleep(1.0)
        scout.stop.set()
        await run
    finally:
        if sim.returncode is None:
            sim.terminate()
        await sim.wait()
    print(f"Demo log: {demo_log}  (python3 -m scout.report --log {demo_log})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--speedup", type=float, default=20.0, help="how much faster than 27 m/s the truck moves")
    parser.add_argument("--port", type=int, default=8080, help="phone view port")
    parser.add_argument("--config", type=Path, default=config_module.DEFAULT_PATH)
    parser.add_argument("--seconds", type=float, default=0, help="stop after this long (0: run to the end)")
    args = parser.parse_args()
    try:
        return asyncio.run(main_async(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
