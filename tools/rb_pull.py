#!/usr/bin/env python3
"""Pull analog 2 m and 70 cm repeater listings for your area of operation (AO)
from the RepeaterBook API into Repeater Scout's local SQLite database.

Run it at home, by hand, before a trip. It needs your own RepeaterBook API
token; see docs/repeaterbook-token-request.md.

    export REPEATERBOOK_TOKEN='rbuapp_...'        # never on the command line
    export REPEATERBOOK_CONTACT='you@example.com'  # goes in the User-Agent
    python3 tools/rb_pull.py --region OR --region CA --region NV --region AZ

--region takes a US state or territory postal code. For a Canadian province
or Mexican state, pass RepeaterBook's own state_id with --state-id.

Standard library only. Each pull of a region replaces that region's listings:
anything RepeaterBook no longer returns is deleted, so the local copy is never
more than the operator's AO as of their last pull. Repeater Scout's own
heard/silent observations are its own data and live elsewhere.
"""

from __future__ import annotations

import argparse
import email.utils
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

APP_VERSION = "0.1"
PROJECT_URL = "https://github.com/thatsjet/repeater-scout"
API_URL = "https://www.repeaterbook.com/api/export.php"
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO_ROOT / "data" / "listings.sqlite"

BANDS = (("2m", 144.0, 148.0), ("70cm", 420.0, 450.0))

# US FIPS codes. RepeaterBook's API docs say state_id is FIPS for North America
# (their examples use 53 and 51). Zero padding below 10 is unconfirmed until the
# first live pull; a region that returns 0 listings is reported loudly.
US_STATE_IDS = {
    "AL": "01", "AK": "02", "AZ": "04", "AR": "05", "CA": "06", "CO": "08",
    "CT": "09", "DE": "10", "DC": "11", "FL": "12", "GA": "13", "HI": "15",
    "ID": "16", "IL": "17", "IN": "18", "IA": "19", "KS": "20", "KY": "21",
    "LA": "22", "ME": "23", "MD": "24", "MA": "25", "MI": "26", "MN": "27",
    "MS": "28", "MO": "29", "MT": "30", "NE": "31", "NV": "32", "NH": "33",
    "NJ": "34", "NM": "35", "NY": "36", "NC": "37", "ND": "38", "OH": "39",
    "OK": "40", "OR": "41", "PA": "42", "RI": "44", "SC": "45", "SD": "46",
    "TN": "47", "TX": "48", "UT": "49", "VT": "50", "VA": "51", "WA": "53",
    "WV": "54", "WI": "55", "WY": "56", "AS": "60", "GU": "66", "MP": "69",
    "PR": "72", "VI": "78",
}

# RepeaterBook does not publish its JSON key names. These are the keys its
# export has used historically, plus the labels on the current API page.
# If a pull fails with SchemaError, add the new key names here.
FIELD_KEYS: dict[str, tuple[str, ...]] = {
    "rb_state_id": ("State ID", "state_id"),
    "rb_id": ("Rptr ID", "rptr_id", "id"),
    "output_mhz": ("Frequency", "frequency"),
    "input_mhz": ("Input Freq", "Input Frequency", "input_frequency"),
    "uplink_tone": ("PL", "PL/CTCSS Uplink", "ctcss_uplink"),
    "downlink_tone": ("TSQ", "PL/CTCSS TSQ Downlink", "ctcss_downlink"),
    "callsign": ("Callsign", "callsign"),
    "lat": ("Lat", "Latitude", "lat"),
    "lon": ("Long", "Longitude", "lon", "lng"),
    "precise": ("Precise", "precise"),
    "city": ("Nearest City", "City", "city"),
    "landmark": ("Landmark", "landmark"),
    "county": ("County", "county"),
    "state": ("State", "state"),
    "country": ("Country", "country"),
    "status": ("Operational Status", "operational_status"),
    "use": ("Use", "use"),
    "analog": ("FM Analog", "Analog Capable", "analog"),
    "bandwidth": ("FM Bandwidth", "fm_bandwidth"),
    "last_update": ("Last Update", "last_update"),
}

