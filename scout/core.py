"""The core: one step a second. It takes what the edges gathered since the
last step (the fix, what the SDR heard, ID and tone confirmations, the
head unit's button actions, radio events) and returns the ScoutState every
screen draws from, plus the buzzer patterns to play. What each button does in
each state is the head unit's actions() table (scout/headunit.py), so the
corner labels and the behaviour can't drift apart (ISC-71). All hardware lives outside it, so a
recorded drive can be replayed through it in collect or full mode (ISC-51,
ISC-53).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from scout.config import Config
from scout.confirm import Confirmation
from scout.driveend import DriveEnd
from scout.headunit import Action, Buzz, TuneTo
from scout import geo
from scout.liveness import NO_EVIDENCE, TimesHeard, liveness
from scout.observations import ObservationLog, PassTracker, utc_now
from scout.position import Fix
from scout.proposer import Proposer, ProposerConfig, target_for
from scout.radio.driver import RadioState, tune_request
from scout.radio.profile import RadioProfile
from scout.state import Health, Link, Mode, NearbySite, Phase, Position, ScoutState, Sdr, Target
from scout.subband import Outcome, SubBandController

TUNED_SHOW_S = 5.0
STARTING_GRACE_S = 60.0
LIVENESS_REFRESH_S = 60.0
DETECTION_GAP_S = 10.0       # a carrier back after this long is a new detection
COUNTDOWN_REPEAT_S = 15.0
PENDING_MAX_S = 120.0        # an accepted repeater still waiting after this long is dropped


@dataclass
class Inputs:
    fix: Fix | None                              # PositionService.current(): None when stale (ISC-12)
    fix_age_s: float | None = None               # the last fix's age, however old
    heard: dict[int, float] = field(default_factory=dict)   # output Hz -> SNR dB, since the last step
    listened: dict[int, float] = field(default_factory=dict)  # output Hz -> seconds the SDR listened, unblinded
    blinded: bool = False                        # the SDR was overloaded (ISC-56)
    confirmations: list = field(default_factory=list)   # Confirmation, or (listing id, method, value)
    actions: list[Action] = field(default_factory=list)    # from headunit.action_for()
    radio_events: list[str] = field(default_factory=list)  # from ModeSupervisor.tick()
    radio_state: RadioState | None = None
    mode: Mode = Mode.COLLECT
    link: Link = Link.NONE
    sdr: Sdr = Sdr.OK
    night: bool = False


@dataclass(frozen=True)
class Output:
    state: ScoutState
    buzz: tuple[Buzz, ...]                       # patterns, played in order
    halt: bool                                   # shut the Pi down now


def coverage_from(cfg: Config):
    c = cfg.coverage

    def coverage_m(listing) -> float:
        base = c.two_m_km if listing.output_hz < 300_000_000 else c.seventy_cm_km
        extra = c.approximate_extra_km if not getattr(listing, "position_exact", True) else 0.0
        return (base + extra) * 1000.0
    return coverage_m


class ScoutCore:
    def __init__(self, cfg: Config, listings: list, log: ObservationLog, profile: RadioProfile,
                 subband: SubBandController, now: float):
        coverage_m = coverage_from(cfg)
        self.cfg, self.log, self.profile, self.subband = cfg, log, profile, subband
        self.listings = {x.id: x for x in listings}
        self.tracker = PassTracker(log, listings, coverage_m, receiver="sdr",
                                   min_dwell_s=cfg.coverage.min_silent_dwell_s)
        p = cfg.proposer
        self.proposer = Proposer(profile, listings, ProposerConfig(
            lookahead_m=p.lookahead_km * 1000, cone_deg=p.cone_deg, hold_s=p.hold_s,
            propose_unconfirmed=p.propose_unconfirmed), coverage_m=coverage_m)
        self._on_bench = bool(cfg.gps.bench_position)      # then no drive ever ends, whatever the GPS says
        self.drive_end = DriveEnd(parked_s=cfg.drive_end.parked_min * 60, countdown_s=cfg.drive_end.countdown_s)
        self.live = liveness(log.path)
        self.times_heard = TimesHeard(listings, coverage_m)
        self.times_heard.refresh(log.path)
        self.confirmed_now: set[int] = set()
        self.tone_blocked: set[int] = set()
        self.quiet = False
        self._started = now
        self._live_at = now
        self._ever_fix = False
        self._had_fix = False
        self._last_heard: dict[int, float] = {}
        self._tuned: Target | None = None
        self._tuned_until = 0.0
        self._pending: Target | None = None
        self._countdown_buzz_at: float | None = None
        self._halting = False
        self._halt_sent = False
        self._pending_since = 0.0
        self._pending_picked = False      # the pending tune was picked on the phone, not proposed (ISC-78)
        self._no_fix_announced = False
        self._last_proposal: Target | None = None
        self._blind_since: str | None = None
        self._blind_reason = "clipping"

    async def step(self, now: float, inp: Inputs) -> Output:
        buzz: list[Buzz] = []
        mode = inp.mode.value
        stamp = None if inp.fix is None else {"lat": inp.fix.lat, "lon": inp.fix.lon,
                                              "fix_age_s": round(inp.fix.age(now), 1), "fix_time": inp.fix.fix_time}

        for event in inp.radio_events:
            if event in ("no_radio", "radio_lost"):
                buzz.append(Buzz.LOOK)
            if event == "radio_lost":
                self.drive_end.radio_dropped()
            elif event == "radio_connected":
                self.subband.link_returned()

        confirmed_ids = set()
        for c in inp.confirmations:
            c = c if isinstance(c, Confirmation) else Confirmation(*c)
            if c.listing_id in self.listings and stamp is not None:
                self.log.record_confirmation(c.listing_id, c.method, c.value, "sdr", mode, stamp)
                confirmed_ids.add(c.listing_id)
                if not c.tone_ok:
                    self.tone_blocked.add(c.listing_id)   # its output's tone disagreed with the listing
        self.confirmed_now |= confirmed_ids

        transmitting = inp.mode is Mode.FULL and inp.radio_state is not None and bool(inp.radio_state.transmitting)
        blinded = inp.blinded or transmitting     # ISC-56: the radio's TX state in full mode, clipping in either
        self._log_blinding(blinded, "transmitting" if transmitting else "clipping")
        if stamp is not None and not blinded:
            for hz, snr in inp.heard.items():
                if now - self._last_heard.get(hz, float("-inf")) > DETECTION_GAP_S:
                    self.log.record_detection("sdr", mode, hz, snr, stamp)
                self._last_heard[hz] = now
        listened = {} if transmitting else inp.listened    # the SDR's own blinding is already left out of it
        self.tracker.update(now, stamp, mode, listened, set() if blinded else set(inp.heard), confirmed_ids)

        if now - self._live_at >= LIVENESS_REFRESH_S:
            self.live, self._live_at = liveness(self.log.path), now
            self.times_heard.refresh(self.log.path)

        if inp.radio_state is not None:
            self.subband.observe(inp.radio_state, now)    # before any Accept, so it's judged on this poll

        skip = False
        for action in inp.actions:
            if self.drive_end.counting:
                self.drive_end.cancel(now)          # any press cancels the countdown, and does nothing else (ISC-41)
                self._countdown_buzz_at = None
                continue
            if action is Action.SHUT_DOWN:
                self._halting = True                 # the head unit sends it only after a 3 s hold (ISC-37, ISC-38)
            elif action is Action.TOGGLE_QUIET:
                self.quiet = not self.quiet          # ISC-70
            elif action is Action.CANCEL_TUNE:
                self.subband.cancel()
                self._pending = None
            elif action is Action.SKIP:
                skip = True                          # ISC-69
            elif action is Action.ACCEPT:
                buzz += await self._accept(now, inp)
            elif isinstance(action, TuneTo):
                buzz += await self._tune_to(now, inp, action.listing_id)

        outcome = await self.subband.tick(now)
        if outcome is Outcome.TUNED:
            buzz.append(Buzz.TUNED)
            self._tuned, self._tuned_until, self._pending = self._pending, now + TUNED_SHOW_S, None
        elif outcome is Outcome.FAILED:
            buzz.append(Buzz.LOOK)
            self._pending = None

        proposal = self.proposer.tick(now, inp.fix, self.live, self.confirmed_now, skip=skip, no_tone=self.tone_blocked)
        if proposal.changed and proposal.proposal is not None:
            buzz.append(Buzz.AHEAD)
        if self.subband.pending is not None and (
                inp.mode is not Mode.FULL or now - self._pending_since > PENDING_MAX_S
                or self._pending is None
                or (not self._pending_picked and self._pending.listing_id not in proposal.candidate_ids)):
            self.subband.cancel()                    # it fell behind, waited too long, or the radio is gone
            self._pending = None

        if inp.fix is not None:
            self._ever_fix = self._had_fix = True
        elif self._had_fix:
            self._had_fix = False
            buzz.append(Buzz.LOOK)                   # the fix just went stale
        elif not self._ever_fix and not self._no_fix_announced and now - self._started >= STARTING_GRACE_S:
            self._no_fix_announced = True
            buzz.append(Buzz.LOOK)                   # no fix at all since start (ISC-12)

        event = None if self._on_bench else self.drive_end.update(now, inp.fix)
        if event == "countdown":
            buzz.append(Buzz.SHUTDOWN)
            self._countdown_buzz_at = now
        elif event == "halt":
            self._halting = True
        elif self.drive_end.counting and now - self._countdown_buzz_at >= COUNTDOWN_REPEAT_S:
            buzz.append(Buzz.SHUTDOWN)
            self._countdown_buzz_at = now

        halt_now = self._halting and not self._halt_sent
        if halt_now:
            self._halt_sent = True
            self.tracker.close_all(mode)
            self._log_blinding(False, self._blind_reason)   # a blinded stretch still open gets its row
            self.log.end_session()

        state = self._state(now, inp, proposal)
        # Quiet silences every alert but the shutdown countdown, which ends in the Pi powering off.
        return Output(state, tuple(b for b in buzz if not self.quiet or b is Buzz.SHUTDOWN), halt_now)

    def _nearby(self) -> tuple[NearbySite, ...]:
        """Every listing in range, and whether it's been heard: on an earlier trip, or
        on this pass as the pass tracker judges it (confirmed, or a signal heard twice
        a minute apart on a frequency no other listing in range shares)."""
        out = []
        for listing_id, pass_heard in self.tracker.in_range().items():
            x = self.listings[listing_id]          # the tracker tracks these same listings
            live = self.live.get(x.id)
            last_heard = None if live is None else live.last_heard
            heard_now = x.id in self.confirmed_now or pass_heard
            out.append(NearbySite(x.id, x.latitude, x.longitude, x.output_hz, x.location,
                                  heard_now or last_heard is not None, input_hz=x.input_hz, tone=x.tone_up,
                                  mode=x.icom_mode, callsign=x.callsign, last_heard=last_heard, heard_now=heard_now,
                                  times_heard=self.times_heard[x.id]))
        return tuple(out)

    def _log_blinding(self, blinded: bool, reason: str) -> None:
        """Records each blinded stretch once it ends, with why (ISC-56)."""
        if blinded and self._blind_since is None:
            self._blind_since, self._blind_reason = utc_now(), reason
        elif blinded and reason == "transmitting":
            self._blind_reason = reason
        elif not blinded and self._blind_since is not None:
            self.log.record_blinded(self._blind_since, utc_now(), self._blind_reason)
            self._blind_since = None

    async def _accept(self, now: float, inp: Inputs) -> list[Buzz]:
        target = self._last_proposal       # Accept is offered only on the proposal screen, so this is what it showed
        if target is None or inp.mode is not Mode.FULL:
            return []                                # collect mode: no button sends anything (ISC-55)
        listing = self.listings[target.listing_id]
        request = tune_request(listing, self.profile, tone_confirmed=target.tone_confirmed,
                               label=f"{listing.output_hz / 1e6:.3f}{target.offset_sign} {listing.location}")
        return await self._request_tune(now, target, request, picked=False)

    async def _tune_to(self, now: float, inp: Inputs, listing_id: int) -> list[Buzz]:
        """A repeater the operator picked on the phone's map (ISC-78). It gets its
        listed tone though unconfirmed, unless a decoded tone disagreed with it."""
        listing = self.listings.get(listing_id)
        if listing is None or inp.mode is not Mode.FULL or self.profile.mode_for(listing) is None:
            return []                                # collect mode sends nothing (ISC-55)
        lv = self.live.get(listing_id, NO_EVIDENCE)
        tone_ok = listing_id not in self.tone_blocked
        confirmed = tone_ok and (listing_id in self.confirmed_now or lv.confirmed)
        distance = None if inp.fix is None else geo.distance_m(inp.fix.lat, inp.fix.lon,
                                                               listing.latitude, listing.longitude)
        target = replace(target_for(listing, self.profile, lv, confirmed, distance),
                         tone_set_unconfirmed=tone_ok and not confirmed and listing.tone_up is not None)
        request = tune_request(listing, self.profile, tone_confirmed=confirmed, operator_pick=tone_ok,
                               label=f"{listing.output_hz / 1e6:.3f}{target.offset_sign} {listing.location}")
        return await self._request_tune(now, target, request, picked=True)

    async def _request_tune(self, now: float, target: Target, request, picked: bool) -> list[Buzz]:
        self._pending, self._pending_since, self._pending_picked = target, now, picked
        outcome = await self.subband.accept(request, now)
        if outcome is Outcome.TUNED:
            self._tuned, self._tuned_until, self._pending = target, now + TUNED_SHOW_S, None
            return [Buzz.TUNED]
        if outcome is Outcome.NOT_YET:
            return [Buzz.NOT_YET]
        self._pending = None
        return [Buzz.LOOK] if outcome is Outcome.FAILED else []

    def _state(self, now: float, inp: Inputs, proposal) -> ScoutState:
        self._last_proposal = proposal.proposal
        if self._halting:
            phase = Phase.SHUTTING_DOWN
        elif self.drive_end.counting:
            phase = Phase.COUNTDOWN
        elif inp.fix is None:
            phase = Phase.STARTING if not self._ever_fix and now - self._started < STARTING_GRACE_S else Phase.NO_POSITION
        elif self.subband.pending is not None:
            phase = Phase.NOT_YET
        elif self._tuned is not None and now < self._tuned_until:
            phase = Phase.TUNED
        elif proposal.proposal is not None:
            phase = Phase.PROPOSING
        else:
            phase = Phase.WATCHING
        shown = {Phase.NOT_YET: self._pending, Phase.TUNED: self._tuned}.get(phase, proposal.proposal)
        fix = inp.fix
        return ScoutState(
            phase=phase, mode=inp.mode,
            health=Health(gps_fix_age_s=inp.fix_age_s, radio=inp.link, sdr=inp.sdr,
                          radio_name=self.profile.model if inp.link is Link.OK else None,
                          gps_bench=inp.fix is not None and inp.fix.bench),
            proposal=shown, same_frequency=proposal.same_frequency if phase is Phase.PROPOSING else (),
            more_candidates=proposal.more_candidates, targets_ahead=proposal.targets_ahead,
            position=None if fix is None else Position(fix.lat, fix.lon, fix.speed_mps, fix.track_deg),
            band=self.subband.band, countdown_s=self.drive_end.remaining(now), quiet=self.quiet, night=inp.night,
            not_yet_reason=self.subband.blocked(now) if phase is Phase.NOT_YET else None,
            listings_count=len(self.listings),
            nearby=() if fix is None else self._nearby(),
            notes={"countdown_reason": self.drive_end.reason} if phase is Phase.COUNTDOWN else {})
