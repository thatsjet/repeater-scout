"""Tests for scout/routes.py (ISC-72, ISC-73, ISC-74). Runs with `python3 -m unittest` or pytest.

Every road, stop and repeater here is made up.
"""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import geo, listings, routes  # noqa: E402
from scout.routes import Route, RouteRefused  # noqa: E402

START = (40.0, -105.0)


def road(km: float, bearing: float = 0.0, every_m: float = 1000.0, start=START) -> tuple:
    """A straight made-up road: a point every every_m for km kilometres."""
    n = int(km * 1000 / every_m)
    return tuple(tuple(round(v, 5) for v in geo.destination(*start, bearing, i * every_m)) for i in range(n + 1))


def along(line: tuple, km: float, off_km: float = 0.0) -> tuple[float, float]:
    """The point km along a road running north from START, off_km to its east."""
    lat, lon = geo.destination(*START, 0.0, km * 1000)
    return geo.destination(lat, lon, 90.0, off_km * 1000) if off_km else (lat, lon)


def my_maps_kml(line: tuple, stops: list[tuple[str, tuple[float, float]]]) -> str:
    """Shaped like a Google My Maps export with a directions layer, plus a
    pin in another layer that isn't a stop."""
    coords = "\n".join(f"            {lon},{lat},0" for lat, lon in line)
    pins = "".join(f"""
      <Placemark>
        <name>{name}</name>
        <styleUrl>#icon-1899-0288D1</styleUrl>
        <Point>
          <coordinates>
            {lon},{lat},0
          </coordinates>
        </Point>
      </Placemark>""" for name, (lat, lon) in stops)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>Test Route</name>
    <description/>
    <Folder>
      <name>Directions from Testville to Sample City</name>
      <Placemark>
        <name>Directions from Testville to Sample City</name>
        <styleUrl>#line-1267FF-5000</styleUrl>
        <LineString>
          <tessellate>1</tessellate>
          <coordinates>
{coords}
          </coordinates>
        </LineString>
      </Placemark>{pins}
    </Folder>
    <Folder>
      <name>Untitled layer</name>
      <Placemark>
        <name>Favorite diner</name>
        <Point>
          <coordinates>
            -104.5,40.5,0
          </coordinates>
        </Point>
      </Placemark>
    </Folder>
  </Document>
</kml>
"""


LINE = road(120)
STOPS = [("Testville", LINE[0]), ("Midway", LINE[60]), ("Sample City", LINE[-1])]


def gpx(segments: list[tuple]) -> str:
    body = "".join("<trkseg>" + "".join(f'<trkpt lat="{lat}" lon="{lon}"><ele>1500</ele></trkpt>'
                                         for lat, lon in seg) + "</trkseg>" for seg in segments)
    return ('<?xml version="1.0"?><gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">'
            f"<trk><name>Test</name>{body}</trk></gpx>")


def inside(point: tuple[float, float], region: dict) -> bool:
    """Ray casting over every polygon in the region's MultiPolygon."""
    lat, lon = point
    for polygon in region["features"][0]["geometry"]["coordinates"]:
        ring, hit = polygon[0], False
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                hit = not hit
        if hit:
            return True
    return False


def listings_db(path: Path, points: list[tuple[float, float]]) -> Path:
    with sqlite3.connect(path) as con:
        con.executescript(listings.SCHEMA)
        for i, (lat, lon) in enumerate(points):
            con.execute(
                "INSERT INTO listings (callsign, output_hz, input_hz, icom_mode, latitude, longitude,"
                " position_exact, location, county, state, modes, source, imported_at)"
                " VALUES (?, 146940000, 146340000, 'FM', ?, ?, 1, 'Testville', 'Alpha', 'Testland', 'FM',"
                " 'test.csv', '2026-12-14T00:00:00Z')", (f"KX0R{i}", lat, lon))
    return path


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text)
        return path