# Errors RepeaterBook says must not be retried until the cause is fixed.
NO_RETRY_HINTS = {
    "auth_missing": "No token was sent. Set REPEATERBOOK_TOKEN.",
    "auth_invalid": "RepeaterBook rejected the token's format. Check REPEATERBOOK_TOKEN.",
    "auth_inactive": "The token or the app is not active (yet) on RepeaterBook.",
    "auth_revoked": "The token was revoked. Generate a new one on RepeaterBook.",
    "auth_scope_denied": "The token is not approved for the North America export (api.export).",
    "ua_mismatch": "The User-Agent does not match what RepeaterBook approved. "
                   "Check REPEATERBOOK_CONTACT against your approved request.",
}

MAX_RATE_LIMIT_RETRIES = 5
MAX_RETRY_AFTER_S = 15 * 60


class PullError(Exception):
    """Stops the pull for this region with a message for the operator."""


class SchemaError(PullError):
    """The response does not have the keys this script knows how to read."""


@dataclass
class RegionResult:
    region: str
    returned: int = 0
    kept: dict[str, int] = field(default_factory=lambda: {"2m": 0, "70cm": 0})
    skipped: dict[str, int] = field(default_factory=lambda: {
        "out_of_band": 0, "not_analog": 0, "unparseable": 0})
    no_position: int = 0


# ---------------------------------------------------------------- config ----

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def resolve_regions(postal_codes: Iterable[str], raw_ids: Iterable[str]) -> list[tuple[str, str]]:
    """Return (label, state_id) pairs, rejecting anything unknown."""
    regions: list[tuple[str, str]] = []
    for code in postal_codes:
        key = code.strip().upper()
        if key not in US_STATE_IDS:
            raise PullError(f"Unknown US region {code!r}. Use a postal code like OR, "
                            "or --state-id for Canada and Mexico.")
        regions.append((key, US_STATE_IDS[key]))
    for raw in raw_ids:
        value = raw.strip()
        if not re.fullmatch(r"[A-Za-z0-9]{1,8}", value):
            raise PullError(f"--state-id {raw!r} should be RepeaterBook's short state_id.")
        regions.append((f"state_id {value}", value))
    if not regions:
        raise PullError("Name at least one region (--region OR, or --state-id).")
    return list(dict.fromkeys(regions))


def user_agent(contact: str) -> str:
    if not _EMAIL.match(contact) or _CONTROL.search(contact):
        raise PullError("REPEATERBOOK_CONTACT must be a plain email address. RepeaterBook "
                        "requires a contact email in the User-Agent.")
    return f"RepeaterScout/{APP_VERSION} (+{PROJECT_URL}; {contact})"


def check_token(token: str) -> str:
    token = token.strip()
    if not token or _CONTROL.search(token) or " " in token:
        raise PullError("REPEATERBOOK_TOKEN is missing or malformed.")
    return token


