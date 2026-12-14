"""Routes (ISC-72): the roads the operator drives, drawn in Google My Maps (or
any mapping tool that exports GPX) and saved on the Pi. A saved route checks
that a RepeaterBook import covers it (ISC-73) and shapes the offline map to a
corridor along it (ISC-74).

From the repo:
  python3 -m scout.routes add FILE [--name NAME]   a My Maps KML or KMZ export, or a GPX file
  python3 -m scout.routes list
  python3 -m scout.routes remove NAME
  python3 -m scout.routes region --out FILE        the map's corridor, for tools/fetch_map.sh
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from scout import geo

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data" / "routes"
CORRIDOR_M = 25_000   # each side of the road, for the import check and the map
SAMPLE_M = 1_000      # the import check looks for a repeater every km along the road
MIN_GAP_M = 20_000    # the shortest stretch without a repeater worth naming

LatLon = tuple[float, float]


class RouteRefused(Exception):
    """The file can't be read as a route. The message says why and what to do."""


@dataclass(frozen=True)
class Route:
    name: str
    lines: tuple[tuple[LatLon, ...], ...]  # each in driving order; a file can hold several
    stops: tuple[str, ...]                 # the stops the file names, in order; often none


@dataclass(frozen=True)
class Gap:
    start_m: float                         # distance along the route
    end_m: float
    start: LatLon
    end: LatLon


@dataclass(frozen=True)
class Coverage:
    length_m: float
    covered_m: float                       # road with a repeater within the corridor
    gaps: tuple[Gap, ...]                  # stretches of MIN_GAP_M or more without one


# Reading route files

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _point(lat: float, lon: float, where: str) -> LatLon:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise RouteRefused(f"{where} has a point off the globe: latitude {lat}, longitude {lon}.")
    return round(lat, 5), round(lon, 5)