class ReadFile(Files):
    def test_a_my_maps_export_gives_the_road_and_the_stops_in_its_layer(self):
        route = routes.read_file(self.write("Test Route.kml", my_maps_kml(LINE, STOPS)))
        self.assertEqual(route.name, "test-route")
        self.assertEqual(route.lines, (LINE,))
        self.assertEqual(route.stops, ("Testville", "Midway", "Sample City"))

    def test_chained_directions_layers_name_the_stop_where_they_meet_once(self):
        first, second = my_maps_kml(LINE[:61], STOPS[:2]), my_maps_kml(LINE[60:], [STOPS[1], STOPS[2]])
        layer = second[second.index("<Folder>"):second.index("</Folder>") + len("</Folder>")]
        both = first.replace("</Document>", layer + "\n  </Document>")
        route = routes.read_file(self.write("two.kml", both))
        self.assertEqual(route.lines, (LINE[:61], LINE[60:]))
        self.assertEqual(route.stops, ("Testville", "Midway", "Sample City"))

    def test_a_network_link_export_says_to_uncheck_keep_data_up_to_date(self):
        link = ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
                "<NetworkLink><name>Test Route</name><Link><href>https://www.google.com/maps/d/kml?mid=x</href>"
                "</Link></NetworkLink></Document></kml>")
        with self.assertRaisesRegex(RouteRefused, "holds only a link to Google.*\"Keep data up to date"):
            routes.read_file(self.write("Test Route.kml", link))

    def test_a_kmz_export_reads_the_same(self):
        path = self.dir / "Test Route.kmz"
        with zipfile.ZipFile(path, "w") as kmz:
            kmz.writestr("doc.kml", my_maps_kml(LINE, STOPS))
        self.assertEqual(routes.read_file(path), routes.read_file(self.write("Test Route.kml", my_maps_kml(LINE, STOPS))))

    def test_a_gpx_track_gives_each_segment_and_no_stops(self):
        route = routes.read_file(self.write("trip.gpx", gpx([LINE[:50], LINE[50:]])), name="Up North")
        self.assertEqual((route.name, route.lines, route.stops), ("up-north", (LINE[:50], LINE[50:]), ()))

    def test_a_planner_gpx_with_a_track_and_its_turning_points_gives_only_the_track(self):
        # OsmAnd saves a planned route as both: <trk> follows the road, <rte> holds the turns
        turns = "".join(f'<rtept lat="{lat}" lon="{lon}"/>' for lat, lon in (LINE[0], LINE[60], LINE[-1]))
        text = gpx([LINE]).replace("</gpx>", f"<rte><name>Test</name>{turns}</rte></gpx>")
        self.assertEqual(routes.read_file(self.write("osmand.gpx", text)).lines, (LINE,))

    def test_a_garmin_route_keeps_the_road_shape_between_its_points(self):
        def rtept(i, shape):
            rpts = "".join(f'<gpxx:rpt lat="{LINE[k][0]}" lon="{LINE[k][1]}"/>' for k in shape)
            return (f'<rtept lat="{LINE[i][0]}" lon="{LINE[i][1]}"><name>P{i}</name><extensions>'
                    f"<gpxx:RoutePointExtension><gpxx:Subclass>0000</gpxx:Subclass>{rpts}"
                    "</gpxx:RoutePointExtension></extensions></rtept>")
        text = ('<?xml version="1.0"?><gpx version="1.1" creator="Garmin" xmlns="http://www.topografix.com/GPX/1/1" '
                'xmlns:gpxx="http://www.garmin.com/xmlschemas/GpxExtensions/v3"><rte><name>Test</name>'
                + rtept(0, range(1, 60)) + rtept(60, range(61, 120)) + rtept(120, ()) + "</rte></gpx>")
        self.assertEqual(routes.read_file(self.write("BaseCamp.GPX", text)).lines, (LINE,))

    def test_files_that_arent_a_route_are_refused_with_the_reason(self):
        only_pins = my_maps_kml((), STOPS).replace("<LineString>", "<Nothing>").replace("</LineString>", "</Nothing>")
        cases = {
            "route.txt": ("plain text", "isn't a KML, KMZ or GPX file"),
            "pins.kml": (only_pins, "has no route line"),
            "broken.kml": ("<kml><Document>", "isn't readable XML"),
            "words.kml": (my_maps_kml(LINE, []).replace(f"{LINE[3][1]},{LINE[3][0]},0", "east,north"),
                          "isn't longitude,latitude"),
            "space.kml": (my_maps_kml(LINE, []).replace(f"{LINE[3][1]},{LINE[3][0]},0", "-105,95,0"),
                          "off the globe"),
            "fake.kmz": ("not a zip", "isn't a KMZ file"),
            "bare.gpx": ('<gpx><trk><trkseg><trkpt lat="40"/><trkpt lat="41"/></trkseg></trk></gpx>',
                         "without a latitude and longitude"),
            "!!!.kml": (my_maps_kml(LINE, []), "can't be a route's name"),
        }
        for name, (text, reason) in cases.items():
            with self.subTest(name), self.assertRaises(RouteRefused) as caught:
                routes.read_file(self.write(name, text))
            self.assertIn(reason, str(caught.exception))
        with self.assertRaises(RouteRefused):
            routes.read_file(self.dir / "missing.kml")


