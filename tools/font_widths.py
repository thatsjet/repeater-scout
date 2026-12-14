"""Writes tests/fixtures/atkinson_widths.json: the advance width of each
character in headunit/font-characters.txt (the characters the board's fonts
carry) in Atkinson Hyperlegible Regular and Bold. tests/test_headunit.py
measures text with it to check that every screen fits the 320x240 panel.

Usage: python3 tools/font_widths.py AtkinsonHyperlegible-Regular.ttf AtkinsonHyperlegible-Bold.ttf

The fonts are on Google Fonts (OFL). Standard library only: this reads just
the TrueType tables it needs (head, hhea, hmtx and a format 4 cmap).
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "atkinson_widths.json"
CHARS = (ROOT / "headunit" / "font-characters.txt").read_text(encoding="utf-8")


def _u16(data: bytes, at: int) -> int:
    return struct.unpack(">H", data[at:at + 2])[0]


def _glyph_ids(data: bytes, cmap: int) -> dict[int, int]:
    """Code point to glyph id, from the Unicode BMP (format 4) subtable."""
    for i in range(_u16(data, cmap + 2)):
        platform, encoding, offset = struct.unpack(">HHI", data[cmap + 4 + 8 * i:cmap + 12 + 8 * i])
        sub = cmap + offset
        if (platform, encoding) not in ((3, 1), (0, 3)) or _u16(data, sub) != 4:
            continue
        n = _u16(data, sub + 6) // 2
        ends = struct.unpack(f">{n}H", data[sub + 14:sub + 14 + 2 * n])
        starts = struct.unpack(f">{n}H", data[sub + 16 + 2 * n:sub + 16 + 4 * n])
        deltas = struct.unpack(f">{n}h", data[sub + 16 + 4 * n:sub + 16 + 6 * n])
        range_at = sub + 16 + 6 * n
        glyphs = {}
        for s in range(n):
            range_offset = _u16(data, range_at + 2 * s)
            for c in range(starts[s], ends[s] + 1):
                if range_offset == 0:
                    glyphs[c] = (c + deltas[s]) & 0xFFFF
                else:
                    g = _u16(data, range_at + 2 * s + range_offset + 2 * (c - starts[s]))
                    glyphs[c] = (g + deltas[s]) & 0xFFFF if g else 0
        return glyphs
    raise ValueError("no Unicode BMP cmap")


def widths(path: Path) -> tuple[int, dict[str, int]]:
    data = path.read_bytes()
    tables = {data[12 + 16 * i:16 + 16 * i].decode(): struct.unpack(">I", data[20 + 16 * i:24 + 16 * i])[0]
              for i in range(_u16(data, 4))}
    units_per_em = _u16(data, tables["head"] + 18)
    metrics = _u16(data, tables["hhea"] + 34)
    advances = [_u16(data, tables["hmtx"] + 4 * i) for i in range(metrics)]
    glyphs = _glyph_ids(data, tables["cmap"])
    missing = [ch for ch in CHARS if ord(ch) not in glyphs]
    if missing:
        raise ValueError(f"{path.name} has no glyph for {missing}")
    return units_per_em, {ch: advances[min(glyphs[ord(ch)], metrics - 1)] for ch in CHARS}


def main() -> None:
    regular, bold = (Path(p) for p in sys.argv[1:3])
    upem, regular_widths = widths(regular)
    bold_upem, bold_widths = widths(bold)
    if upem != bold_upem:
        raise ValueError("the two fonts have different units per em")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"font": "Atkinson Hyperlegible 1.006", "units_per_em": upem,
                               "regular": regular_widths, "bold": bold_widths},
                              ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {OUT} ({len(CHARS)} characters)")


if __name__ == "__main__":
    main()