def check_base_url(url: str) -> str:
    """The token may only go to RepeaterBook over HTTPS, or to a local test server."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https" and parts.hostname == "www.repeaterbook.com":
        return url
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"):
        return url
    raise PullError(f"Refusing to send the token to {url!r}.")


# ------------------------------------------------------------------ HTTP ----

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # RepeaterBook: treat any 3xx as a stop and never resend credentials.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _clean(text: str, limit: int = 300) -> str:
    return _CONTROL.sub(" ", text)[:limit]


def _error_code(body: bytes) -> tuple[str | None, str]:
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None, _clean(body.decode("utf-8", "replace"))
    if isinstance(data, dict):
        code = data.get("code") or data.get("error_code") or data.get("error")
        message = data.get("message") or data.get("detail") or ""
        if isinstance(code, str):
            return code, _clean(str(message))
    return None, _clean(json.dumps(data))


def _retry_after_seconds(value: str | None, attempt: int) -> float:
    if value:
        value = value.strip()
        if value.isdigit():
            return float(value)
        try:
            when = email.utils.parsedate_to_datetime(value)
            return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            pass
    return 30.0 * (2 ** attempt)


def fetch_region(state_id: str, *, token: str, agent: str, base_url: str = API_URL,
                 sleep: Callable[[float], None] = time.sleep, timeout: float = 60.0) -> list[dict]:
    query = urllib.parse.urlencode({"state_id": state_id, "mode": "analog"})
    url = f"{check_base_url(base_url)}?{query}"
    headers = {"X-RB-App-Token": token, "User-Agent": agent, "Accept": "application/json"}

    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as err:
            body = err.read() or b""
            code, message = _error_code(body)
            if err.code == 429 or code == "rate_limited":
                wait = _retry_after_seconds(err.headers.get("Retry-After"), attempt)
                if attempt == MAX_RATE_LIMIT_RETRIES or wait > MAX_RETRY_AFTER_S:
                    raise PullError("RepeaterBook is rate limiting. Stopped; try again later.") from None
                print(f"  rate limited, waiting {wait:.0f} s as asked", file=sys.stderr)
                sleep(wait)
                continue
            if 300 <= err.code < 400:
                raise PullError(f"RepeaterBook answered with a redirect (HTTP {err.code}). "
                                "Not followed, by RepeaterBook's rules.") from None
            hint = NO_RETRY_HINTS.get(code or "", "")
            raise PullError(f"HTTP {err.code} {code or ''} {message} {hint}".strip()) from None
        except urllib.error.URLError as err:
            raise PullError(f"Could not reach RepeaterBook: {_clean(str(err.reason))}") from None
        return _records(body)
    raise PullError("RepeaterBook is rate limiting. Stopped; try again later.")


def _records(body: bytes) -> list[dict]:
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise PullError("RepeaterBook did not return JSON: "
                        + _clean(body.decode("utf-8", "replace"))) from None
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict) and isinstance(data.get("results"), list):
        records = data["results"]
    elif isinstance(data, dict):
        code, message = _error_code(body)
        hint = NO_RETRY_HINTS.get(code or "", "")
        raise PullError(f"RepeaterBook returned no results: {code or ''} {message} {hint}".strip())
    else:
        raise SchemaError(f"Unexpected response type {type(data).__name__}.")
    return [r for r in records if isinstance(r, dict)]


# ----------------------------------------------------------- normalizing ----

def _pick(record: dict, name: str):
    for key in FIELD_KEYS[name]:
        if key in record and record[key] not in (None, ""):
            return record[key]
    return None


def _float(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _band(mhz: float) -> str | None:
    for name, low, high in BANDS:
        if low <= mhz <= high:
            return name
    return None


def _ctcss(raw) -> float | None:
    """A numeric CTCSS tone in Hz, or None for carrier squelch, DCS or blanks."""
    hz = _float(raw)
    return hz if hz is not None and 60.0 <= hz <= 260.0 else None


def _is_no(value) -> bool:
    return str(value).strip().lower() in ("no", "false", "0", "n")


def check_schema(records: list[dict]) -> None:
    if records and not any(k in records[0] for k in FIELD_KEYS["output_mhz"]):
        keys = ", ".join(sorted(records[0].keys()))
        raise SchemaError("No frequency key in RepeaterBook's response. Keys seen: "
                          f"{_clean(keys, 2000)}. Update FIELD_KEYS in tools/rb_pull.py.")


def normalize(record: dict, region: str, result: RegionResult) -> dict | None:
    output = _float(_pick(record, "output_mhz"))
    if output is None:
        result.skipped["unparseable"] += 1
        return None
    band = _band(output)
    if band is None:
        result.skipped["out_of_band"] += 1
        return None
    analog = _pick(record, "analog")
    if analog is not None and _is_no(analog):
        result.skipped["not_analog"] += 1
        return None

    input_mhz = _float(_pick(record, "input_mhz"))
    lat, lon = _float(_pick(record, "lat")), _float(_pick(record, "lon"))
    if lat is None or lon is None or (lat == 0.0 and lon == 0.0):
        lat = lon = None
        result.no_position += 1

    up_raw, down_raw = _pick(record, "uplink_tone"), _pick(record, "downlink_tone")
    rb_state_id, rb_id = _pick(record, "rb_state_id"), _pick(record, "rb_id")
    callsign = _pick(record, "callsign")
    if rb_state_id is not None and rb_id is not None:
        key = f"rb:{rb_state_id}:{rb_id}"
    else:
        key = f"fallback:{callsign}:{output}:{lat}:{lon}"

    result.kept[band] += 1

    def text(name: str) -> str | None:
        value = _pick(record, name)
        return None if value is None else str(value)

    return {
        "listing_key": key,
        "rb_state_id": None if rb_state_id is None else str(rb_state_id),
        "rb_id": None if rb_id is None else str(rb_id),
        "callsign": None if callsign is None else str(callsign).upper(),
        "band": band,
        "output_mhz": output,
        "input_mhz": input_mhz,
        "offset_mhz": None if input_mhz is None else round(input_mhz - output, 4),
        "uplink_tone_raw": None if up_raw is None else str(up_raw),
        "uplink_ctcss_hz": _ctcss(up_raw),
        "downlink_tone_raw": None if down_raw is None else str(down_raw),
        "downlink_ctcss_hz": _ctcss(down_raw),
        "lat": lat,
        "lon": lon,
        "precise": text("precise"),
        "city": text("city"),
        "landmark": text("landmark"),
        "county": text("county"),
        "state": text("state"),
        "country": text("country"),
        "status": text("status"),
        "use": text("use"),
        "bandwidth": text("bandwidth"),
        "last_update": text("last_update"),
        "region": region,
        "raw_json": json.dumps(record, sort_keys=True),
    }


# ---------------------------------------------------------------- SQLite ----

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    listing_key       TEXT PRIMARY KEY,
    rb_state_id       TEXT,
    rb_id             TEXT,
    callsign          TEXT,
    band              TEXT NOT NULL,
    output_mhz        REAL NOT NULL,
    input_mhz         REAL,
    offset_mhz        REAL,
    uplink_tone_raw   TEXT,
    uplink_ctcss_hz   REAL,
    downlink_tone_raw TEXT,
    downlink_ctcss_hz REAL,
    lat               REAL,
    lon               REAL,
    precise           TEXT,
    city              TEXT,
    landmark          TEXT,
    county            TEXT,
    state             TEXT,
    country           TEXT,
    status            TEXT,
    use               TEXT,
    bandwidth         TEXT,
    last_update       TEXT,
    region            TEXT NOT NULL,
    first_pulled_at   TEXT NOT NULL,
    last_pulled_at    TEXT NOT NULL,
    raw_json          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS listings_output ON listings (output_mhz);
CREATE TABLE IF NOT EXISTS pulls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    region      TEXT NOT NULL,
    pulled_at   TEXT NOT NULL,
    returned    INTEGER NOT NULL,
    kept        INTEGER NOT NULL,
    no_position INTEGER NOT NULL,
    skipped     TEXT NOT NULL
);
"""

