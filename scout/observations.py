"""The observation log (ISC-13, ISC-21, ISC-54, ISC-56) and the pass tracker
that fills it.

A pass is one trip through a listing's expected coverage: it opens when the
truck comes within the listing's coverage radius and closes when it leaves.
While it's open, the tracker adds up dwell: the seconds the receiver actually
listened to that listing's output frequency, unblinded. Clock time doesn't
count, so an SDR that's unplugged, dead, overloaded (ISC-56) or busy on
another frequency adds no dwell and can't make a repeater look silent.
Separately it adds up the listened seconds that carried a signal. A closed
pass is recorded as heard or silent, unless it was too short to judge.

A pass is heard when an ID or tone confirmed the listing, or when a signal
was on its frequency at two moments at least HEARD_SPAN_S apart. A lone blip
isn't a repeater: one strong second on a repeater dead for years, with no
tone and never again, must not bring it back to life. Its seconds are still
logged in heard_s.

When two listings in range share an output frequency and a carrier is heard
on it, that time counts for neither until an ID or tone tells them apart, and
neither pass is recorded as silent: the carrier was one of them, but it can't
be pinned on either.

Open passes are written to the log every minute, so a power cut loses at
most a minute of them; the next session's start records what was left.

Every row carries the position, fix age and fix time it was recorded at
(ISC-13), the receiver that made it (SDR or radio) and the session's mode at
the time (ISC-54).

The log is its own SQLite file, data/observations.sqlite, so re-importing
listings never touches it.
"""

from __future__ import annotations

import collections
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from scout import geo

DEFAULT_LOG = Path(__file__).resolve().parent.parent / "data" / "observations.sqlite"
MIN_SILENT_LISTEN_S = 120.0   # a silent pass needs this much listening to count
HEARD_SPAN_S = 60.0           # unconfirmed, a signal must be heard twice this far apart to count
CHECKPOINT_S = 60.0


def is_heard(heard_span_s: float, confirmed: bool) -> bool:
    return confirmed or heard_span_s >= HEARD_SPAN_S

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
CREATE TABLE IF NOT EXISTS open_passes (
  session_id  INTEGER NOT NULL,
  listing_id  INTEGER NOT NULL,
  receiver    TEXT NOT NULL,
  mode        TEXT NOT NULL,
  dwell_s     REAL NOT NULL,
  heard_s     REAL NOT NULL,
  heard_span_s REAL NOT NULL DEFAULT 0,
  confirmed   INTEGER NOT NULL,
  started_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, fix_age_s REAL NOT NULL, fix_time TEXT NOT NULL,
  PRIMARY KEY (session_id, listing_id, receiver)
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
    """Writes the log. Each write is its own transaction, synced to disk
    before it returns (synchronous=FULL), so a power cut loses only the row
    being written and passes still open since the last checkpoint."""

    def __init__(self, path: Path = DEFAULT_LOG, now: Callable[[], str] = utc_now):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._now = now
        self.con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=FULL")
        self.con.executescript(SCHEMA)
        if "heard_span_s" not in {r[0] for r in self.con.execute("SELECT name FROM pragma_table_info('open_passes')")}:
            # A log from before HEARD_SPAN_S: its open passes judge as span 0, heard only if confirmed.
            self.con.execute("ALTER TABLE open_passes ADD COLUMN heard_span_s REAL NOT NULL DEFAULT 0")
        self.session_id: int | None = None

    def start_session(self, min_silent_dwell_s: float = MIN_SILENT_LISTEN_S) -> int:
        """Records what a power cut left open, then starts a new session."""
        self._recover_open_passes(min_silent_dwell_s)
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
                    heard_s: float, confirmed: bool, started_at: str, stamp: dict,
                    session_id: int | None = None, ended_at: str | None = None) -> None:
        self.con.execute(
            "INSERT INTO passes (session_id, listing_id, receiver, mode, result, dwell_s, heard_s, confirmed,"
            " started_at, ended_at, lat, lon, fix_age_s, fix_time) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (session_id or self._session(), listing_id, receiver, mode, "heard" if heard else "silent",
             round(dwell_s, 1), round(heard_s, 1), int(confirmed), started_at, ended_at or self._now(),
             stamp["lat"], stamp["lon"], stamp["fix_age_s"], stamp["fix_time"]))

    def save_open_pass(self, listing_id: int, receiver: str, mode: str, dwell_s: float, heard_s: float,
                       heard_span_s: float, confirmed: bool, started_at: str, stamp: dict) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO open_passes (session_id, listing_id, receiver, mode, dwell_s, heard_s,"
            " heard_span_s, confirmed, started_at, updated_at, lat, lon, fix_age_s, fix_time)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self._session(), listing_id, receiver, mode, round(dwell_s, 1), round(heard_s, 1),
             round(heard_span_s, 1), int(confirmed), started_at, self._now(),
             stamp["lat"], stamp["lon"], stamp["fix_age_s"], stamp["fix_time"]))

    def drop_open_pass(self, listing_id: int, receiver: str) -> None:
        self.con.execute("DELETE FROM open_passes WHERE session_id = ? AND listing_id = ? AND receiver = ?",
                         (self._session(), listing_id, receiver))

    def _recover_open_passes(self, min_silent_dwell_s: float) -> None:
        rows = self.con.execute(
            "SELECT session_id, listing_id, receiver, mode, dwell_s, heard_s, heard_span_s, confirmed, started_at,"
            " updated_at, lat, lon, fix_age_s, fix_time FROM open_passes").fetchall()
        for (session_id, listing_id, receiver, mode, dwell_s, heard_s, heard_span_s, confirmed, started_at,
             updated_at, lat, lon, fix_age_s, fix_time) in rows:
            heard = is_heard(heard_span_s, bool(confirmed))
            if heard or dwell_s >= min_silent_dwell_s:
                self.record_pass(listing_id, receiver, mode, heard, dwell_s, heard_s, bool(confirmed), started_at,
                                 {"lat": lat, "lon": lon, "fix_age_s": fix_age_s, "fix_time": fix_time},
                                 session_id=session_id, ended_at=updated_at)
        self.con.execute("DELETE FROM open_passes")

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


