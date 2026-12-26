"""What Repeater Scout has learned so far, for reading at home after a drive.

From the repo:  python3 -m scout.report
"""

from __future__ import annotations

import argparse
import collections
import sqlite3
import sys
from pathlib import Path

from scout import listings as listings_module
from scout.config import Config, ConfigError, load
from scout.core import coverage_from
from scout.liveness import TimesHeard, liveness
from scout.observations import DEFAULT_LOG
from scout.state import offset_sign


def summary(db: Path, log: Path, cfg: Config = Config()) -> str:
    listings = {x.id: x for x in listings_module.load(db)}
    times = TimesHeard(listings.values(), coverage_from(cfg))
    times.refresh(log)
    live = liveness(log, times.noise)
    lines = []
    trips = 0
    if log.exists():
        con = sqlite3.connect(log)
        try:
            trips = con.execute("SELECT count(*) FROM sessions").fetchone()[0]
        except sqlite3.OperationalError:
            trips = 0
        finally:
            con.close()
    lines.append(f"{trips} trip(s) logged; {len(listings)} listings; {len(live)} with evidence.")

    def name(i):
        x = listings.get(i)
        if x is None:
            return f"listing {i} (no longer in the listings)"
        return f"{x.output_hz / 1e6:.3f}{offset_sign(x)} {x.callsign or 'no call'} {x.location}, {x.state}"

    heard = sorted((lv for lv in live.values() if lv.heard_trips), key=lambda lv: (-lv.score, lv.listing_id))
    lines.append("")
    lines.append(f"Heard ({len(heard)}):")
    for lv in heard:
        mark = "confirmed" if lv.confirmed else "carrier only"
        lines.append(f"  {name(lv.listing_id)}: heard on {lv.heard_trips} of {lv.trips} trips, "
                     f"last {lv.last_heard}, {mark}")
    flagged = [lv for lv in live.values() if lv.flagged_silent]
    lines.append("")
    lines.append(f"Silent on 3 or more passes and never heard ({len(flagged)}):")
    for lv in sorted(flagged, key=lambda lv: lv.listing_id):
        lines.append(f"  {name(lv.listing_id)}: silent on {lv.silent_passes} passes")
    noisy = collections.Counter(listing_id for _, listing_id in times.noise)
    lines.append("")
    lines.append(f"A signal that never changed as you drove, so noise and not counted ({len(noisy)}):")
    for i in sorted(noisy):
        lines.append(f"  {name(i)}: on {noisy[i]} trip(s)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m scout.report", description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=listings_module.DEFAULT_DB)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args(argv)
    try:
        cfg = load()
    except ConfigError as e:
        parser.error(str(e))
    print(summary(args.db, args.log, cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
