"""Which listing was heard, and whether its tone may be written.

Evidence picks listings among those on the heard frequency:

  - a heard callsign picks the listings with that base callsign. A callsign
    that matches no listing is ignored: on a voice channel it is most often a
    user's own call;
  - a decoded CTCSS tone picks the listings that list it, up or down. Only a
    tone that was heard counts: hearing none proves nothing, since many
    repeaters send no tone on their output;
  - when both pick, the listings both pick win.

One listing picked is confirmed. Anything else confirms nothing: several
picked, a callsign and a tone that pick different listings, or no evidence
at all, which is a frequency match only.

A confirmed listing gets its tone written unless a decoded tone
disputes it: the callsign matched, but the repeater's output carries a tone
the listing doesn't list. Then the listing may be stale, so no tone.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from scout.idconfirm.callsign import base
from scout.listings import Ctcss, parse_tone

TONE_MATCH_HZ = 1.0    # standard tones sit at least 2.3 Hz apart, so this picks at most one


class HeardListing(Protocol):
    callsign: str | None
    output_hz: int
    tone_up: str | None      # "107.2" (CTCSS), "D023" (DCS) or None
    tone_down: str | None


@dataclass(frozen=True)
class Match:
    listing: HeardListing
    by_callsign: bool        # a heard callsign picked it, not only its tone
    tone_ok: bool            # no decoded tone disputes it: what to pass to tune_request()


def confirm(heard_hz: int, listings: Iterable[HeardListing], callsigns: Iterable[str] = (),
            tone_hz: float | None = None) -> Match | None:
    """The listing one hearing on heard_hz confirms, or None. callsigns are
    those decoded from its CW or voice ID, written any way (KX0ABC/R works);
    tone_hz is the CTCSS tone decoded from its output, if any."""
    on_frequency = [x for x in listings if x.output_hz == heard_hz]
    heard = {b for c in callsigns if (b := base(c))}
    by_call = [x for x in on_frequency if x.callsign and base(x.callsign) in heard]
    by_tone = [x for x in on_frequency if tone_hz is not None and _lists(x, tone_hz)]
    if by_call and by_tone:
        picked, tone_ok = [x for x in by_call if x in by_tone], True
    elif by_call:
        picked, tone_ok = by_call, tone_hz is None
    else:
        picked, tone_ok = by_tone, True
    return Match(picked[0], bool(by_call), tone_ok) if len(picked) == 1 else None


def _lists(listing: HeardListing, tone_hz: float) -> bool:
    return any(isinstance(t := parse_tone(text), Ctcss) and abs(t.hz - tone_hz) <= TONE_MATCH_HZ
               for text in (listing.tone_up, listing.tone_down))