def _xml(data: bytes, where: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as e:
        raise RouteRefused(f"{where} isn't readable XML ({e}). Export it again.") from None


def _kml(data: bytes, where: str) -> tuple[list[tuple[LatLon, ...]], list[str]]:
    """Every line in the file, and the named points that share a layer with a
    line: in a My Maps directions layer, those are the stops."""
    lines: list[tuple[LatLon, ...]] = []
    stops: list[str] = []
    root = _xml(data, where)
    for layer in root.iter():
        if _local(layer.tag) not in ("kml", "Document", "Folder"):
            continue
        layer_lines, layer_stops = [], []
        for placemark in (c for c in layer if _local(c.tag) == "Placemark"):
            name = next(((c.text or "").strip() for c in placemark if _local(c.tag) == "name"), "")
            for geometry in placemark.iter():
                if _local(geometry.tag) == "LineString":
                    text = next((c.text or "" for c in geometry if _local(c.tag) == "coordinates"), "")
                    layer_lines.append(tuple(_kml_point(item, where) for item in text.split()))
            if name and any(_local(g.tag) == "Point" for g in placemark.iter()):
                layer_stops.append(name)
        lines += layer_lines
        if layer_lines:
            stops += layer_stops
    if not lines and any(_local(e.tag) == "NetworkLink" for e in root.iter()):
        raise RouteRefused(f"{where} holds only a link to Google, not the route. Export it again with "
                           "\"Keep data up to date with network link KML\" unchecked.")
    # Chained directions layers each name the stop where they meet.
    return lines, [s for i, s in enumerate(stops) if i == 0 or s != stops[i - 1]]


def _kml_point(item: str, where: str) -> LatLon:
    try:
        lon, lat = (float(v) for v in item.split(",")[:2])
    except ValueError:
        raise RouteRefused(f"{where} has a coordinate that isn't longitude,latitude: {item!r}.") from None
    return _point(lat, lon, where)


def _gpx(data: bytes, where: str) -> tuple[list[tuple[LatLon, ...]], list[str]]:
    """The file's track segments or, with none, its routes. Planners such as
    OsmAnd save a planned route as both: the track follows the road, and the
    route holds only its turning points. A Garmin route carries the road's
    shape between its points as gpxx:rpt. GPX names no stops."""
    root = _xml(data, where)
    tracks = [tuple(_gpx_point(p, where) for p in seg if _local(p.tag) == "trkpt")
              for seg in root.iter() if _local(seg.tag) == "trkseg"]
    if any(len(track) >= 2 for track in tracks):
        return tracks, []
    lines = []
    for rte in (e for e in root.iter() if _local(e.tag) == "rte"):
        line: list[LatLon] = []
        for rtept in (c for c in rte if _local(c.tag) == "rtept"):
            line.append(_gpx_point(rtept, where))
            line += [_gpx_point(r, where) for r in rtept.iter() if _local(r.tag) == "rpt"]
        lines.append(tuple(line))
    return lines, []


def _gpx_point(element: ElementTree.Element, where: str) -> LatLon:
    try:
        return _point(float(element.get("lat", "")), float(element.get("lon", "")), where)
    except ValueError:
        raise RouteRefused(f"{where} has a point without a latitude and longitude.") from None


def _kmz(data: bytes, where: str) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as kmz:
            names = sorted((n for n in kmz.namelist() if n.lower().endswith(".kml")),
                           key=lambda n: n != "doc.kml")
            if not names:
                raise RouteRefused(f"{where} holds no KML file. Export it from My Maps again.")
            return kmz.read(names[0])
    except zipfile.BadZipFile:
        raise RouteRefused(f"{where} isn't a KMZ file. Export it from My Maps again.") from None


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")
    if not slug:
        raise RouteRefused(f"{text!r} can't be a route's name. Name it with --name, such as --name or-az.")
    return slug


def read_file(path: Path, name: str | None = None) -> Route:
    """Reads a route from a Google My Maps export (KML or KMZ) or a GPX file.
    The route's name is the file's name unless one is given."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise RouteRefused(f"Can't read {path}: {e.strerror}.") from None
    suffix = path.suffix.lower()
    if suffix == ".kmz":
        lines, stops = _kml(_kmz(data, path.name), path.name)
    elif suffix == ".kml":
        lines, stops = _kml(data, path.name)
    elif suffix == ".gpx":
        lines, stops = _gpx(data, path.name)
    else:
        raise RouteRefused(f"{path.name} isn't a KML, KMZ or GPX file. Export the route from Google My Maps "
                           "as KML or KMZ, or from another mapping tool as GPX.")
    lines = [line for line in lines if len(line) >= 2]
    if not lines:
        raise RouteRefused(f"{path.name} has no route line in it. In Google My Maps, add directions "
                           "for your route, then export the map (docs/data-setup.md, step 1).")
    return Route(_slug(name or path.stem), tuple(lines), tuple(stops))


# Saved routes: one GeoJSON file each, named after the route

def save(route: Route, directory: Path = DEFAULT_DIR) -> Path:
    """Saves the route, replacing one of the same name."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{route.name}.geojson"
    feature = {"type": "Feature", "properties": {"stops": list(route.stops)},
               "geometry": {"type": "MultiLineString",
                            "coordinates": [[[lon, lat] for lat, lon in line] for line in route.lines]}}
    part = path.with_suffix(".part")
    part.write_text(json.dumps(feature) + "\n")
    part.replace(path)
    return path


def load_all(directory: Path = DEFAULT_DIR) -> list[Route]:
    """Every saved route, by name. An empty list if none is saved. A file
    that isn't a saved route is refused by name."""
    if not directory.is_dir():
        return []
    out = []
    for path in sorted(directory.glob("*.geojson")):
        try:
            feature = json.loads(path.read_text())
            lines = tuple(tuple((float(lat), float(lon)) for lon, lat, *_ in line)
                          for line in feature["geometry"]["coordinates"])
            stops = tuple(str(s) for s in feature["properties"].get("stops", ()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise RouteRefused(f"{path} isn't a saved route ({type(e).__name__}: {e}). "
                               "Delete it, then add the route again.") from None
        out.append(Route(path.stem, lines, stops))
    return out


# Coverage: is there a repeater near every stretch of the road?

def _length(line: tuple[LatLon, ...]) -> float:
    return sum(geo.distance_m(*a, *b) for a, b in zip(line, line[1:]))


def length_m(route: Route) -> float:
    return sum(_length(line) for line in route.lines)


def _samples(line: tuple[LatLon, ...], step_m: float, start_m: float):
    """(distance along the route, point) every step_m along one line, and at
    its ends. start_m is how far along the route the line starts."""
    along = start_m
    yield along, line[0]
    next_at = along + step_m
    for a, b in zip(line, line[1:]):
        seg = geo.distance_m(*a, *b)
        while next_at < along + seg:
            f = (next_at - along) / seg
            yield next_at, (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))
            next_at += step_m
        along += seg
    yield along, line[-1]


def _near(point: LatLon, points: list[LatLon], corridor_m: float) -> bool:
    lat, lon = point
    max_dlat = corridor_m / 110_000          # a cheap test before the exact distance
    return any(abs(plat - lat) <= max_dlat and geo.distance_m(lat, lon, plat, plon) <= corridor_m
               for plat, plon in points)


def coverage(route: Route, points: list[LatLon], corridor_m: float = CORRIDOR_M) -> Coverage:
    """How much of the road has one of the points (the listings) within
    corridor_m, and the stretches of MIN_GAP_M or more that have none. Each
    line's quiet stretches are its own: separate roads never join into one."""
    quiet: list[Gap] = []
    start = 0.0
    for line in route.lines:
        end = start + _length(line)
        run: list[tuple[float, LatLon]] = []
        for along, point in [*_samples(line, SAMPLE_M, start), (None, None)]:
            if along is not None and not _near(point, points, corridor_m):
                run.append((along, point))
                continue
            if run:
                # The quiet road reaches about half a sample past its first and last quiet samples.
                quiet.append(Gap(max(start, run[0][0] - SAMPLE_M / 2), min(end, run[-1][0] + SAMPLE_M / 2),
                                 run[0][1], run[-1][1]))
                run = []
        start = end
    uncovered = sum(g.end_m - g.start_m for g in quiet)
    return Coverage(start, max(0.0, start - uncovered),
                    tuple(g for g in quiet if g.end_m - g.start_m >= MIN_GAP_M))


def describe(route: Route, cov: Coverage, corridor_m: float = CORRIDOR_M) -> list[str]:
    """The coverage, in words, for the import and for `routes add` and `list`."""
    def km(m: float) -> str:
        return f"{m / 1000:,.0f}"
    pct = 100 * cov.covered_m / cov.length_m if cov.length_m else 0.0
    out = [f"Route {route.name}: a repeater is within {km(corridor_m)} km "
           f"({corridor_m / geo.METRES_PER_MILE:.0f} mi) of the road along {km(cov.covered_m)} "
           f"of its {km(cov.length_m)} km ({pct:.0f}%)."]
    if cov.gaps:
        out.append(f"  No repeater within {km(corridor_m)} km of these stretches:")
        for g in cov.gaps:
            out.append(f"    km {km(g.start_m)} to {km(g.end_m)} ({km(g.end_m - g.start_m)} km), "
                       f"from {g.start[0]:.3f},{g.start[1]:.3f} to {g.end[0]:.3f},{g.end[1]:.3f}")
        out.append("  If your RepeaterBook Route Search followed this road, they're just quiet. "
                   "If it didn't, run it again with towns along this road added as waypoints "
                   "(docs/data-setup.md, step 4).")
    return out


# The map's corridor

def _simplify(line: tuple[LatLon, ...], tolerance_m: float) -> list[LatLon]:
    """Douglas-Peucker: the fewest points that stay within tolerance_m of the line."""
    if len(line) < 3:
        return list(line)
    kx = 111_320 * math.cos(math.radians(sum(p[0] for p in line) / len(line)))
    xy = [(lon * kx, lat * 110_574) for lat, lon in line]

    def off(m: int, i: int, j: int) -> float:
        (x, y), (x1, y1), (x2, y2) = xy[m], xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        return math.hypot(x - x1 - t * dx, y - y1 - t * dy)

    keep = {0, len(xy) - 1}
    stack = [(0, len(xy) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        far = max(range(i + 1, j), key=lambda m: off(m, i, j))
        if off(far, i, j) > tolerance_m:
            keep.add(far)
            stack += [(i, far), (far, j)]
    return [line[k] for k in sorted(keep)]


def _capsule(a: LatLon, b: LatLon, r: float) -> list[list[float]]:
    """A ring around the segment a-b at distance r: round at both ends."""
    brg = geo.bearing_deg(*a, *b) if a != b else 0.0
    ring = [geo.destination(*a, brg + 90 + 45 * k, r) for k in range(5)]   # around the back of a
    ring += [geo.destination(*b, brg - 90 + 45 * k, r) for k in range(5)]  # around the front of b
    ring.append(ring[0])
    return [[round(lon, 5), round(lat, 5)] for lat, lon in ring]


def corridor_region(routes: list[Route], corridor_m: float = CORRIDOR_M) -> dict:
    """GeoJSON covering corridor_m either side of every route, as the pmtiles
    tool's --region takes it: one rounded strip per stretch of road."""
    tolerance = corridor_m / 10
    # Wide enough that the strips' eight-sided ends, around a line simplified
    # by up to `tolerance`, still reach corridor_m from the road everywhere.
    radius = (corridor_m + tolerance) / math.cos(math.pi / 8)
    polygons = []
    for route in routes:
        for line in route.lines:
            points = _simplify(line, tolerance)
            polygons += [[_capsule(a, b, radius)] for a, b in zip(points, points[1:])]
    return {"type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {},
                          "geometry": {"type": "MultiPolygon", "coordinates": polygons}}]}


# Command line

NO_ROUTES = "No routes saved. Add one first: python3 -m scout.routes add FILE (docs/data-setup.md)."


def main(argv: list[str] | None = None) -> int:
    from scout import listings

    parser = argparse.ArgumentParser(prog="python3 -m scout.routes", description=__doc__.split("\n\n")[0])
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help=f"saved routes (default: {DEFAULT_DIR})")
    parser.add_argument("--db", type=Path, default=listings.DEFAULT_DB,
                        help=f"listings database (default: {listings.DEFAULT_DB})")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="save a route from a Google My Maps KML or KMZ export, or a GPX file")
    add.add_argument("file", type=Path)
    add.add_argument("--name", help="the route's name (default: the file's name)")
    sub.add_parser("list", help="the saved routes, and how well your listings cover each")
    remove = sub.add_parser("remove", help="delete a saved route")
    remove.add_argument("name")
    region = sub.add_parser("region", help="write the map's corridor along every saved route, as GeoJSON")
    region.add_argument("--out", type=Path, required=True)
    region.add_argument("--corridor-km", type=float, default=CORRIDOR_M / 1000,
                        help=f"how far either side of the road (default: {CORRIDOR_M // 1000})")
    args = parser.parse_args(argv)

    if args.command == "add":
        try:
            route = read_file(args.file, args.name)
        except RouteRefused as e:
            print(f"Route refused: {e}", file=sys.stderr)
            return 1
        existed = (args.dir / f"{route.name}.geojson").exists()
        path = save(route, args.dir)
        print(f"{'Replaced' if existed else 'Saved'} route {route.name} ({length_m(route) / 1000:,.0f} km) in {path}.")
        if route.stops:
            print("Its stops, in order: " + "; ".join(route.stops) + ".")
        points = [(x.latitude, x.longitude) for x in listings.load(args.db)]
        if points:
            print("\n".join(describe(route, coverage(route, points))))
        else:
            print("Next, run RepeaterBook's Route Search with the same stops and import its exports "
                  "(docs/data-setup.md).")
        return 0

    try:
        routes = load_all(args.dir)
    except RouteRefused as e:
        print(e, file=sys.stderr)
        return 1
    if args.command == "list":
        if not routes:
            print(NO_ROUTES)
            return 0
        points = [(x.latitude, x.longitude) for x in listings.load(args.db)]
        for route in routes:
            stops = f", stops: {'; '.join(route.stops)}" if route.stops else ""
            print(f"{route.name}: {length_m(route) / 1000:,.0f} km{stops}.")
            if points:
                print("\n".join("  " + line for line in describe(route, coverage(route, points))))
        if not points:
            print("No listings imported yet (docs/data-setup.md).")
        return 0

    if args.command == "remove":
        try:
            path = args.dir / f"{_slug(args.name)}.geojson"
        except RouteRefused:
            path = None
        if path is None or not path.exists():
            names = ", ".join(r.name for r in routes) or "none"
            print(f"No route named {args.name}. Saved routes: {names}.", file=sys.stderr)
            return 1
        path.unlink()
        print(f"Removed route {path.stem}. Run tools/fetch_map.sh again to take it off the map.")
        return 0

    # region
    if not routes:
        print(NO_ROUTES, file=sys.stderr)
        return 1
    corridor_m = args.corridor_km * 1000
    args.out.write_text(json.dumps(corridor_region(routes, corridor_m)) + "\n")
    print(f"a {args.corridor_km:g} km corridor either side of "
          + ", ".join(f"{r.name} ({length_m(r) / 1000:,.0f} km)" for r in routes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
