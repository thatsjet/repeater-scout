"""Radio profiles (ISC-64): the bands and modes a radio can use. Repeater
Scout proposes and tunes only listings the operator's radio can use, and keeps
every other listing stored.

A listing's modes come from RepeaterBook: the CSV's Modes column ("FM AllStar
EchoLink", "DSTAR", "FM DMR", "FM Fusion WIRES-X") and the Icom group list's
mode (FM, FM-N or DV). Linked systems such as AllStar, EchoLink, IRLP and
WIRES-X aren't modes a radio tunes, so they're ignored here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

# RepeaterBook's words for the modes a radio can tune, mapped to Repeater
# Scout's mode names.
_RB_MODES = {"FM": "FM", "DSTAR": "DV", "D-STAR": "DV", "DMR": "DMR", "FUSION": "C4FM",
             "YSF": "C4FM", "P25": "P25", "NXDN": "NXDN", "M17": "M17"}


class ListingLike(Protocol):
    output_hz: int
    icom_mode: str
    modes: str


def modes_of(listing: ListingLike) -> frozenset[str]:
    """The modes a listing's repeater offers, as Repeater Scout names them:
    FM, FM-N (narrow FM), DV (D-STAR), DMR, C4FM, P25, NXDN, M17."""
    found = {_RB_MODES[w.upper()] for w in listing.modes.split() if w.upper() in _RB_MODES}
    if listing.icom_mode == "DV":
        found.add("DV")
    if listing.icom_mode == "FM-N" and "FM" in found:
        found.discard("FM")
        found.add("FM-N")
    return frozenset(found)


@dataclass(frozen=True)
class RadioProfile:
    name: str
    bands_hz: tuple[tuple[int, int], ...]   # (lowest, highest) output frequency it can receive and use
    modes: tuple[str, ...]                  # in order of preference when a listing offers several

    @property
    def model(self) -> str:
        """The name without its maker: "ID-5100A"."""
        return self.name.split(maxsplit=1)[-1]

    def covers(self, hz: int) -> bool:
        return any(lo <= hz <= hi for lo, hi in self.bands_hz)

    def mode_for(self, listing: ListingLike) -> str | None:
        """The mode this radio would use for the listing, or None if it can't use it."""
        if not self.covers(listing.output_hz):
            return None
        offered = modes_of(listing)
        return next((m for m in self.modes if m in offered), None)

    def can_use(self, listing: ListingLike) -> bool:
        return self.mode_for(listing) is not None


ID_5100A = RadioProfile(
    name="Icom ID-5100A",
    bands_hz=((144_000_000, 148_000_000), (430_000_000, 450_000_000)),
    modes=("FM", "FM-N", "DV"),
)
