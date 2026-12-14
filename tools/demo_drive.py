#!/usr/bin/env python3
"""Watch Repeater Scout work on a simulated drive, with no GPS, SDR or radio.

A stand-in gpsd drives a path through your imported listings (north to
south), sped up, and a stand-in rtl_tcp puts each repeater within 25 km on
the air with its listed CTCSS tone. The real service runs against both, in
collect mode, with its own observation log (data/demo-observations.sqlite),
so your real log is untouched. Open the phone view to watch it hear, confirm
and propose.

From the repo:  python3 tools/demo_drive.py [--speedup 20] [--port 8080]
Needs numpy and an imported route (docs/data-setup.md).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import config as config_module  # noqa: E402
from scout import listings as listings_module  # noqa: E402
from scout.daemon import Scout  # noqa: E402
from scout.simulate import FakeGpsd, FakeRtlTcp, Truck, near_carriers  # noqa: E402


def route_path(listings: list, every: int = 8) -> list[tuple[float, float]]:
    """A rough path through the listings, north to south, smoothed by
    averaging runs of them."""
    pts = sorted(((x.latitude, x.longitude) for x in listings), key=lambda p: -p[0])
    path = []
    for i in range(0, len(pts), every):
        run = pts[i:i + every]
        path.append((sum(p[0] for p in run) / len(run), sum(p[1] for p in run) / len(run)))
    return path


async def main_async(args) -> int:
    cfg = config_module.load(args.config)
    listings = listings_module.load(Path(cfg.paths.listings_db))
    if len(listings) < 2:
        print("Import a route first: docs/data-setup.md", file=sys.stderr)
        return 1
    truck = Truck(route_path(listings), speed_mps=27.0, sim_speed_mps=27.0 * args.speedup)
    gps = await asyncio.start_server(FakeGpsd(truck).handle, "127.0.0.1", 0)
    rtl = await asyncio.start_server(FakeRtlTcp(near_carriers(truck, listings)).handle, "127.0.0.1", 0)
    demo_log = ROOT / "data" / "demo-observations.sqlite"
    cfg = replace(cfg,
                  radio=replace(cfg.radio, civ_device=""),
                  gps=replace(cfg.gps, host="127.0.0.1", port=gps.sockets[0].getsockname()[1]),
                  sdr=replace(cfg.sdr, enabled=True, rtl_tcp_host="127.0.0.1",
                              rtl_tcp_port=rtl.sockets[0].getsockname()[1], dwell_s=0.5),
                  phoneview=replace(cfg.phoneview, enabled=True, port=args.port),
                  headunit=replace(cfg.headunit, device="/nonexistent"),
                  paths=replace(cfg.paths, observations_db=str(demo_log)))
    print(f"Simulated drive: {len(truck.path)} waypoints, {args.speedup}x speed. "
          f"Phone view: http://scout.local:{args.port}/  (Ctrl-C to stop)")
    scout = Scout(cfg)
    run = asyncio.create_task(scout.run())
    try:
        started = asyncio.get_running_loop().time()
        while not run.done() and not truck.done:
            if args.seconds and asyncio.get_running_loop().time() - started >= args.seconds:
                break
            await asyncio.sleep(1.0)
        if not run.done():
            print("The simulated truck reached the end of the route." if truck.done else "Time's up.")
            await asyncio.sleep(5.0)
            scout.stop.set()
        await run
    finally:
        gps.close()
        rtl.close()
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