_COLUMNS = ("listing_key", "rb_state_id", "rb_id", "callsign", "band", "output_mhz",
            "input_mhz", "offset_mhz", "uplink_tone_raw", "uplink_ctcss_hz",
            "downlink_tone_raw", "downlink_ctcss_hz", "lat", "lon", "precise", "city",
            "landmark", "county", "state", "country", "status", "use", "bandwidth",
            "last_update", "region", "raw_json")


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def store(conn: sqlite3.Connection, rows: list[dict], result: RegionResult, now: str) -> None:
    columns = ", ".join(_COLUMNS) + ", first_pulled_at, last_pulled_at"
    marks = ", ".join(f":{c}" for c in _COLUMNS) + ", :now, :now"
    updates = ", ".join(f"{c} = excluded.{c}" for c in _COLUMNS if c != "listing_key")
    sql = (f"INSERT INTO listings ({columns}) VALUES ({marks}) "
           f"ON CONFLICT(listing_key) DO UPDATE SET {updates}, last_pulled_at = excluded.last_pulled_at")
    with conn:
        conn.executemany(sql, [{**row, "now": now} for row in rows])
        if result.returned:
            # Each pull replaces the region: listings RepeaterBook no longer
            # returns are deleted. An empty response prunes nothing, since it
            # more likely means a wrong state_id than an empty state.
            conn.execute(
                "DELETE FROM listings WHERE region = ? AND listing_key NOT IN "
                "(SELECT value FROM json_each(?))",
                (result.region, json.dumps([row["listing_key"] for row in rows])))
        conn.execute(
            "INSERT INTO pulls (region, pulled_at, returned, kept, no_position, skipped) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (result.region, now, result.returned, sum(result.kept.values()),
             result.no_position, json.dumps(result.skipped, sort_keys=True)))


