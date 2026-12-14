"""The observation log (ISC-13, ISC-21, ISC-54, ISC-56) and the pass tracker
that fills it.

A pass is one trip through a listing's expected coverage: it opens when the
truck comes within the listing's coverage radius and closes when it leaves.
While it's open, the tracker adds up dwell time and, separately, the seconds
the listing's output frequency carried a signal. A closed pass is recorded as
heard or silent, unless it was too short to judge. Seconds when the receiver
was blinded by a nearby transmission (ISC-56), or when there was no valid
fix, count toward neither.

Every row carries the position, fix age and fix time it was recorded at
(ISC-13), the receiver that made it (SDR or radio) and the session's mode at
the time (ISC-54).

The log is its own SQLite file, data/observations.sqlite, so re-importing
listings never touches it.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from scout import geo

DEFAULT_LOG = Path(__file__).resolve().parent.parent / "data" / "observations.sqlite"
MAX_STEP_S = 5.0  # a gap longer than this between updates (a stall) counts as only this much

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id          INTEGER PRIMARY KEY,
  started_at  TEXT NOT NULL,
  ended_at    TEXT
);
CREATE TABLE IF NOT EXISTS passes (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES sessions(id),
  listing_id  INTEGER NOT NULL,
  receiver    TEXT NOT NULL CHECK (receiver IN ('sdr', 'radio')),
  mode        TEXT NOT NULL CHECK (mode IN ('collect', 'full')),
  result      TEXT NOT NULL CHECK (result IN ('heard', 'silent')),
  dwell_s     REAL NOT NULL,
  heard_s     REAL NOT NULL,
  confirmed   INTEGER NOT NULL CHECK (confirmed IN (0, 1)),
  started_at  TEXT NOT NULL,
  ended_at    TEXT NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, fix_age_s REAL NOT NULL, fix_time TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS detections (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES sessions(id),
  ts          TEXT NOT NULL,
  receiver    TEXT NOT NULL,
  mode        TEXT NOT NULL,
  output_hz   INTEGER NOT NULL,
  level_db    REAL,
  lat REAL NOT NULL, lon REAL NOT NULL, fix_age_s REAL NOT NULL, fix_time TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmations (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES sessions(id),
  ts          TEXT NOT NULL,
  listing_id  INTEGER NOT NULL,
  method      TEXT NOT NULL CHECK (method IN ('cw', 'voice', 'ctcss', 'dstar')),
  value       TEXT NOT NULL,
  receiver    TEXT NOT NULL,
  mode        TEXT NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, fix_age_s REAL NOT NULL, fix_time TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS blinded (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES sessions(id),
  started_at  TEXT NOT NULL,
  ended_at    TEXT NOT NULL,
  reason      TEXT NOT NULL CHECK (reason IN ('transmitting', 'clipping'))
);
CREATE INDEX IF NOT EXISTS passes_listing ON passes (listing_id);
CREATE INDEX IF NOT EXISTS confirmations_listing ON confirmations (listing_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ObservationLog:
    """Writes the log. Each write is its own transaction, so a power cut loses
    at most the row being written."""

    def __init__(self, path: Path = DEFAULT_LOG, now: Callable[[], str] = utc_now):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._now = now
        self.con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        self.con.executescript(SCHEMA)
        self.session_id: int | None = None

    def start_session(self) -> int:
        cur = self.con.execute("INSERT INTO sessions (started_at) VALUES (?)", (self._now(),))
        self.session_id = cur.lastrowid
        return self.session_id

    def end_session(self) -> None:
        if self.session_id is not None:
            self.con.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (self._now(), self.session_id))

    def _session(self) -> int:
        if self.session_id is None:
            raise RuntimeError("start_session() first")
        return self.session_id

    def record_pass(self, listing_id: int, receiver: str, mode: str, heard: bool, dwell_s: float,
                    heard_s: float, confirmed: bool, started_at: str, stamp: dict) -> None:
        self.con.execute(
            "INSERT INTO passes (session_id, listing_id, receiver, mode, result, dwell_s, heard_s, confirmed,"
            " started_at, ended_at, lat, lon, fix_age_s, fix_time) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self._session(), listing_id, receiver, mode, "heard" if heard else "silent", round(dwell_s, 1),
             round(heard_s, 1), int(confirmed), started_at, self._now(),
             stamp["lat"], stamp["lon"], stamp["fix_age_s"], stamp["fix_time"]))

    def record_detection(self, receiver: str, mode: str, output_hz: int, level_db: float | None,
                         stamp: dict) -> None:
        self.con.execute(
            "INSERT INTO detections (session_id, ts, receiver, mode, output_hz, level_db, lat, lon, fix_age_s,"
            " fix_time) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self._session(), self._now(), receiver, mode, output_hz, level_db,
             stamp["lat"], stamp["lon"], stamp["fix_age_s"], stamp["fix_time"]))

    def record_confirmation(self, listing_id: int, method: str, value: str, receiver: str, mode: str,
                            stamp: dict) -> None:
        self.con.execute(
            "INSERT INTO confirmations (session_id, ts, listing_id, method, value, receiver, mode, lat, lon,"
            " fix_age_s, fix_time) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (self._session(), self._now(), listing_id, method, value, receiver, mode,
             stamp["lat"], stamp["lon"], stamp["fix_age_s"], stamp["fix_time"]))

    def record_blinded(self, started_at: str, ended_at: str, reason: str) -> None:
        self.con.execute("INSERT INTO blinded (session_id, started_at, ended_at, reason) VALUES (?,?,?,?)",
                         (self._session(), started_at, ended_at, reason))

    def close(self) -> None:
        self.con.close()


class CoverageListing:
    """What the tracker needs from a listing."""
    id: int
    output_hz: int
    latitude: float
    longitude: float


@dataclass
class _OpenPass:
    listing_id: int
    started_at: str
    dwell_s: float = 0.0
    heard_s: float = 0.0
    confirmed: bool = False


@dataclass
class PassTracker:
    """Turns a stream of position updates into heard and silent passes."""
    log: ObservationLog
    listings: Iterable
    coverage_m: Callable[[object], float]
    receiver: str = "sdr"
    min_dwell_s: float = 300.0     # a silent pass shorter than this is too short to judge
    _open: dict[int, _OpenPass] = field(default_factory=dict)
    _last: float | None = None
    _last_stamp: dict | None = None

    def __post_init__(self) -> None:
        self.listings = list(self.listings)

    def update(self, now: float, stamp: dict | None, mode: str, blinded: bool,
               heard_hz: set[int] = frozenset(), confirmed_ids: set[int] = frozenset()) -> None:
        """One tick. stamp is PositionService.stamp(): None with no valid fix.
        heard_hz holds the output frequencies that carried a signal since the
        last tick; confirmed_ids the listings whose ID or tone matched."""
        dt = 0.0 if self._last is None else min(max(0.0, now - self._last), MAX_STEP_S)
        self._last = now
        if stamp is None:
            return  # no position: passes stay open, but nothing counts (ISC-12)
        self._last_stamp = stamp
        inside = {x.id: x for x in self.listings
                  if geo.distance_m(stamp["lat"], stamp["lon"], x.latitude, x.longitude) <= self.coverage_m(x)}
        for listing_id in [i for i in self._open if i not in inside]:
            self._close(listing_id, mode, stamp)
        for listing_id, listing in inside.items():
            p = self._open.setdefault(listing_id, _OpenPass(listing_id, utc_now()))
            if blinded:
                continue  # blinded seconds count as neither heard nor silent (ISC-56)
            p.dwell_s += dt
            if listing.output_hz in heard_hz:
                p.heard_s += dt or 1.0
            if listing_id in confirmed_ids:
                p.confirmed = True

    def close_all(self, mode: str) -> None:
        """Ends every open pass, at session end."""
        if self._last_stamp is None:
            self._open.clear()
            return
        for listing_id in list(self._open):
            self._close(listing_id, mode, self._last_stamp)

    def _close(self, listing_id: int, mode: str, stamp: dict) -> None:
        p = self._open.pop(listing_id)
        heard = p.heard_s > 0 or p.confirmed
        if not heard and p.dwell_s < self.min_dwell_s:
            return  # too short to call it silent
        self.log.record_pass(listing_id, self.receiver, mode, heard, p.dwell_s, p.heard_s, p.confirmed,
                             p.started_at, stamp)


def default_coverage_m(listing) -> float:
    """How close the truck must be to expect to hear a repeater: 40 km on
    2 m and below, 30 km above, plus 10 km when RepeaterBook marks the
    position approximate. A guess to be tuned from real drives."""
    base = 40_000.0 if listing.output_hz < 300_000_000 else 30_000.0
    return base + (10_000.0 if not getattr(listing, "position_exact", True) else 0.0)
