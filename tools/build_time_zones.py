# /// script
# requires-python = ">=3.11"
# dependencies = ["shapely==2.1.2", "numpy"]
# ///
"""Makes scout/borders/time-zones.json.gz, the time zone borders Repeater Scout
looks itself up in. Run it only to take a newer release, on a computer with uv:

    uv run tools/build_time_zones.py

It downloads one pinned release of timezone-boundary-builder (about 25 MB),
checks its SHA-256, and drops the finest detail, moving borders by up to about
half a kilometre.
Then it looks up points close to the borders with scout/timezone.py itself,
and writes nothing if one comes out wrong more than 1 km from a border.

Border data © OpenStreetMap contributors, Open Database License.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scout.timezone import BORDERS, Zones  # noqa: E402

RELEASE = "2026f"
SHA256 = "11f54e0db8493766dbf5e7c328930645232edf1005b3bd9cba5d159b7d125689"
URL = f"https://github.com/evansiroky/timezone-boundary-builder/releases/download/{RELEASE}/timezones-now.geojson.zip"
TOLERANCE_DEG = 0.01
PER_DEGREE = 10_000            # whole numbers of 1/10,000 degree, about 11 m
CHECK_POINTS = 4_000
KM_PER_DEGREE = 111.2


def main() -> int:
    raw = Path(sys.argv[1]).read_bytes() if len(sys.argv) > 1 else urllib.request.urlopen(URL, timeout=120).read()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        sys.exit("The download doesn't match its pinned SHA-256. Nothing written.")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        features = json.loads(z.read(z.namelist()[0]))["features"]
    features.sort(key=lambda f: f["properties"]["tzid"])
    names = [f["properties"]["tzid"] for f in features]
    exact = [shape(f["geometry"]) for f in features]
    zones = {name: [steps(ring) for part in shapely.get_parts(simple) for ring in (part.exterior, *part.interiors)]
             for name, simple in zip(names, shapely.coverage_simplify(exact, TOLERANCE_DEG))}
    body = json.dumps({"release": RELEASE, "per_degree": PER_DEGREE, "zones": zones}, separators=(",", ":"))
    packed = gzip.compress(body.encode(), 9, mtime=0)
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp) / BORDERS.name
        trial.write_bytes(packed)
        wrong, worst, where = check(Zones(trial), names, exact)
    print(f"{len(names)} zones, {len(packed) / 1000:.0f} KB. Of {CHECK_POINTS} points within 3 km of a border, "
          f"{wrong} came out wrong, the worst {worst:.2f} km from it ({where}).")
    if worst > 1.0:
        sys.exit("That's too coarse. Nothing written.")
    BORDERS.write_bytes(packed)
    print(f"Wrote {BORDERS.relative_to(ROOT)}")
    return 0


def steps(ring) -> list[list[int]]:
    """A ring as its first point, then the step to each next one, x apart from y: small numbers pack well."""
    points = np.rint(np.asarray(ring.coords)[:-1] * PER_DEGREE).astype(int)
    return [np.diff(axis, prepend=0).tolist() for axis in points.T]


def check(zones: Zones, names: list[str], exact: list) -> tuple[int, float, str]:
    """How many points near a border the packed file puts in the wrong zone, and how far the worst is from the
    border of a zone it was in or was put in. Zones overlap where a border is disputed, so either can be the near one."""
    rng = np.random.default_rng(1)
    corners = shapely.get_coordinates(exact)
    corners = corners[np.abs(corners[:, 1]) < 70]
    lon, lat = corners[rng.integers(len(corners), size=CHECK_POINTS)].T
    away, bearing = rng.uniform(0, 3, CHECK_POINTS) / KM_PER_DEGREE, rng.uniform(0, 2 * math.pi, CHECK_POINTS)
    lat, lon = lat + away * np.cos(bearing), lon + away * np.sin(bearing) / np.cos(np.radians(lat))
    points = shapely.points(lon, lat)
    truth: list[set[str]] = [set() for _ in points]
    for point, zone in shapely.STRtree(exact).query(points, predicate="within").T:
        truth[point].add(names[zone])
    wrong, worst, where = 0, 0.0, "none"
    for i, point in enumerate(points):
        got = zones.at(lat[i], lon[i])
        if got not in (truth[i] or {None}):
            wrong += 1
            off = min(exact[names.index(n)].boundary.distance(point) for n in (truth[i] | {got}) - {None}) * KM_PER_DEGREE
            if off > worst:
                worst, where = off, f"{lat[i]:.3f}, {lon[i]:.3f}: {got}, not {' or '.join(sorted(truth[i])) or 'the sea'}"
    return wrong, worst, where


if __name__ == "__main__":
    sys.exit(main())