class SaveAndLoad(Files):
    def test_a_saved_route_loads_back_the_same_and_saving_again_replaces_it(self):
        first = Route("test-route", (LINE[:40], LINE[40:]), ("Testville", "Sample City"))
        routes.save(first, self.dir)
        routes.save(Route("test-route", (LINE,), ()), self.dir)
        routes.save(Route("another", (LINE[:10],), ()), self.dir)
        self.assertEqual(routes.load_all(self.dir), [Route("another", (LINE[:10],), ()), Route("test-route", (LINE,), ())])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["another.geojson", "test-route.geojson"])
        routes.save(first, self.dir)
        self.assertEqual(routes.load_all(self.dir)[1], first)

    def test_a_file_that_isnt_a_saved_route_is_refused_by_name(self):
        routes.save(Route("good", (LINE,), ()), self.dir)
        (self.dir / "bad.geojson").write_text('{"type": "Feature", "properties": {}}')
        with self.assertRaisesRegex(RouteRefused, "bad.geojson isn't a saved route.*add the route again"):
            routes.load_all(self.dir)

    def test_no_saved_routes(self):
        self.assertEqual(routes.load_all(self.dir / "nowhere"), [])


class CoverageTests(unittest.TestCase):
    route = Route("north", (road(200),), ())

    def test_repeaters_all_along_the_road_cover_it(self):
        cov = routes.coverage(self.route, [along(LINE, km, off_km=10) for km in range(0, 201, 20)])
        self.assertAlmostEqual(cov.length_m, 200_000, delta=100)
        self.assertEqual((cov.covered_m, cov.gaps), (cov.length_m, ()))

    def test_repeaters_along_another_road_leave_the_whole_route_uncovered(self):
        cov = routes.coverage(self.route, [along(LINE, km, off_km=60) for km in range(0, 201, 10)])
        self.assertAlmostEqual(cov.covered_m, 0, delta=1)
        self.assertEqual(len(cov.gaps), 1)
        self.assertEqual((cov.gaps[0].start_m, round(cov.gaps[0].end_m)), (0, round(cov.length_m)))

    def test_a_quiet_stretch_is_named_and_a_short_one_isnt(self):
        hole = [along(LINE, km) for km in (*range(0, 61, 5), *range(140, 201, 5))]
        cov = routes.coverage(self.route, hole)
        self.assertEqual(len(cov.gaps), 1)
        gap = cov.gaps[0]
        self.assertAlmostEqual(gap.start_m, 85_000, delta=1_500)
        self.assertAlmostEqual(gap.end_m, 115_000, delta=1_500)
        self.assertAlmostEqual(gap.end_m - gap.start_m, 30_000, delta=1_100)
        self.assertAlmostEqual(gap.start[0], along(LINE, 85)[0], delta=0.02)
        self.assertAlmostEqual(cov.covered_m, cov.length_m - 30_000, delta=2_000)

        short = routes.coverage(self.route, [along(LINE, km) for km in (*range(0, 61, 5), *range(125, 201, 5))])
        self.assertEqual(short.gaps, ())
        self.assertAlmostEqual(short.covered_m, short.length_m - 15_000, delta=2_000)

    def test_quiet_ends_of_two_separate_roads_are_not_one_stretch(self):
        west, east = road(100), road(100, start=(35.0, -90.0))
        near_most = [geo.destination(*west[0], 0, km * 1000) for km in range(0, 66, 5)]
        near_most += [geo.destination(*east[0], 0, km * 1000) for km in range(40, 101, 5)]
        cov = routes.coverage(Route("two", (west, east), ()), near_most)
        self.assertEqual(cov.gaps, ())
        self.assertAlmostEqual(cov.covered_m, cov.length_m - 26_000, delta=1_500)   # 10 km and 15 km quiet ends

    def test_the_words_name_each_quiet_stretch_and_what_to_do(self):
        hole = [along(LINE, km) for km in (*range(0, 61, 5), *range(140, 201, 5))]
        text = "\n".join(routes.describe(self.route, routes.coverage(self.route, hole)))
        self.assertRegex(text, r"^Route north: a repeater is within 25 km \(16 mi\) of the road along 1[67]\d of its 200 km \(8\d%\)\.")
        self.assertRegex(text, r"\n    km 8\d to 11\d \(\d\d km\), from 40\.7\d\d,-105\.000 to 41\.0\d\d,-105\.000\n")
        self.assertIn("run it again with towns along this road added as waypoints", text)


