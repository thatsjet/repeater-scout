"""Liveness (ISC-22, ISC-23, ISC-54): what the observation log says about
each listing across every trip so far.

A trip is a session. A listing was heard on a trip if any pass on it that
trip was heard, by the SDR or by the radio. Only the SDR's passes count as
silent: the radio's checks only add evidence (ISC-54), so a trip without the
radio counts as fully as one with it. The score is the share of trips it was
heard on, pulled toward one half when there are few trips.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SILENT_PASSES_TO_FLAG = 3

_QUERY = """
WITH heard_trips AS (
  SELECT listing_id, session_id FROM passes WHERE result = 'heard'
  UNION SELECT listing_id, session_id FROM confirmations
),
counted_trips AS (
  SELECT listing_id, session_id FROM passes WHERE result = 'heard' OR receiver = 'sdr'
  UNION SELECT listing_id, session_id FROM confirmations
),
listing_ids AS (
  SELECT DISTINCT listing_id FROM counted_trips
)
SELECT l.listing_id,
  (SELECT count(*) FROM counted_trips c WHERE c.listing_id = l.listing_id),
  (SELECT count(*) FROM heard_trips h WHERE h.listing_id = l.listing_id),
  (SELECT count(*) FROM passes p WHERE p.listing_id = l.listing_id AND p.result = 'heard'),
  (SELECT count(*) FROM passes p WHERE p.listing_id = l.listing_id AND p.result = 'silent' AND p.receiver = 'sdr'),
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
    trips: int               # trips with a heard pass, an SDR silent pass, or a confirmation
    heard_trips: int
    heard_passes: int
    silent_passes: int       # SDR passes only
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
        """Silent on 3 or more separate passes and never heard (ISC-23)."""
        return self.silent_passes >= SILENT_PASSES_TO_FLAG and self.heard_passes == 0 and self.confirmations == 0


NO_EVIDENCE = Liveness(0, 0, 0, 0, 0, 0, None)


def liveness(log_path: Path) -> dict[int, Liveness]:
    """Liveness for every listing the log mentions. Others have no evidence."""
    if not log_path.exists():
        return {}
    con = sqlite3.connect(log_path)
    try:
        rows = con.execute(_QUERY).fetchall()
    except sqlite3.OperationalError:
        return {}  # a log with no tables yet
    finally:
        con.close()
    return {r[0]: Liveness(r[0], r[1], r[2], r[3], r[4], r[5], _local_date(r[6])) for r in rows}


def _local_date(stamp: str | None) -> str | None:
    """The Pi's local date of a UTC timestamp: an evening drive isn't tomorrow's."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).astimezone().date().isoformat()
    except ValueError:
        return stamp[:10]
