"""Export the confirmed listings for the ID-5100A's SD card (ISC-26).

Two files, in the formats RepeaterBook's own ID-5100 exports use:

- scout-memory.csv: memory channels ("CH No", Frequency, Dup, Offset, ...).
- scout-repeaters.csv: a repeater list in the Icom group list format, with
  positions, which the radio's DR mode uses for its Near Repeater search.

Only listings whose ID or tone has matched them on some trip go in, and none
that are flagged as silent (ISC-23), so the radio gets the cleaned list.
Tones are written as listed: the listing was confirmed by its ID or tone.

From the repo:
  python3 -m scout.export_radio --out /path/to/sd-card-folder
"""

from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

from scout import listings as listings_module
from scout.liveness import liveness
from scout.observations import DEFAULT_LOG
from scout.radio.profile import ID_5100A, RadioProfile

MEMORY_HEADER = ["CH No", "Frequency", "Dup", "Offset", "TS", "Mode", "Name", "SKIP", "TONE", "Repeater Tone",
                 "TSQL Frequency", "DTCS Code", "DTCS Polarity", "DV SQL", "DV CSQL Code", "Your Call Sign",
                 "RPT1 Call", "RPT2 Call Sign"]
REPEATER_HEADER = ["Group No", "Group Name", "Name", "Sub Name", "Repeater Call Sign", "Gateway Call Sign",
                   "Frequency", "Dup", "Offset", "Mode", "TONE", "Repeater Tone", "RPT1USE", "Position",
                   "Latitude", "Longitude", "UTC Offset"]
GROUP_NAME = "Repeater Scout"
NAME_LEN = 16


def _mhz(hz: int, places: int = 6) -> str:
    return f"{hz / 1e6:.{places}f}"


def _dup(listing) -> str:
    d = listing.input_hz - listing.output_hz
    return "DUP+" if d > 0 else "DUP-" if d < 0 else "OFF"


def _offset(listing, places: int | None = None) -> str:
    mhz = abs(listing.input_hz - listing.output_hz) / 1e6
    return f"{mhz:.{places}f}" if places is not None else f"{mhz:g}"


def _tone(listing) -> tuple[str, str, str]:
    """(TONE column, Repeater Tone, DTCS Code) for a memory channel."""
    t = listing.tone_up or ""
    if t.startswith("D") and t[1:].isdigit():
        return "DTCS(T)", "88.5Hz", t[1:]
    if t.replace(".", "", 1).isdigit():
        return "TONE", f"{t}Hz", "023"
    return "OFF", "88.5Hz", "023"


def memory_rows(chosen: list, profile: RadioProfile = ID_5100A) -> list[list[str]]:
    rows = []
    for n, x in enumerate(chosen, start=1):
        mode = profile.mode_for(x)
        tone_mode, tone, dcs = _tone(x) if mode != "DV" else ("OFF", "88.5Hz", "023")
        name = " ".join(p for p in (x.callsign, x.location) if p)[:NAME_LEN]
        rows.append([f"{n:02d}", _mhz(x.output_hz), _dup(x), _offset(x),
                     "5k" if x.output_hz < 300_000_000 else "25kHz", mode, name, "OFF", tone_mode, tone, tone,
                     dcs, "Both N", "DSQL" if mode == "DV" else "OFF", "0", "CQCQCQ",
                     (x.dstar_repeater or "") if mode == "DV" else "", (x.dstar_gateway or "") if mode == "DV" else ""])
    return rows


def repeater_rows(chosen: list, profile: RadioProfile = ID_5100A) -> list[list[str]]:
    rows, seen = [], collections.Counter()
    for x in chosen:
        mode = profile.mode_for(x)
        if mode == "DV":
            call = x.dstar_repeater or (x.callsign or "NOCALL")
        else:
            base = x.callsign or "NOCALL"
            seen[base] += 1
            call = base if seen[base] == 1 else f"{base}{seen[base]}"   # the list needs each call once
        tone_mode, tone, _ = _tone(x) if mode != "DV" else ("OFF", "88.5Hz", "023")
        rows.append(["01", GROUP_NAME, x.location[:NAME_LEN], x.state[:NAME_LEN], call,
                     (x.dstar_gateway or "") if mode == "DV" else "", _mhz(x.output_hz), _dup(x),
                     _offset(x, 6), mode, "TONE" if tone_mode == "TONE" else "OFF", tone, "YES",
                     "Exact" if x.position_exact else "Approximate", f"{x.latitude:.6f}", f"{x.longitude:.6f}",
                     "--:--"])
    return rows


def chosen_listings(all_listings: list, live: dict, profile: RadioProfile = ID_5100A) -> list:
    """Confirmed, not flagged silent, and usable by the radio, in import order."""
    out = []
    for x in all_listings:
        lv = live.get(x.id)
        if lv is not None and lv.confirmed and not lv.flagged_silent and profile.can_use(x):
            out.append(x)
    return out


def export(out_dir: Path, db: Path = listings_module.DEFAULT_DB, log: Path = DEFAULT_LOG,
           profile: RadioProfile = ID_5100A) -> int:
    chosen = chosen_listings(listings_module.load(db), liveness(log), profile)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, header, rows in (("scout-memory.csv", MEMORY_HEADER, memory_rows(chosen, profile)),
                               ("scout-repeaters.csv", REPEATER_HEADER, repeater_rows(chosen, profile))):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\r\n")
            w.writerow(header)
            w.writerows(rows)
    return len(chosen)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m scout.export_radio", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True, help="folder to write the two CSV files into")
    parser.add_argument("--db", type=Path, default=listings_module.DEFAULT_DB)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args(argv)
    n = export(args.out, args.db, args.log)
    print(f"Wrote {n} confirmed repeaters to {args.out / 'scout-memory.csv'} and {args.out / 'scout-repeaters.csv'}.")
    if n == 0:
        print("None are confirmed yet: a drive with the SDR confirms them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
