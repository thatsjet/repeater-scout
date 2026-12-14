"""Callsigns in text: a CW decode, a whisper transcript, or a listing.

A callsign is a prefix (one or two letters, or a letter and a digit, or a
digit and a letter), one digit, then a suffix of one to three letters:
W7ABC, KX7IY, VE7XYZ. An ID often adds an indicator after a slash (KX7IY/R)
or a location before it (VE7/KX7IY); the base callsign drops both.

Whisper writes a spoken callsign in many forms, so the text is read as a
stream of atoms: a NATO word (kilo, x-ray), a number word (seven, niner), a
lone letter or digit, an alphanumeric chunk (KX7, W7ABC) or a short capital
group (ABC). Spaces, hyphens and sentence punctuation join atoms; any other
word, a slash or an unreadable CW character (*) breaks them. "K J 7 I Y",
"kilo juliet seven india yankee" and "W seven ABC" all read as callsigns.

The text doesn't say where a spoken callsign starts or ends, so extract()
returns every reading that fits: "W seven A B C" gives W7ABC, W7AB and W7A.
The matcher acts only on a reading that is a listed callsign, so the extra
readings cost nothing, and a CW ID with a word space before its indicator
("KX0AB R") still yields KX0AB.
"""

from __future__ import annotations

import re

CALLSIGN = re.compile(r"(?:[A-Z]{1,2}|[A-Z][0-9]|[0-9][A-Z])[0-9][A-Z]{1,3}")

WORDS = {
    "alpha": "A", "alfa": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E",
    "foxtrot": "F", "fox": "F", "golf": "G", "hotel": "H", "india": "I", "juliet": "J",
    "juliett": "J", "kilo": "K", "lima": "L", "mike": "M", "november": "N", "oscar": "O",
    "papa": "P", "quebec": "Q", "romeo": "R", "sierra": "S", "tango": "T", "uniform": "U",
    "victor": "V", "whiskey": "W", "whisky": "W", "xray": "X", "yankee": "Y", "zulu": "Z",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "niner": "9",
}
_XRAY = re.compile(r"\bx[\s-]?ray\b", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9']+|[^A-Za-z0-9\s.,;:!?\"()-]")   # a word, or a character that breaks


def base(callsign: str) -> str | None:
    """The base callsign of one written callsign: "kx7iy/r" gives "KX7IY",
    "VE7/KX7IY" gives "KX7IY". None when no part of it is a callsign."""
    parts = [p for p in callsign.strip().upper().split("/") if CALLSIGN.fullmatch(p)]
    return max(parts, key=len) if parts else None


def extract(text: str) -> list[str]:
    """Every base callsign the text can be read as, in order of appearance and
    longest first where readings start together, so the first is the best guess."""
    found: dict[str, None] = {}
    for run in _runs(text):
        for i in range(len(run)):
            for j in range(len(run), i, -1):
                reading = "".join(run[i:j])
                if CALLSIGN.fullmatch(reading):
                    found.setdefault(reading)
    return list(found)


def _runs(text: str) -> list[list[str]]:
    """The text's atoms, split into runs wherever a breaker falls."""
    runs: list[list[str]] = [[]]
    for token in _TOKEN.findall(_XRAY.sub("xray", text)):
        atom = _atom(token)
        if atom is None:
            if runs[-1]:
                runs.append([])
        else:
            runs[-1].append(atom)
    return [r for r in runs if r]


def _atom(token: str) -> str | None:
    word = WORDS.get(token.lower())
    if word:
        return word
    if not token.isalnum():
        return None
    if len(token) == 1 or any(c.isdigit() for c in token) or (token.isupper() and len(token) <= 3):
        return token.upper()
    return None
