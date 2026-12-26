"""Liveness: what the observation log says about each listing across every
trip so far.

A trip is a session. A listing was heard on a trip if any pass on it that
trip was heard, or its ID or tone matched. The score is the share of trips it
was heard on, pulled toward one half when there are few trips.

TimesHeard counts how many separate times each listing's output has carried
a signal, on every trip, for the phone view's map. It also finds the noise:
a signal whose strength stays the same while the truck drives for miles is
made in the truck, because a repeater's rises and falls with every hill and
building. Noise makes a listing neither heard nor silent on that trip, unless
its ID or tone matched. The log keeps what was received, so the rule applies
to every trip in it.
"""

from __future__ import annotations

import collections
import sqlite3
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Callable, Collection, Iterable

from scout import geo

SILENT_PASSES_TO_FLAG = 3

# When a signal is noise. Chosen on a 26 km drive on 2026-12-26: noise on two channels changed 0.2 to
# 0.6 dB between spots (the median), and every other signal heard at 6 or more spots changed 2 dB or more.
STEADY_DB = 1.0             # a median change under this, from one spot to the next
SPOT_M = 250.0              # how far apart the spots are, at least
STEADY_SPOTS = 6            # it takes this many spots
STEADY_TRAVEL_M = 5_000.0   # and this much distance from the first

_QUERY = """
WITH passes AS (
  SELECT * FROM main.passes WHERE confirmed = 1 OR (session_id, listing_id) NOT IN (SELECT * FROM noise)
),
heard_trips AS (
  SELECT listing_id, session_id FROM passes WHERE result = 'heard'
  UNION SELECT listing_id, session_id FROM confirmations
),
counted_trips AS (
  SELECT listing_id, session_id FROM passes
  UNION SELECT listing_id, session_id FROM confirmations
),
listing_ids AS (
  SELECT DISTINCT listing_id FROM counted_trips
)
SELECT l.listing_id,
  (SELECT count(*) FROM counted_trips c WHERE c.listing_id = l.listing_id),
  (SELECT count(*) FROM heard_trips h WHERE h.listing_id = l.listing_id),
  (SELECT count(*) FROM passes p WHERE p.listing_id = l.listing_id AND p.result = 'heard'),
  (SELECT count(*) FROM passes p WHERE p.listing_id = l.listing_id AND p.result = 'silent'),
  (SELECT count(*) FROM confirmations c WHERE c.listing_id = l.listing_id)
    + (SELECT count(*) FROM passes p WHERE p.listing_id = l.listing_id AND p.confirmed = 1),
  (SELECT max(t) FROM (
     SELECT ended_at AS t FROM passes p WHERE p.listing_id = l.listing_id AND p.result = 'heard'
     UNION ALL SELECT ts FROM confirmations c WHERE c.listing_id = l.listing_id))
FROM listing_ids l
"""


@dataclass(frozen=True)
class Liveness:
    listing_id: int
    trips: int               # trips with a pass or a confirmation
    heard_trips: int
    heard_passes: int
    silent_passes: int
    confirmations: int       # ID or tone matches, ever
    last_heard: str | None   # ISO 8601 date

    @property
    def score(self) -> float:
        """0 to 1; 0.5 with no evidence either way."""
        return (self.heard_trips + 0.5) / (self.trips + 1)

    @property
    def confirmed(self) -> bool:
        """Its ID or tone has matched it at least once."""
        return self.confirmations > 0

    @property
    def flagged_silent(self) -> bool:
        """Silent on 3 or more separate passes and never heard."""
        return self.silent_passes >= SILENT_PASSES_TO_FLAG and self.heard_passes == 0 and self.confirmations == 0


NO_EVIDENCE = Liveness(0, 0, 0, 0, 0, 0, None)