# ------------------------------------------------------------------ main ----

def pull_region(conn: sqlite3.Connection, label: str, state_id: str, *, token: str,
                agent: str, base_url: str, sleep: Callable[[float], None]) -> RegionResult:
    records = fetch_region(state_id, token=token, agent=agent, base_url=base_url, sleep=sleep)
    check_schema(records)
    result = RegionResult(region=label, returned=len(records))
    rows = [row for row in (normalize(r, label, result) for r in records) if row]
    store(conn, rows, result, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return result


def main(argv: list[str] | None = None, *, sleep: Callable[[float], None] = time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--region", action="append", default=[], metavar="CODE",
                        help="US state or territory postal code (repeatable)")
    parser.add_argument("--state-id", action="append", default=[], metavar="ID",
                        help="raw RepeaterBook state_id, e.g. for Canada or Mexico (repeatable)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"default: {DEFAULT_DB}")
    parser.add_argument("--delay", type=float, default=5.0,
                        help="seconds between regions (default 5; RepeaterBook's limits are unpublished)")
    parser.add_argument("--show-user-agent", action="store_true",
                        help="print the User-Agent to give RepeaterBook, then exit")
    parser.add_argument("--base-url", default=API_URL, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        agent = user_agent(os.environ.get("REPEATERBOOK_CONTACT", ""))
        if args.show_user_agent:
            print(agent)
            return 0
        token = check_token(os.environ.get("REPEATERBOOK_TOKEN", ""))
        regions = resolve_regions(args.region, args.state_id)
        base_url = check_base_url(args.base_url)
    except PullError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    conn = open_db(args.db)
    try:
        for index, (label, state_id) in enumerate(regions):
            if index:
                sleep(args.delay)
            print(f"{label}: pulling", file=sys.stderr)
            try:
                res = pull_region(conn, label, state_id, token=token, agent=agent,
                                  base_url=base_url, sleep=sleep)
            except PullError as err:
                # Every failure stops the run: auth, User-Agent, redirect and
                # rate-limit errors would repeat on the next region, and
                # RepeaterBook asks clients not to retry them.
                print(f"{label}: FAILED: {err}", file=sys.stderr)
                print("Regions pulled before this one were saved.", file=sys.stderr)
                return 1
            skipped = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in res.skipped.items() if v)
            print(f"{label}: {res.returned} returned, kept {res.kept['2m']} on 2 m and "
                  f"{res.kept['70cm']} on 70 cm"
                  + (f"; skipped {skipped}" if skipped else "")
                  + (f"; {res.no_position} without a position" if res.no_position else ""))
            if res.returned == 0:
                print(f"{label}: WARNING: 0 listings. Check that state_id {state_id} is right.",
                      file=sys.stderr)
    finally:
        conn.close()
    print(f"database: {args.db}", file=sys.stderr)
    print("Data courtesy of RepeaterBook.com. https://www.repeaterbook.com")
    return 0


if __name__ == "__main__":
    sys.exit(main())
