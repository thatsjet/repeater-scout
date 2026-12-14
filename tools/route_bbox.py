#!/usr/bin/env python3
"""Print the box around every repeater in the listings database, widened by a
margin, as min_lon,min_lat,max_lon,max_lat: the form `pmtiles extract --bbox`
takes. tools/fetch_map.sh calls it to size the offline map to your routes.

    python3 tools/route_bbox.py [--db data/listings.sqlite] [--margin 0.25]
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "listings.sqlite"
MAX_MERCATOR_LAT = 85.0511  # web map tiles stop here


def route_bbox(db: Path, margin_deg: float) -> tuple[float, float, float, float]:
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        row = con.execute(
            "SELECT min(longitude), min(latitude), max(longitude), max(latitude) FROM listings").fetchone()
    if row[0] is None:
        raise ValueError(f"{db} has no listings. Import your exports first (docs/data-setup.md).")
    min_lon, min_lat, max_lon, max_lat = row
    return (max(-180.0, min_lon - margin_deg), max(-MAX_MERCATOR_LAT, min_lat - margin_deg),
            min(180.0, max_lon + margin_deg), min(MAX_MERCATOR_LAT, max_lat + margin_deg))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--margin", type=float, default=0.25,
                        help="degrees added on every side (default 0.25, about 25 km)")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        print(f"No listings database at {args.db}. Import your exports first (docs/data-setup.md).",
              file=sys.stderr)
        return 1
    try:
        box = route_bbox(args.db, args.margin)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(",".join(f"{v:.4f}" for v in box))
    return 0


if __name__ == "__main__":
    sys.exit(main())