def liveness(log_path: Path, noise: Collection[tuple[int, int]] = ()) -> dict[int, Liveness]:
    """Liveness for every listing the log mentions. Others have no evidence.
    noise is TimesHeard's: the trips on which a listing's signal was noise."""
    if not log_path.exists():
        return {}
    con = sqlite3.connect(log_path)
    try:
        con.execute("CREATE TEMP TABLE noise (session_id, listing_id)")
        con.executemany("INSERT INTO noise VALUES (?, ?)", noise)
        rows = con.execute(_QUERY).fetchall()
    except sqlite3.OperationalError:
        return {}  # a log with no tables yet
    finally:
        con.close()
    return {r[0]: Liveness(r[0], r[1], r[2], r[3], r[4], r[5], _local_date(r[6])) for r in rows}


@dataclass
class _Signals:
    """The detections pinned on one listing on one trip."""
    count: int = 0
    spots: list[tuple[float, float, float]] = field(default_factory=list)   # lat, lon, dB, each SPOT_M from the last

    def add(self, lat: float, lon: float, level_db: float | None) -> None:
        self.count += 1
        if level_db is None:
            return                      # the log allows it, though every detection now has one
        if not self.spots or geo.distance_m(*self.spots[-1][:2], lat, lon) >= SPOT_M:
            self.spots.append((lat, lon, level_db))

    def steady(self) -> bool:
        if len(self.spots) < STEADY_SPOTS:
            return False
        first = self.spots[0]
        return (max(geo.distance_m(*first[:2], *s[:2]) for s in self.spots) >= STEADY_TRAVEL_M
                and statistics.median(abs(a[2] - b[2]) for a, b in pairwise(self.spots)) < STEADY_DB)


class TimesHeard:
    """How many separate times each listing's output has carried a signal, on
    every trip: the detections logged on its frequency from within its
    coverage. A detection is one signal, logged again only after a gap
    (scout/core.py DETECTION_GAP_S). One that two listings on its frequency
    both cover is pinned on neither, as for passes. Noise doesn't count:
    noise holds the (session id, listing id) of each trip it was found on.
    The log only grows, so each refresh reads just the detections logged
    since the last."""

    def __init__(self, listings: Iterable, coverage_m: Callable[[object], float]):
        self._by_hz: dict[int, list] = collections.defaultdict(list)
        for x in listings:
            self._by_hz[x.output_hz].append(x)
        self._coverage_m = coverage_m
        self._trips: dict[tuple[int, int], _Signals] = collections.defaultdict(_Signals)   # (session, listing) ids
        self._steady: set[tuple[int, int]] = set()
        self._counts: collections.Counter[int] = collections.Counter()
        self._last_id = 0
        self.noise: set[tuple[int, int]] = set()

    def __getitem__(self, listing_id: int) -> int:
        return self._counts[listing_id]

    def refresh(self, log_path: Path) -> None:
        if not log_path.exists():
            return
        con = sqlite3.connect(log_path)
        try:
            rows = con.execute("SELECT id, session_id, output_hz, level_db, lat, lon FROM detections WHERE id > ?"
                               " ORDER BY id", (self._last_id,)).fetchall()
            confirmed = set(con.execute("SELECT session_id, listing_id FROM confirmations"))
        except sqlite3.OperationalError:
            return  # a log with no tables yet
        finally:
            con.close()
        changed = set()
        for row_id, session_id, hz, level_db, lat, lon in rows:
            covering = [x for x in self._by_hz.get(hz, ())
                        if geo.distance_m(lat, lon, x.latitude, x.longitude) <= self._coverage_m(x)]
            if len(covering) == 1:
                trip = (session_id, covering[0].id)
                self._trips[trip].add(lat, lon, level_db)
                changed.add(trip)
            self._last_id = row_id
        self._steady = (self._steady - changed) | {trip for trip in changed if self._trips[trip].steady()}
        self.noise = self._steady - confirmed
        self._counts.clear()
        for trip, signals in self._trips.items():
            if trip not in self.noise:
                self._counts[trip[1]] += signals.count


def _local_date(stamp: str | None) -> str | None:
    """The Pi's local date of a UTC timestamp: an evening drive isn't tomorrow's."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).astimezone().date().isoformat()
    except ValueError:
        return stamp[:10]
