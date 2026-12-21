"""Export the confirmed repeaters as a CHIRP CSV file, which CHIRP
(https://chirpmyradio.com) copies into most radios' memories.

Only FM repeaters whose ID or tone has matched them on some trip go in, and
none flagged as silent, so the radio gets the cleaned list. Tones are written
as listed, since the listing was confirmed; a tone listed in no form a radio
sends goes in as none.

The columns are some of those CHIRP's own CSV export writes
(Memory.CSV_FORMAT), formatted as its Memory.to_csv() writes them:
https://github.com/kk7ds/chirp/blob/master/chirp/chirp_common.py
CHIRP reads columns by their header names, and one left out takes its
default (https://chirpmyradio.com/projects/chirp/wiki/CSV_HowTo). D-STAR
repeaters are left out: CHIRP's CSV import doesn't read the URCALL, RPT1CALL
and RPT2CALL columns (ATTR_MAP in chirp/drivers/generic_csv.py).

From the repo:
  python3 -m scout.export --out repeaters.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from scout import listings as listings_module
from scout.listings import Ctcss, Dcs, parse_tone
from scout.liveness import liveness
from scout.observations import DEFAULT_LOG
from scout.radio.profile import modes_of

HEADER = ["Location", "Name", "Frequency", "Duplex", "Offset", "Tone", "rToneFreq", "DtcsCode", "Mode", "Comment"]


def _mhz(hz: int) -> str:
    return f"{hz // 1_000_000}.{hz % 1_000_000:06d}"       # CHIRP's format_freq


def rows(chosen: list) -> list[list[str]]:
    out = []
    for n, x in enumerate(chosen, start=1):
        shift = x.input_hz - x.output_hz
        tone = parse_tone(x.tone_up)
        ctcss = tone.hz if isinstance(tone, Ctcss) else None
        dcs = tone.code if isinstance(tone, Dcs) else None
        out.append([str(n), x.callsign or x.location, _mhz(x.output_hz), "+" if shift > 0 else "-" if shift < 0 else "",
                    _mhz(abs(shift)), "Tone" if ctcss else "DTCS" if dcs else "", f"{ctcss or 88.5:.1f}", dcs or "023",
                    "NFM" if "FM-N" in modes_of(x) else "FM", f"{x.location}, {x.state}"])
    return out


def chosen_listings(all_listings: list, live: dict) -> list:
    """Confirmed, not flagged silent, and FM, in import order."""
    out = []
    for x in all_listings:
        lv = live.get(x.id)
        if lv is not None and lv.confirmed and not lv.flagged_silent and modes_of(x) & {"FM", "FM-N"}:
            out.append(x)
    return out


def export(out: Path, db: Path = listings_module.DEFAULT_DB, log: Path = DEFAULT_LOG) -> int:
    chosen = chosen_listings(listings_module.load(db), liveness(log))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows(chosen))
    return len(chosen)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m scout.export", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True, help="the CSV file to write, for CHIRP to import")
    parser.add_argument("--db", type=Path, default=listings_module.DEFAULT_DB)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args(argv)
    n = export(args.out, args.db, args.log)
    print(f"Wrote {n} confirmed repeaters to {args.out}. In CHIRP, open it, then copy its memories into your radio's.")
    if n == 0:
        print("None are confirmed yet: a drive with the SDR confirms them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
