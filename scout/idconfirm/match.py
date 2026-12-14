"""Which listing was heard, and whether its tone may be written (ISC-18,
ISC-19, ISC-32).

Evidence picks listings among those on the heard frequency:

  - a heard callsign picks the listings with that base callsign. A callsign
    that matches no listing is ignored: on a voice channel it is most often a
    user's own call;
  - a decoded CTCSS tone picks the listings that list it, up or down. Only a
    tone that was heard counts: hearing none proves nothing, since many
    repeaters send no tone on their output;
  - when both pick, the listings both pick win. When they pick different
    listings, it's ambiguous.

One listing picked is confirmed. Several is ambiguous, and so is several on
the frequency with nothing picking among them: report them all and write no
tone (ISC-19). One listing with no evidence is a frequency match only, and
never gets its tone written (ISC-32).

A confirmed listing gets its tone written (ISC-18) unless a decoded tone
disputes it: the callsign matched, but the repeater's output carries a tone
the listing doesn't list. Then the listing may be stale, so no tone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from scout.idconfirm.callsign import base

_CTCSS = re.compile(r"\d{2,3}\.\d")
TONE_MATCH_HZ = 1.0    # standard tones sit at least 2.3 Hz apart, so this picks at most one


class HeardListing(Protocol):
    callsign: str | None
    output_hz: int
    tone_up: str | None      # "107.2" (CTCSS), "D023" (DCS) or None
    tone_down: str | None


class Verdict(Enum):
    CONFIRMED = "confirmed"
    AMBIGUOUS = "ambiguous"
    UNCONFIRMED = "unconfirmed"


class Evidence(Enum):
    CALLSIGN = "callsign"
    TONE = "tone"


@dataclass(frozen=True)
class Match:
    listings: tuple[HeardListing, ...]   # confirmed: the one; ambiguous: each it could be;
                                         # unconfirmed: those on the frequency, if any
    evidence: frozenset[Evidence]        # what picked them; empty for a frequency match
    tone_disputed: bool = False          # a decoded tone that the picked listing doesn't list

    @property
    def verdict(self) -> Verdict:
        if len(self.listings) > 1:
            return Verdict.AMBIGUOUS
        return Verdict.CONFIRMED if self.listings and self.evidence else Verdict.UNCONFIRMED

    @property
    def listing(self) -> HeardListing | None:
        """The confirmed listing."""
        return self.listings[0] if self.verdict is Verdict.CONFIRMED else None

    @property
    def tone_confirmed(self) -> bool:
        """What to pass to tune_request(): may the listing's tone be written."""
        return self.verdict is Verdict.CONFIRMED and not self.tone_disputed


def confirm(heard_hz: int, listings: Iterable[HeardListing], callsigns: Iterable[str] = (),
            tone_hz: float | None = None) -> Match:
    """Matches one hearing on heard_hz to the listings. callsigns are those
    decoded from its CW or voice ID, written any way (KX0ABC/R works);
    tone_hz is the CTCSS tone decoded from its output, if any."""
    on_frequency = tuple(x for x in listings if x.output_hz == heard_hz)
    heard = {b for c in callsigns if (b := base(c))}
    by_call = tuple(x for x in on_frequency if x.callsign and base(x.callsign) in heard)
    by_tone = tuple(x for x in on_frequency if tone_hz is not None and _lists(x, tone_hz))
    if by_call and by_tone:
        both = tuple(x for x in by_call if x in by_tone)
        return Match(both or by_call + by_tone, frozenset(Evidence))
    if by_call:
        return Match(by_call, frozenset({Evidence.CALLSIGN}), tone_disputed=tone_hz is not None)
    if by_tone:
        return Match(by_tone, frozenset({Evidence.TONE}))
    return Match(on_frequency, frozenset())


def _lists(listing: HeardListing, tone_hz: float) -> bool:
    return any(t and _CTCSS.fullmatch(t) and abs(float(t) - tone_hz) <= TONE_MATCH_HZ
               for t in (listing.tone_up, listing.tone_down))