class Region(unittest.TestCase):
    def test_the_corridor_holds_the_road_and_what_is_near_it_but_not_what_is_far(self):
        bend = road(80) + road(100, bearing=90, start=road(80)[-1])[1:]
        region = routes.corridor_region([Route("bend", (bend,), ())])
        for point in bend[::5]:
            self.assertTrue(inside(point, region), point)
        corner = bend[80]
        for bearing in range(0, 360, 30):
            self.assertTrue(inside(geo.destination(*corner, bearing, 22_000), region), bearing)
        for point in bend[::4]:
            for bearing in range(0, 360, 15):
                self.assertTrue(inside(geo.destination(*point, bearing, 24_900), region), (point, bearing))
        self.assertFalse(inside(geo.destination(*bend[40], 270, 35_000), region))
        self.assertFalse(inside(geo.destination(*bend[40], 90, 60_000), region))

    def test_a_long_straight_road_is_one_strip_and_a_wiggle_within_tolerance_is_dropped(self):
        wiggly = tuple(geo.destination(*p, 90, 500 if i % 2 else 0) for i, p in enumerate(road(200, every_m=100)))
        region = routes.corridor_region([Route("straight", (wiggly,), ())])
        self.assertEqual(len(region["features"][0]["geometry"]["coordinates"]), 1)

    def test_every_route_and_every_line_gets_a_corridor(self):
        east = road(50, bearing=90, start=(43.0, -100.0))
        region = routes.corridor_region([Route("a", (road(50),), ()), Route("b", (east, road(30, start=(45.0, -98.0))), ())])
        for point in (road(50)[25], east[25], road(30, start=(45.0, -98.0))[15]):
            self.assertTrue(inside(point, region), point)


class CommandLine(Files):
    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = routes.main(["--dir", str(self.dir / "routes"), "--db", str(self.dir / "listings.sqlite"), *args])
        return code, out.getvalue(), err.getvalue()

    def test_add_saves_the_route_and_names_the_stops_to_enter_in_repeaterbook(self):
        kml = self.write("Test Route.kml", my_maps_kml(LINE, STOPS))
        code, out, _ = self.run_cli("add", str(kml))
        self.assertEqual(code, 0)
        self.assertIn("Saved route test-route (120 km)", out)
        self.assertIn("Its stops, in order: Testville; Midway; Sample City.", out)
        self.assertIn("Next, run RepeaterBook's Route Search with the same stops", out)
        self.assertTrue((self.dir / "routes" / "test-route.geojson").is_file())
        self.assertIn("Replaced route test-route", self.run_cli("add", str(kml))[1])

    def test_add_with_listings_imported_checks_their_coverage(self):
        listings_db(self.dir / "listings.sqlite", [along(LINE, km, off_km=5) for km in range(0, 121, 20)])
        code, out, _ = self.run_cli("add", str(self.write("north.gpx", gpx([LINE]))))
        self.assertEqual(code, 0)
        self.assertIn("Route north: a repeater is within 25 km (16 mi) of the road along 120 of its 120 km (100%).", out)
        code, out, _ = self.run_cli("list")
        self.assertEqual(out.splitlines()[0], "north: 120 km.")
        self.assertIn("(100%)", out)

    def test_a_refused_file_saves_nothing(self):
        code, _, err = self.run_cli("add", str(self.write("route.txt", "hello")))
        self.assertEqual(code, 1)
        self.assertIn("Route refused:", err)
        self.assertFalse((self.dir / "routes").exists())

    def test_remove_takes_only_a_saved_route(self):
        routes.save(Route("north", (LINE,), ()), self.dir / "routes")
        (self.dir / "keep.geojson").write_text("{}")
        self.assertEqual(self.run_cli("remove", "../keep")[0], 1)
        self.assertEqual(self.run_cli("remove", "south")[0], 1)
        code, out, _ = self.run_cli("remove", "north")
        self.assertEqual(code, 0)
        self.assertIn("Run tools/fetch_map.sh again", out)
        self.assertEqual(routes.load_all(self.dir / "routes"), [])
        self.assertTrue((self.dir / "keep.geojson").exists())

    def test_region_writes_the_corridor_or_says_to_add_a_route_first(self):
        out_file = self.dir / "region.geojson"
        code, _, err = self.run_cli("region", "--out", str(out_file))
        self.assertEqual((code, out_file.exists()), (1, False))
        self.assertIn("python3 -m scout.routes add", err)
        routes.save(Route("north", (LINE,), ()), self.dir / "routes")
        code, out, _ = self.run_cli("region", "--out", str(out_file), "--corridor-km", "10")
        self.assertEqual((code, out.strip()), (0, "a 10 km corridor either side of north (120 km)"))
        region = json.loads(out_file.read_text())
        self.assertTrue(inside(geo.destination(*LINE[60], 90, 8_000), region))
        self.assertFalse(inside(geo.destination(*LINE[60], 90, 15_000), region))


if __name__ == "__main__":
    unittest.main()