@dataclass
class _OpenPass:
    listing_id: int
    started_at: str
    dwell_s: float = 0.0
    heard_s: float = 0.0
    first_heard_at: float | None = None
    heard_span_s: float = 0.0      # from the first tick a signal was heard to the latest
    confirmed: bool = False
    shared_carrier: bool = False   # a carrier heard on a frequency it shares with another listing in range

    @property
    def heard(self) -> bool:
        return is_heard(self.heard_span_s, self.confirmed)


@dataclass
class PassTracker:
    """Turns position updates and listening time into heard and silent passes."""
    log: ObservationLog
    listings: Iterable
    coverage_m: Callable[[object], float]
    receiver: str = "sdr"
    min_dwell_s: float = MIN_SILENT_LISTEN_S     # listening seconds a silent pass needs to count
    _open: dict[int, _OpenPass] = field(default_factory=dict)
    _last_stamp: dict | None = None
    _checkpoint_at: float | None = None

    def __post_init__(self) -> None:
        self.listings = list(self.listings)

    def update(self, now: float, stamp: dict | None, mode: str, listened: dict[int, float],
               heard_hz: set[int] = frozenset(), confirmed_ids: set[int] = frozenset()) -> None:
        """One tick. stamp is PositionService.stamp(): None with no valid fix.
        listened maps each output frequency to the seconds the receiver
        listened to it, unblinded, since the last tick; heard_hz holds the
        ones that carried a signal; confirmed_ids the listings whose ID or
        tone matched."""
        if stamp is None:
            return  # no position: passes stay open, but nothing counts (ISC-12)
        self._last_stamp = stamp
        inside = {x.id: x for x in self.listings
                  if geo.distance_m(stamp["lat"], stamp["lon"], x.latitude, x.longitude) <= self.coverage_m(x)}
        for listing_id in [i for i in self._open if i not in inside]:
            self._close(listing_id, mode, stamp)
        sharing = collections.Counter(x.output_hz for x in inside.values())
        for listing_id, listing in inside.items():
            p = self._open.setdefault(listing_id, _OpenPass(listing_id, utc_now()))
            if listing_id in confirmed_ids:
                p.confirmed = True
            seconds = listened.get(listing.output_hz, 0.0)
            if seconds <= 0:
                continue
            heard = listing.output_hz in heard_hz
            if heard and sharing[listing.output_hz] > 1 and listing_id not in confirmed_ids:
                p.shared_carrier = True
                continue  # a carrier on a shared frequency: neither heard nor silent for either
            p.dwell_s += seconds
            if heard:
                p.heard_s += seconds
                if p.first_heard_at is None:
                    p.first_heard_at = now
                p.heard_span_s = now - p.first_heard_at
        if self._checkpoint_at is None or now - self._checkpoint_at >= CHECKPOINT_S:
            self.checkpoint(mode)
            self._checkpoint_at = now

    def checkpoint(self, mode: str) -> None:
        """Writes the open passes to the log, for the next start to recover after a power cut."""
        if self._last_stamp is None:
            return
        for p in self._open.values():
            self.log.save_open_pass(p.listing_id, self.receiver, mode, p.dwell_s, p.heard_s, p.heard_span_s,
                                    p.confirmed, p.started_at, self._last_stamp)

    def in_range(self) -> dict[int, bool]:
        """The listings the truck is in range of now, the ones with a pass open,
        and whether each pass is heard so far."""
        return {i: p.heard for i, p in self._open.items()}

    def close_all(self, mode: str) -> None:
        """Ends every open pass, at session end."""
        if self._last_stamp is None:
            self._open.clear()
            return
        for listing_id in list(self._open):
            self._close(listing_id, mode, self._last_stamp)

    def _close(self, listing_id: int, mode: str, stamp: dict) -> None:
        p = self._open.pop(listing_id)
        self.log.drop_open_pass(listing_id, self.receiver)
        if not p.heard and (p.dwell_s < self.min_dwell_s or p.shared_carrier):
            return  # too little listening to call it silent, or a carrier that may have been this one
        self.log.record_pass(listing_id, self.receiver, mode, p.heard, p.dwell_s, p.heard_s, p.confirmed,
                             p.started_at, stamp)


def default_coverage_m(listing) -> float:
    """How close the truck must be to expect to hear a repeater: 40 km on
    2 m and below, 30 km above, plus 10 km when RepeaterBook marks the
    position approximate. A guess to be tuned from real drives."""
    base = 40_000.0 if listing.output_hz < 300_000_000 else 30_000.0
    return base + (10_000.0 if not getattr(listing, "position_exact", True) else 0.0)
