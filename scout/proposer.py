"""The proposer: the best confirmed repeater ahead (ISC-55, ISC-64, ISC-10,
ISC-69).

Each tick it looks at the listings the operator's radio can use (ISC-64)
within the look-ahead distance that are either within coverage now or ahead
of the truck (inside a cone around its direction of travel). It proposes only
a confirmed one: a repeater whose ID or tone has matched its listing on some
trip, so every proposal is one Repeater Scout has heard identify itself.
Among those it prefers a high liveness score and a short distance.

A new best must stay best for the hold time (20 s by default) before it
replaces the proposal (ISC-10), so the screen and the buzzer don't flap.
When the current proposal stops being a candidate (it's behind you), the next
best takes over at once. The current proposal counts as ahead in a wider cone
than a newcomer does, so a curve in the road doesn't flip it away and back. Skip replaces the proposal with the next best at
once, just this once (ISC-69): the skipped repeater can come back, but only
by staying best for a full hold time again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from scout import geo
from scout.liveness import NO_EVIDENCE, Liveness
from scout.observations import default_coverage_m
from scout.position import Fix
from scout.radio.profile import RadioProfile
from scout.state import Target


@dataclass(frozen=True)
class ProposerConfig:
    lookahead_m: float = 80_000.0      # how far ahead to look
    cone_deg: float = 60.0             # "ahead" is within this many degrees of the direction of travel
    keep_extra_deg: float = 45.0       # the current proposal stays "ahead" this much further round
    moving_mps: float = 2.0            # below this, direction of travel is unknown: every direction counts
    hold_s: float = 20.0               # ISC-10
    distance_weight: float = 0.5       # how much a far repeater loses against a near one
    propose_unconfirmed: bool = False  # propose listings never confirmed (off: evidence beats the directory)
    targets_listed: int = 8            # how many targets ahead the phone view lists


@dataclass(frozen=True)
class Proposal:
    proposal: Target | None
    same_frequency: tuple[Target, ...]   # other candidates on the proposal's frequency (ISC-19)
    more_candidates: int                 # other confirmed candidates Skip could step through
    targets_ahead: tuple[Target, ...]    # nearest first, confirmed or not
    changed: bool                        # a new proposal this tick: buzz two short
    candidate_ids: frozenset[int] = frozenset()   # every listing ahead or in range now


@dataclass
class Proposer:
    profile: RadioProfile
    listings: Iterable
    config: ProposerConfig = field(default_factory=ProposerConfig)
    coverage_m: object = default_coverage_m
    _current: int | None = None
    _challenger: int | None = None
    _challenger_since: float | None = None

    def __post_init__(self) -> None:
        self.listings = [x for x in self.listings if self.profile.can_use(x)]

    def tick(self, now: float, fix: Fix | None, live: dict[int, Liveness],
             confirmed_now: set[int] = frozenset(), skip: bool = False, no_tone: set[int] = frozenset()) -> Proposal:
        """One evaluation. fix is PositionService.current() (None with no valid
        fix: no proposals, ISC-12). confirmed_now holds listings whose ID or
        tone matched this session."""
        if fix is None:
            self._current = self._challenger = self._challenger_since = None
            return Proposal(None, (), 0, (), False)
        scored = self._candidates(fix, live, confirmed_now, keep_id=self._current)
        targets = tuple(sorted((t for t, _ in scored), key=lambda t: t.distance_m)[: self.config.targets_listed])
        eligible = [(t, s) for t, s in scored
                    if self.config.propose_unconfirmed or t.listing_id in confirmed_now
                    or live.get(t.listing_id, NO_EVIDENCE).confirmed]
        eligible.sort(key=lambda ts: (-ts[1], ts[0].distance_m, ts[0].listing_id))
        ids = [t.listing_id for t, _ in eligible]
        before = self._current

        if skip and self._current is not None:
            rest = [i for i in ids if i != self._current]
            if rest:
                self._current, self._challenger, self._challenger_since = rest[0], None, None
        elif self._current not in ids:
            self._current = ids[0] if ids else None   # the old one is gone: take the best at once
            self._challenger = self._challenger_since = None
        elif ids and ids[0] != self._current:
            if self._challenger != ids[0]:
                self._challenger, self._challenger_since = ids[0], now
            elif now - self._challenger_since >= self.config.hold_s:
                self._current, self._challenger, self._challenger_since = ids[0], None, None
        else:
            self._challenger = self._challenger_since = None

        by_id = {t.listing_id: t for t, _ in eligible}
        current = by_id.get(self._current)
        same = tuple(t for t, _ in scored if current and t.output_hz == current.output_hz
                     and t.listing_id != current.listing_id)
        told_apart = current is not None and current.listing_id in confirmed_now and not any(
            t.listing_id in confirmed_now for t in same)
        if current is not None and ((same and not told_apart) or current.listing_id in no_tone):
            current = _without_tone(current)  # shared and not told apart (ISC-19), or its tone was disputed
        others = len([i for i in ids if i != self._current])
        return Proposal(current, same, others, targets, self._current is not None and self._current != before,
                        frozenset(t.listing_id for t, _ in scored))

    def _candidates(self, fix: Fix, live: dict[int, Liveness], confirmed_now: set[int],
                    keep_id: int | None = None) -> list[tuple[Target, float]]:
        cfg = self.config
        moving = fix.track_deg is not None and (fix.speed_mps or 0.0) >= cfg.moving_mps
        out = []
        for x in self.listings:
            d = geo.distance_m(fix.lat, fix.lon, x.latitude, x.longitude)
            if d > cfg.lookahead_m:
                continue
            in_range = d <= self.coverage_m(x)
            cone = cfg.cone_deg + (cfg.keep_extra_deg if x.id == keep_id else 0.0)
            ahead = not moving or geo.angle_between(geo.bearing_deg(fix.lat, fix.lon, x.latitude, x.longitude),
                                                    fix.track_deg) <= cone
            if not (in_range or ahead):
                continue
            lv = live.get(x.id, NO_EVIDENCE)
            confirmed = x.id in confirmed_now or lv.confirmed
            target = target_for(x, self.profile, lv, confirmed, d)
            out.append((target, lv.score - cfg.distance_weight * d / cfg.lookahead_m))
        return out


def target_for(x, profile: RadioProfile, lv: Liveness, confirmed: bool, distance_m: float | None) -> Target:
    """Listing x as the operator sees it."""
    return Target(
        listing_id=x.id, output_hz=x.output_hz, input_hz=x.input_hz, mode=profile.mode_for(x),
        tone=x.tone_up, tone_confirmed=confirmed, name=x.location, callsign=x.callsign,
        dv_rpt1=getattr(x, "dstar_repeater", None), lat=x.latitude, lon=x.longitude, distance_m=distance_m,
        heard_trips=lv.heard_trips, trips=lv.trips, last_heard=lv.last_heard)


def _without_tone(t: Target) -> Target:
    return Target(**{**t.__dict__, "tone_confirmed": False})
