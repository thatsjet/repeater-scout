"""The core: one step a second. It takes what the edges gathered since the
last step (the fix, what the SDR heard, ID and tone confirmations, tunes
asked for on the phone, the radio's state and mode) and returns the
ScoutState the phone view draws from. All hardware lives outside it, so a
recorded drive can be replayed through it in collect or full mode.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from scout.config import Config
from scout.confirm import Confirmation
from scout.driveend import DriveEnd
from scout import geo
from scout.liveness import NO_EVIDENCE, TimesHeard, liveness
from scout.observations import ObservationLog, PassTracker, utc_now
from scout.position import Fix
from scout.proposer import Proposer, target_for
from scout.radio.driver import RadioState, TuneRequest, tune_request
from scout.radio.profile import RadioProfile
from scout.state import Calling, Mode, NearbySite, Position, ScoutState, Tune, offset_sign
from scout.subband import Outcome, SubBandController

TUNED_SHOW_S = 5.0
LIVENESS_REFRESH_S = 60.0
DETECTION_GAP_S = 10.0       # a carrier back after this long is a new detection
PENDING_MAX_S = 120.0        # a repeater still waiting for its band after this long is dropped


@dataclass
class Inputs:
    fix: Fix | None                              # PositionService.current(): None when stale
    fix_age_s: float | None = None               # the last fix's age, however old
    heard: dict[int, float] = field(default_factory=dict)   # output Hz -> SNR dB, since the last step
    listened: dict[int, float] = field(default_factory=dict)  # output Hz -> seconds the SDR listened, unblinded
    blinded: bool = False                        # the SDR was overloaded
    confirmations: list[Confirmation] = field(default_factory=list)
    picks: list[int | Calling] = field(default_factory=list)   # listing ids and calling frequencies picked on the
                                                 # phone view, through Scout.request_tune
    radio_state: RadioState = RadioState(link_up=False)
    mode: Mode = Mode.COLLECT


@dataclass(frozen=True)
class Output:
    state: ScoutState
    halt: bool                                   # the drive has ended: shut the Pi down


def coverage_from(cfg: Config):
    c = cfg.coverage

    def coverage_m(listing) -> float:
        base = c.two_m_km if listing.output_hz < 300_000_000 else c.seventy_cm_km
        extra = 0.0 if listing.position_exact else c.approximate_extra_km
        return (base + extra) * 1000.0
    return coverage_m


class ScoutCore:
    def __init__(self, cfg: Config, listings: list, log: ObservationLog, profile: RadioProfile,
                 subband: SubBandController, now: float):
        coverage_m = coverage_from(cfg)
        self.cfg, self.log, self.profile, self.subband = cfg, log, profile, subband
        self.listings = {x.id: x for x in listings}
        self.calling = tuple(Calling(hz) for hz in (round(mhz * 1e6) for mhz in cfg.phoneview.calling_mhz)
                             if profile.covers(hz) and "FM" in profile.modes)
        self.tracker = PassTracker(log, listings, coverage_m, cfg.coverage.min_silent_dwell_s)
        self.proposer = Proposer(profile, listings, cfg.proposer, coverage_m)
        self._on_bench = bool(cfg.gps.bench_position)      # then no drive ever ends, whatever the GPS says
        self.drive_end = DriveEnd(cfg.drive_end.parked_min * 60, cfg.drive_end.countdown_s)
        self.times_heard = TimesHeard(listings, coverage_m)
        self.times_heard.refresh(log.path)
        self.live = liveness(log.path, self.times_heard.noise)
        self.confirmed_now: set[int] = set()
        self._tone_blocked: set[int] = set()
        self._mode = Mode.COLLECT
        self._live_at = now
        self._last_heard: dict[int, float] = {}
        self._tuned: Tune | None = None
        self._tuned_until = 0.0
        self._pending: Tune | None = None         # the last pick, shown while the controller holds it
        self._pending_since = 0.0
        self._blind_since: str | None = None
        self._blind_reason = "clipping"

    def start_logging(self) -> None:
        """Starts the log's session. What was going on already, a pass, a signal
        or a blinded stretch, is logged as starting now: the clock had the wrong
        date before. A repeater identified already is listened to again, so its
        ID or tone is logged too."""
        self.log.start_session(self.cfg.coverage.min_silent_dwell_s)
        self.tracker.restart()
        self.confirmed_now.clear()
        self._last_heard.clear()
        self._blind_since = None

    async def step(self, now: float, inp: Inputs) -> Output:
        mode = inp.mode.value
        stamp = None if inp.fix is None else inp.fix.stamp(now)

        if inp.mode is not self._mode:             # the radio answered, or stopped answering
            self._mode = inp.mode
            if inp.mode is Mode.FULL:
                self.subband.link_returned()
            else:
                self.drive_end.radio_dropped(now)

        confirmed_ids = set()
        for c in inp.confirmations:
            if c.listing_id in self.listings and stamp is not None:
                self.log.record_confirmation(c.listing_id, c.method, c.value, mode, stamp)
                confirmed_ids.add(c.listing_id)
                if not c.tone_ok:
                    self._tone_blocked.add(c.listing_id)   # its output's tone disagreed with the listing
        self.confirmed_now |= confirmed_ids

        transmitting = inp.mode is Mode.FULL and bool(inp.radio_state.transmitting)
        blinded = inp.blinded or transmitting     # the radio's TX state in full mode, clipping in either
        self._log_blinding(blinded, "transmitting" if transmitting else "clipping")
        if stamp is not None and not blinded:
            for hz, snr in inp.heard.items():
                if now - self._last_heard.get(hz, float("-inf")) > DETECTION_GAP_S:
                    self.log.record_detection(mode, hz, snr, stamp)
                self._last_heard[hz] = now
        listened = {} if transmitting else inp.listened    # the SDR's own blinding is already left out of it
        self.tracker.update(now, stamp, mode, listened, set() if blinded else set(inp.heard), confirmed_ids)

        if now - self._live_at >= LIVENESS_REFRESH_S:
            self.times_heard.refresh(self.log.path)
            self.live, self._live_at = liveness(self.log.path, self.times_heard.noise), now

        self.subband.observe(inp.radio_state)    # before any tune, so it's judged on this poll
        for pick in inp.picks:
            if isinstance(pick, Calling):
                self._call(now, inp, pick)
            else:
                self._pick(now, inp, pick)
        if await self.subband.tick(now) is Outcome.TUNED:
            self._tuned, self._tuned_until = self._pending, now + TUNED_SHOW_S
        if self.subband.pending is not None and (inp.mode is not Mode.FULL or now - self._pending_since > PENDING_MAX_S):
            self.subband.cancel()                    # it waited too long, or the radio is gone

        proposal = self.proposer.tick(now, inp.fix, self.live, self.confirmed_now)

        halt = not self._on_bench and self.drive_end.update(now, inp.fix)
        return Output(self._state(now, inp, proposal), halt)

    def close(self) -> None:
        """Ends the session: open passes close, and a blinded stretch still open gets its row."""
        self.tracker.close_all(self._mode.value)
        self._log_blinding(False, self._blind_reason)
        self.log.end_session()

    def _nearby(self) -> tuple[NearbySite, ...]:
        """Every listing in range, and whether it's been heard: on an earlier trip, or
        on this pass as the pass tracker judges it (confirmed, or a signal heard twice
        a minute apart on a frequency no other listing in range shares), unless the
        signal has turned out to be noise."""
        out = []
        for listing_id, pass_heard in self.tracker.in_range().items():
            x = self.listings[listing_id]          # the tracker tracks these same listings
            live = self.live.get(x.id)
            last_heard = None if live is None else live.last_heard
            noise = (self.log.session_id, x.id) in self.times_heard.noise
            heard_now = x.id in self.confirmed_now or (pass_heard and not noise)
            out.append(NearbySite(x.id, x.latitude, x.longitude, x.output_hz, x.location, input_hz=x.input_hz,
                                  tone=x.tone_up, mode=x.icom_mode, callsign=x.callsign, last_heard=last_heard,
                                  heard_now=heard_now, times_heard=self.times_heard[x.id]))
        return tuple(out)

    def _log_blinding(self, blinded: bool, reason: str) -> None:
        """Records each blinded stretch once it ends, with why."""
        if blinded and self._blind_since is None:
            self._blind_since, self._blind_reason = utc_now(), reason
        elif blinded and reason == "transmitting":
            self._blind_reason = reason
        elif not blinded and self._blind_since is not None:
            self.log.record_blinded(self._blind_since, utc_now(), self._blind_reason)
            self._blind_since = None

    def _pick(self, now: float, inp: Inputs, listing_id: int) -> None:
        """A repeater the operator picked on the phone view, for the controller
        to tune. It gets its listed tone though unconfirmed, unless a decoded
        tone disagreed with it."""
        listing = self.listings.get(listing_id)
        if listing is None or inp.mode is not Mode.FULL or self.profile.mode_for(listing) is None:
            return                                   # collect mode sends nothing
        lv = self.live.get(listing_id, NO_EVIDENCE)
        tone_ok = listing_id not in self._tone_blocked
        distance = None if inp.fix is None else geo.distance_m(inp.fix.lat, inp.fix.lon,
                                                               listing.latitude, listing.longitude)
        target = target_for(listing, self.profile, lv, distance)
        request = tune_request(listing, self.profile, send_tone=tone_ok,
                               label=f"{listing.output_hz / 1e6:.3f}{offset_sign(listing)} {listing.location}")
        confirmed = listing_id in self.confirmed_now or lv.confirmed
        tone = "none" if request.tone is None else "confirmed" if confirmed else "unconfirmed"
        self._pending, self._pending_since = Tune(target, None, tone), now
        self.subband.queue(request)

    def _call(self, now: float, inp: Inputs, calling: Calling) -> None:
        """A calling frequency the operator picked on the phone view, for the controller to tune."""
        if inp.mode is not Mode.FULL or calling not in self.calling:
            return
        hz = calling.output_hz
        self._pending, self._pending_since = Tune(calling, None, "none"), now
        self.subband.queue(TuneRequest(hz, hz, "FM", label=f"{hz / 1e6:.3f} calling"))

    def _state(self, now: float, inp: Inputs, proposal) -> ScoutState:
        if self.subband.pending is not None:
            tune = replace(self._pending, waiting=self.subband.blocked(now))
        else:
            tune = self._tuned if now < self._tuned_until else None
        fix = inp.fix
        return ScoutState(
            mode=inp.mode, fix_age_s=inp.fix_age_s, bench=fix is not None and fix.bench, tune=tune,
            proposal=proposal.proposal, targets_ahead=proposal.targets_ahead,
            position=None if fix is None else Position(fix.lat, fix.lon, fix.track_deg),
            nearby=() if fix is None else self._nearby(), calling=self.calling,
            logging=self.log.session_id is not None)
