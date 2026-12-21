"""Listings store: imports the operator's own RepeaterBook Plus Route
Search exports into a local SQLite database.

Each route needs two exports of the same Route Search:
  - the CSV export: callsign, place, both tones and the repeater's modes;
  - the Icom Repeater Group List: each repeater's position, and a D-STAR
    repeater's routing (its callsign with module letter, and its gateway).
They list the same repeaters in the same order, so their rows pair up one to
one. Every pair must agree on frequency and callsign, or nothing is imported.
Every listing in the pair is kept, whatever its band or mode: what to export
is the operator's choice, made for their own radio.

From the repo (the two files can come in either order):
  python3 -m scout.listings import EXPORT.csv GROUP-LIST.csv [--db PATH]

After importing, it checks the listings against every saved route
(scout/routes.py): how much of each road has a repeater near it, and
which stretches have none.

Data courtesy of RepeaterBook.com.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from scout import routes

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "listings.sqlite"

CSV_COLUMNS = ("Output Freq", "Input Freq", "Uplink Tone", "Downlink Tone", "Call",
               "Location", "County", "State", "Modes")
GROUP_COLUMNS = ("Repeater Call Sign", "Gateway Call Sign", "Frequency", "Mode", "Position",
                 "Latitude", "Longitude")
# US amateur repeater bands, for the import summary: (name, lowest Hz, highest Hz).
BANDS = (("10 m", 28_000_000, 29_700_000), ("6 m", 50_000_000, 54_000_000),
         ("2 m", 144_000_000, 148_000_000), ("1.25 m", 219_000_000, 225_000_000),
         ("70 cm", 420_000_000, 450_000_000), ("33 cm", 902_000_000, 928_000_000),
         ("23 cm", 1_240_000_000, 1_300_000_000))
_CTCSS = re.compile(r"\d{2,3}\.\d")
_DCS = re.compile(r"D([0-7]{3})")


@dataclass(frozen=True)
class Ctcss:
    hz: float                      # 107.2


@dataclass(frozen=True)
class Dcs:
    code: str                      # three octal digits: "023"


def parse_tone(text: str | None) -> Ctcss | Dcs | None:
    """A listed tone as a radio sends it: a CTCSS tone such as "107.2", or a DCS
    code such as "D023". Any other text, such as "100", "D099" or a DMR color
    code, is no tone."""
    if text and _CTCSS.fullmatch(text):
        return Ctcss(float(text))
    if text and (m := _DCS.fullmatch(text)):
        return Dcs(m[1])
    return None


class ImportRefused(Exception):
    """The exports can't be imported. The message says why and what to do."""


@dataclass(frozen=True)
class Listing:
    callsign: str | None           # None when RepeaterBook lists no callsign
    output_hz: int
    input_hz: int
    icom_mode: str                 # the group list's mode: FM, FM-N (narrow) or DV (D-STAR)
    tone_up: str | None            # as listed, such as "107.2" (CTCSS) or "D023" (DCS); parse_tone() reads it
    tone_down: str | None
    latitude: float
    longitude: float
    position_exact: bool           # False when RepeaterBook marks the position approximate
    location: str
    county: str
    state: str
    modes: str                     # every mode RepeaterBook lists, such as "FM AllStar EchoLink" or "DSTAR"
    dstar_repeater: str | None     # D-STAR only: callsign padded to 7 plus module, "W7ABC  B" (RPT1)
    dstar_gateway: str | None      # D-STAR only: the gateway, "W7ABC  G" (RPT2)


@dataclass(frozen=True)
class StoredListing(Listing):
    id: int                        # stable across re-imports of the same repeater


@dataclass(frozen=True)
class ImportReport:
    imported: int
    new: int
    total: int                     # listings in the database afterward
    by_band: dict[str, int]
    by_state: dict[str, int]


SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
  id             INTEGER PRIMARY KEY,
  callsign       TEXT,
  output_hz      INTEGER NOT NULL,
  input_hz       INTEGER NOT NULL,
  icom_mode      TEXT    NOT NULL,
  tone_up        TEXT,
  tone_down      TEXT,
  latitude       REAL    NOT NULL CHECK (latitude BETWEEN -90 AND 90),
  longitude      REAL    NOT NULL CHECK (longitude BETWEEN -180 AND 180),
  position_exact INTEGER NOT NULL CHECK (position_exact IN (0, 1)),
  location       TEXT    NOT NULL,
  county         TEXT    NOT NULL,
  state          TEXT    NOT NULL,
  modes          TEXT    NOT NULL,
  dstar_repeater TEXT,
  dstar_gateway  TEXT,
  source         TEXT    NOT NULL,  -- file name of the CSV export it last came from
  imported_at    TEXT    NOT NULL   -- UTC, ISO 8601
);
-- A repeater is its frequency, callsign and site. Frequency and callsign alone
-- aren't enough: one real export lists two repeaters 55 km apart that share both.
CREATE UNIQUE INDEX IF NOT EXISTS listings_identity
  ON listings (output_hz, ifnull(callsign, ''), latitude, longitude);
"""
_FIELDS = tuple(f.name for f in fields(Listing))


def band(hz: int) -> str:
    return next((name for name, lo, hi in BANDS if lo <= hz <= hi), "other")


def _hz(text: str, where: str) -> int:
    try:
        hz = Decimal(text.strip()) * 1_000_000
    except InvalidOperation:
        raise ImportRefused(f"{where}: unreadable frequency {text!r}") from None
    if hz != hz.to_integral_value():
        raise ImportRefused(f"{where}: frequency {text!r} is finer than 1 Hz")
    return int(hz)


def _tone(text: str) -> str | None:
    """Blank and CSQ (carrier squelch) mean no tone; anything else is kept as
    listed, for parse_tone() to read."""
    tone = text.strip()
    return None if tone in ("", "CSQ") else tone


def _base_callsign(group_call: str) -> str:
    """The group list adds a D-STAR module ("W7ABC  B") or a digit to repeated
    callsigns ("W7ABC2"), and writes NOCALL for none. Callsigns end in a letter."""
    words = group_call.split()
    base = re.sub(r"\d+$", "", words[0]) if words else ""
    return "" if base == "NOCALL" else base


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            return list(reader.fieldnames or []), list(reader)
    except (OSError, UnicodeDecodeError) as e:
        raise ImportRefused(f"{path.name}: can't read it ({e})") from None


def read_route(paths: list[Path]) -> tuple[list[Listing], Path]:
    """Parses one route's two exports. Returns the listings and the CSV export's path."""
    csvs, groups = [], []
    for path in paths:
        header, rows = _read(path)
        if all(c in header for c in CSV_COLUMNS):
            csvs.append((path, rows))
        elif all(c in header for c in GROUP_COLUMNS):
            groups.append((path, rows))
        else:
            raise ImportRefused(
                f"{path.name} isn't a RepeaterBook CSV export or an Icom Repeater Group List. "
                "Export both of those from the same Route Search.")
    if not groups:
        raise ImportRefused(
            "Missing the Icom Repeater Group List. The CSV export has no positions, and Repeater "
            "Scout needs each repeater's position. Export the Icom Repeater Group List from the "
            "same Route Search and import both files together.")
    if not csvs:
        raise ImportRefused(
            "Missing the CSV export. The Icom Repeater Group List has one tone per repeater and "
            "drops DCS codes, so Repeater Scout needs the CSV export from the same Route Search too.")
    if len(csvs) > 1 or len(groups) > 1:
        raise ImportRefused("Import one route at a time: one CSV export and one Icom Repeater Group List.")
    (csv_path, rows), (group_path, group_rows) = csvs[0], groups[0]
    if len(rows) != len(group_rows):
        raise ImportRefused(
            f"{csv_path.name} has {len(rows)} repeaters but {group_path.name} has {len(group_rows)}. "
            "Export both from the same Route Search, one right after the other.")

    listings = []
    for line, (row, grow) in enumerate(zip(rows, group_rows), start=2):
        where = f"{csv_path.name} line {line}"
        output_hz = _hz(row["Output Freq"], where)
        call = row["Call"].strip()
        if output_hz != _hz(grow["Frequency"], f"{group_path.name} line {line}") or \
                call != _base_callsign(grow["Repeater Call Sign"]):
            raise ImportRefused(
                f"Line {line} doesn't match: the CSV export lists {row['Output Freq']} {call or 'no callsign'}, "
                f"the group list {grow['Frequency']} {grow['Repeater Call Sign'].strip()}. "
                "Export both from the same Route Search, one right after the other.")
        if grow["Position"] not in ("Exact", "Approximate"):
            raise ImportRefused(f"{group_path.name} line {line}: unknown position kind {grow['Position']!r}")
        try:
            lat, lon = float(grow["Latitude"]), float(grow["Longitude"])
        except ValueError:
            raise ImportRefused(f"{group_path.name} line {line}: unreadable position") from None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ImportRefused(f"{group_path.name} line {line}: position {lat}, {lon} is off the map")
        dv = grow["Mode"].strip() == "DV"
        listings.append(Listing(
            callsign=call or None,
            output_hz=output_hz,
            input_hz=_hz(row["Input Freq"], where),
            icom_mode=grow["Mode"].strip(),
            tone_up=_tone(row["Uplink Tone"]),
            tone_down=_tone(row["Downlink Tone"]),
            latitude=lat,
            longitude=lon,
            position_exact=grow["Position"] == "Exact",
            location=row["Location"].strip(),
            county=row["County"].strip(),
            state=row["State"].strip(),
            modes=" ".join(row["Modes"].split()),
            dstar_repeater=grow["Repeater Call Sign"] if dv else None,
            dstar_gateway=(grow["Gateway Call Sign"] or None) if dv else None,
        ))
    return listings, csv_path


def import_route(paths: list[Path], db: Path = DEFAULT_DB) -> ImportReport:
    """Reads one route's two exports and adds or updates its listings in one
    transaction. A listing already in the database keeps its id."""
    listings, csv_path = read_route(paths)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cols = (*_FIELDS, "source", "imported_at")
    upsert = (
        f"INSERT INTO listings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
        "ON CONFLICT (output_hz, ifnull(callsign, ''), latitude, longitude) DO UPDATE SET "
        + ", ".join(f"{c} = excluded.{c}" for c in cols if c not in ("output_hz", "callsign", "latitude", "longitude")))
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    try:
        with con:
            con.executescript(SCHEMA)
            before = con.execute("SELECT count(*) FROM listings").fetchone()[0]
            con.executemany(upsert, [(*asdict(x).values(), csv_path.name, now) for x in listings])
            freqs = [hz for hz, in con.execute("SELECT output_hz FROM listings ORDER BY output_hz")]
            by_state = dict(con.execute(
                "SELECT state, count(*) FROM listings GROUP BY state ORDER BY count(*) DESC, state"))
    finally:
        con.close()
    by_band = collections.Counter(band(hz) for hz in freqs)   # in frequency order
    return ImportReport(len(listings), len(freqs) - before, len(freqs), dict(by_band), by_state)


def load(db: Path = DEFAULT_DB) -> list[StoredListing]:
    """Every listing in the database, oldest first. An empty list if there's no database yet."""
    if not db.exists():
        return []
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute("SELECT * FROM listings ORDER BY id").fetchall()
    finally:
        con.close()
    out = []
    for row in rows:
        values = {name: row[name] for name in (*_FIELDS, "id")}
        values["position_exact"] = bool(values["position_exact"])
        out.append(StoredListing(**values))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m scout.listings", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="import one route's CSV export and Icom Repeater Group List")
    imp.add_argument("files", nargs="+", type=Path, help="the CSV export and the Icom Repeater Group List")
    imp.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"database file (default: {DEFAULT_DB})")
    imp.add_argument("--routes", type=Path, default=routes.DEFAULT_DIR,
                     help=f"saved routes to check the import against (default: {routes.DEFAULT_DIR})")
    args = parser.parse_args(argv)
    try:
        report = import_route(args.files, args.db)
    except ImportRefused as e:
        print(f"Import refused: {e}", file=sys.stderr)
        return 1
    print(f"Imported {report.imported} listings ({report.new} new, {report.imported - report.new} already there).")
    print(f"{args.db} now holds {report.total}: "
          + ", ".join(f"{n} on {name}" for name, n in report.by_band.items()) + ".")
    print("By state: " + ", ".join(f"{state} {n}" for state, n in report.by_state.items()) + ".")
    try:
        saved = routes.load_all(args.routes)
    except routes.RouteRefused as e:
        print(f"The import is done, but it couldn't be checked against your routes: {e}", file=sys.stderr)
    else:
        points = [(x.latitude, x.longitude) for x in load(args.db)]
        for route in saved:
            print("\n".join(routes.describe(route, points)))
        if not saved:
            print("No saved route to check this import against. Add the route you searched: "
                  "python3 -m scout.routes add FILE (docs/data-setup.md).")
    print("Data courtesy of RepeaterBook.com.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
