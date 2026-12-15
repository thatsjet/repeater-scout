"""The head unit, seen from the Pi: what its screen shows, how its four
buttons are lit, its buzzer rhythms, what a press means, and the
newline-delimited JSON protocol over the one USB cable (ISC-45).

Everything here is drawn from a ScoutState and follows the G1 design pack Jet
approved on 2026-12-13 (Direction A): a black screen, white type, one amber
accent and red for faults; Accept top left with Skip below it, Quiet top
right with Power below it; each screen corner labels the button beside it.
Sizes are pixels on the real 320x240 screen (the pack draws it at 2x).

A press comes out of here as an Action. What Accept, Skip and Quiet then do
to proposals, the radio and alerts belongs to the rest of the program.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from enum import Enum

from scout.position import MAX_FIX_AGE_S
from scout.state import Health, Link, Mode, Phase, ScoutState, Sdr, Target

WHITE = "#FFFFFF"
AMBER = "#FFB000"
RED = "#FF5A4F"
GREY = "#8F8F8F"     # the status line
SOFT = "#BDBDBD"     # secondary text
MUTED = "#9A9A9A"    # the WATCHING headline

HOLD_MS = 3000           # Power held this long shuts down (ISC-37); shorter never does (ISC-38)
NIGHT_BRIGHTNESS = 0.45  # backlight and button lights between sunset and sunrise (ISC-47)
MAX_LINE = 256           # bytes; the head unit's messages are far shorter, so a longer line is noise
_METRES_PER_MILE = 1609.344


class Button(Enum):
    ACCEPT = "accept"   # top left
    SKIP = "skip"       # below Accept
    QUIET = "quiet"     # top right
    POWER = "power"     # below Quiet


class Action(Enum):
    """What a press asks the rest of Repeater Scout to do."""
    ACCEPT = "accept"                      # put Sub on the proposal (full mode only)
    SKIP = "skip"                          # show the next best candidate, just this once (ISC-69)
    CANCEL_TUNE = "cancel_tune"            # drop the accepted repeater still waiting for a quiet Sub
    TOGGLE_QUIET = "toggle_quiet"          # silence alerts, or bring them back (ISC-70)
    SHUT_DOWN = "shut_down"                # Power held HOLD_MS or longer (ISC-37)
    CANCEL_COUNTDOWN = "cancel_countdown"  # any press during the drive-end countdown (ISC-41)


@dataclass(frozen=True)
class TuneTo:
    """A repeater the operator picked on the phone view's map, to put Sub on (ISC-78)."""
    listing_id: int


class Light(Enum):
    OFF = "off"
    STEADY = "steady"
    DIM = "dim"
    PULSE = "pulse"
    BLINK = "blink"


class Buzz(Enum):
    AHEAD = "ahead"         # two short: a repeater ahead is proposed
    TUNED = "tuned"         # one short: Sub is on the repeater you accepted
    NOT_YET = "not_yet"     # one long: it tunes once Sub is quiet
    LOOK = "look"           # four quick: GPS, the radio or the SDR dropped out
    SHUTDOWN = "shutdown"   # long, short, long: the drive-end countdown is running


# Milliseconds on, off, on and so on. Provisional until Jet judges them by ear
# on the bench with the real piezo (ISC-40); headunit/buzzer_test.py plays them.
RHYTHMS: dict[Buzz, tuple[int, ...]] = {
    Buzz.AHEAD: (120, 100, 120),
    Buzz.TUNED: (120,),
    Buzz.NOT_YET: (600,),
    Buzz.LOOK: (80, 80, 80, 80, 80, 80, 80),
    Buzz.SHUTDOWN: (400, 150, 120, 150, 400),
}
SHUTDOWN_REPEAT_S = 15   # the shutdown rhythm sounds again this often until the countdown ends


# --- The screen model --------------------------------------------------------

@dataclass(frozen=True)
class Span:
    """A run of text in one size, colour and weight."""
    text: str
    size: int                  # px: the font's em height on the 320x240 screen
    colour: str = WHITE
    bold: bool = True
    gap: int = 8               # px after the previous span on its line
    x: int | None = None       # or a fixed column, px from the left margin


@dataclass(frozen=True)
class Line:
    """Spans sharing one baseline, left to right. A line of one span wraps."""
    spans: tuple[Span, ...]
    gap: int = 0               # px above the line


@dataclass(frozen=True)
class Screen:
    body: tuple[Line, ...]                                        # centred between the bars
    corners: Mapping[Button, Span] = field(default_factory=dict)  # beside each button it labels
    status: tuple[Span, ...] = ()                                 # top right, if Quiet's corner is free
    note: Span | None = None                                      # bottom bar text that labels no button


def _line(*spans: Span, gap: int = 0) -> Line:
    return Line(spans, gap)


def _note(text: str) -> Span:
    return Span(text, 11, SOFT, bold=False)


# --- What each button does ---------------------------------------------------

def actions(state: ScoutState) -> dict[Button, Action | None]:
    """What a press of each button does now; None means nothing. Power's
    action needs a hold of HOLD_MS (ISC-37, ISC-38)."""
    if state.phase is Phase.SHUTTING_DOWN:
        return dict.fromkeys(Button)
    if state.phase is Phase.COUNTDOWN:
        return dict.fromkeys(Button, Action.CANCEL_COUNTDOWN)
    accept = skip = None
    if state.phase is Phase.PROPOSING:
        accept = Action.ACCEPT if state.mode is Mode.FULL else None   # ISC-55
        skip = Action.SKIP if state.more_candidates > 0 else None
    elif state.phase is Phase.NOT_YET:
        skip = Action.CANCEL_TUNE
    return {Button.ACCEPT: accept, Button.SKIP: skip,
            Button.QUIET: Action.TOGGLE_QUIET, Button.POWER: Action.SHUT_DOWN}


def action_for(state: ScoutState, press: Press) -> Action | None:
    """What this press does in this state."""
    action = actions(state)[press.button]
    if action is Action.SHUT_DOWN and press.ms < HOLD_MS:
        return None
    return action


def _corner_label(action: Action | None, state: ScoutState) -> Span | None:
    """The corner label for a button's action. Quiet and Power keep their
    names on the panel, so their corners stay free for the status line and
    notes; every other corner is blank exactly when its button does nothing
    (ISC-71)."""
    if action is Action.ACCEPT:
        return Span("ACCEPT", 12, AMBER)
    if action is Action.SKIP:
        return Span(f"SKIP · {state.more_candidates} more", 11, SOFT)
    if action is Action.CANCEL_TUNE:
        return Span("SKIP cancels", 11, SOFT)
    if action is Action.CANCEL_COUNTDOWN:
        return Span("CANCEL", 11, AMBER)
    return None


def lights_for(state: ScoutState) -> dict[Button, Light]:
    """Accept pulses while it can put a proposal on Sub, Skip is lit while it
    can step on or cancel, Quiet while alerts are silenced, and Power glows
    while Repeater Scout runs and blinks during the countdown."""
    now = actions(state)
    running = state.phase is not Phase.SHUTTING_DOWN
    return {
        Button.ACCEPT: Light.PULSE if now[Button.ACCEPT] is Action.ACCEPT else Light.OFF,
        Button.SKIP: Light.STEADY if now[Button.SKIP] in (Action.SKIP, Action.CANCEL_TUNE) else Light.OFF,
        Button.QUIET: Light.STEADY if state.quiet and running else Light.OFF,
        Button.POWER: (Light.BLINK if state.phase is Phase.COUNTDOWN
                       else Light.DIM if running else Light.OFF),
    }


def brightness_for(state: ScoutState) -> float:
    """Backlight and button lights: full by day, dimmed at night with the
    same colours (ISC-47)."""
    return NIGHT_BRIGHTNESS if state.night else 1.0


# --- Words on the screen -----------------------------------------------------

def _mhz(hz: int) -> str:
    """147250000 -> "147.250"; at least three decimals, more only when needed."""
    whole, frac = divmod(hz, 1_000_000)
    digits = f"{frac:06d}".rstrip("0").ljust(3, "0")
    return f"{whole}.{digits}"


def _miles(metres: float) -> int:
    return round(metres / _METRES_PER_MILE)


def _tone(t: Target, capital: bool = True) -> str:
    if t.tone is not None and t.tone.startswith("D"):
        return f"DCS {t.tone[1:]}"
    text = "no tone" if t.tone is None else f"tone {t.tone}"
    return text.capitalize() if capital else text


def _offset(t: Target) -> str:
    khz = abs(t.input_hz - t.output_hz) // 1000
    if khz == 0:
        return "simplex"
    return f"offset {khz} kHz" if khz < 1000 else f"offset {khz / 1000:g} MHz"


def _heard(t: Target) -> str:
    if t.trips == 0:
        return "first trip past it"
    return f"heard on {t.heard_trips} of {t.trips} trip{'' if t.trips == 1 else 's'}"


def _dv_route(t: Target) -> str:
    """The D-STAR repeater's callsign and module: "KX0RPT  B" -> "KX0RPT B"."""
    return " ".join((t.dv_rpt1 or t.callsign or "").split())


def _names(state: ScoutState) -> str:
    return " or ".join(t.name for t in (_proposal(state), *state.same_frequency))


def _target_words(t: Target, name: str) -> str:
    """ "147.250 + Grants Pass" """
    return " ".join(part for part in (_mhz(t.output_hz), t.offset_sign, name) if part)


def _frequency(t: Target, sign_colour: str, gap: int) -> Line:
    spans = [Span(_mhz(t.output_hz), 60)]
    if t.offset_sign:
        spans.append(Span(t.offset_sign, 40, sign_colour))
    return Line(tuple(spans), gap)


def _writes_tone(state: ScoutState) -> bool:
    """Accept writes the listed tone only when the repeater's ID or decoded
    tone matched this listing and no other listing shares the frequency
    (ISC-18, ISC-19, ISC-32). A repeater picked on the phone's map had its
    listed tone written unconfirmed (ISC-78)."""
    t = _proposal(state)
    return t.mode != "DV" and t.tone is not None and (
        t.tone_set_unconfirmed or (t.tone_confirmed and not state.same_frequency))


def _proposal(state: ScoutState) -> Target:
    if state.proposal is None:
        raise ValueError(f"the {state.phase.value} screen needs a proposal")
    return state.proposal


_SDR_STATUS = {Sdr.OK: ("SDR", GREY), Sdr.NONE: ("NO SDR", AMBER),
               Sdr.BLINDED: ("SDR BLINDED", AMBER), Sdr.FAULT: ("SDR FAULT", RED)}


def _status(h: Health) -> tuple[Span, ...]:
    """GPS fix age, radio link and SDR, grey when fine (ISC-36)."""
    age = h.gps_fix_age_s
    if h.gps_bench:
        gps = Span("BENCH POS", 9, AMBER)
    elif age is None:
        gps = Span("NO GPS", 9, RED)
    else:
        gps = Span(f"GPS {round(age)}s", 9, RED if age > MAX_FIX_AGE_S else GREY)
    radio = Span("RADIO", 9, GREY, gap=7) if h.radio is Link.OK else Span("NO RADIO", 9, AMBER, gap=7)
    sdr_text, sdr_colour = _SDR_STATUS[h.sdr]
    return gps, radio, Span(sdr_text, 9, sdr_colour, gap=7)


# --- One screen per phase ----------------------------------------------------

Body = tuple[tuple[Line, ...], Span | None]   # the lines, and the bottom bar's note


def _starting(s: ScoutState) -> Body:
    h = s.health
    sdr = {Sdr.OK: ("ready", WHITE), Sdr.NONE: ("not found", AMBER),
           Sdr.BLINDED: ("blinded", AMBER), Sdr.FAULT: ("fault", RED)}[h.sdr]
    radio = {Link.OK: (h.radio_name or "connected", WHITE), Link.NONE: ("not connected", AMBER),
             Link.LOST: ("not answering", AMBER)}[h.radio]
    has_fix = h.gps_fix_age_s is not None and h.gps_fix_age_s <= MAX_FIX_AGE_S
    gps = ("bench position", AMBER) if h.gps_bench else ("ready", WHITE) if has_fix else ("waiting for a fix", AMBER)
    count = f"{s.listings_count} repeater{'' if s.listings_count == 1 else 's'}"
    rows = (("Listings", (count, WHITE)), ("SDR", sdr), ("Radio", radio), ("GPS", gps))
    body = (_line(Span("Repeater Scout", 22)),) + tuple(
        _line(Span(label, 15, SOFT, bold=False), Span(value, 15, colour, x=148), gap=9 if i == 0 else 5)
        for i, (label, (value, colour)) in enumerate(rows))
    return body, _note("Proposals start once GPS has a fix.")


_LISTING_COUNT = {2: "TWO", 3: "THREE", 4: "FOUR"}


def _proposing(s: ScoutState) -> Body:
    t = _proposal(s)
    full = s.mode is Mode.FULL
    listings = (t, *s.same_frequency)
    headline = ["AHEAD"]
    if t.distance_m is not None:
        headline.append(f"{_miles(t.distance_m)} MI")
    if len(listings) > 1:
        headline.append(f"{_LISTING_COUNT.get(len(listings), str(len(listings)))} LISTINGS")
    elif t.mode == "DV":
        headline.append("D-STAR")
    body = [_line(Span(" · ".join(headline), 14, AMBER)), _frequency(t, AMBER, gap=4)]

    if len(listings) > 1:   # ISC-19: show them all and set no tone
        body += [_line(Span(other.name, 16), Span(f"· {_tone(other, capital=False)}", 16, bold=False, gap=4),
                       gap=4 if i == 0 else 1)
                 for i, other in enumerate(listings[:3])]
        if len(listings) > 3:
            body.append(_line(Span(f"and {len(listings) - 3} more", 16, SOFT, bold=False), gap=1))
        body.append(_line(Span("Not told apart yet, so no tone is set.", 12, SOFT, bold=False), gap=4))
        return tuple(body), _note("Accept tunes it, no tone" if full else "Dial it in by hand")

    if t.mode == "DV":
        what = _dv_route(t)
    elif t.tone_confirmed or t.tone is None:
        what = _tone(t)
    else:
        what = f"Listed {_tone(t, capital=False)}"
    body += [_line(Span(t.name, 23), gap=4),
             _line(Span(what, 18, bold=False),
                   Span(_heard(t) if full else _offset(t), 12, SOFT, bold=False, gap=10), gap=4)]
    if not full:
        note = "Dial it in by hand"
    elif t.mode == "DV":
        note = "Accept sets DV and routing"
    elif t.tone is not None and not _writes_tone(s):
        note = "Accept tunes it, no tone"
    else:
        note = None
    return tuple(body), _note(note) if note else None


def _tuned(s: ScoutState) -> Body:
    t = _proposal(s)
    if t.mode == "DV":
        done = "DV and routing set"
    elif _writes_tone(s):
        done = f"{_tone(t)} set" + (", unconfirmed" if t.tone_set_unconfirmed else "")
    else:
        done = "No tone set"
    body = (_line(Span("✓", 15), Span("ON SUB NOW", 14, gap=6)),
            _frequency(t, WHITE, gap=4),
            _line(Span(_names(s), 23), gap=4),
            _line(Span(done, 18, bold=False), gap=4))
    return body, _note("Back to watching the road in a few seconds.")


_NOT_YET_REASONS = {"sub busy": "Sub is busy", "just transmitted": "You just transmitted"}


def _not_yet(s: ScoutState) -> Body:
    t = _proposal(s)
    reason = _NOT_YET_REASONS.get(s.not_yet_reason or "", "Waiting for a quiet Sub")
    body = (_line(Span("NOT YET", 14, AMBER)),
            _line(Span(reason, 30), gap=6),
            _line(Span(f"Tunes to {_target_words(t, _names(s))}", 17, bold=False), gap=6),
            _line(Span("once Sub has been quiet for 10 s and you haven't transmitted", 13, SOFT, bold=False),
                  gap=6))
    return body, None


def _watching(s: ScoutState) -> Body:
    body = [_line(Span("WATCHING", 14, MUTED)), _line(Span("Nothing better ahead", 28), gap=7)]
    targets = s.targets_ahead
    if targets:
        distances = [t.distance_m for t in targets if t.distance_m is not None]
        where = (f"in the next {math.ceil(max(distances) / _METRES_PER_MILE / 10) * 10} mi"
                 if distances else "ahead")
        plural = "" if len(targets) == 1 else "s"
        nxt = targets[0]
        far = f", {_miles(nxt.distance_m)} mi" if nxt.distance_m is not None else ""
        body += [_line(Span(f"{len(targets)} candidate{plural} {where}", 15, bold=False), gap=7),
                 _line(Span(f"Next up: {_target_words(nxt, nxt.name)}{far}", 13, SOFT, bold=False), gap=7)]
    return tuple(body), None


def _no_position(s: ScoutState) -> Body:
    age = s.health.gps_fix_age_s
    body = [_line(Span("NO POSITION", 14, RED)),
            _line(Span(f"GPS fix is {round(age)} s old" if age is not None else "No GPS fix yet", 28), gap=7),
            _line(Span("No proposals until it's back", 16, bold=False), gap=7)]
    if s.mode is Mode.FULL:
        body.append(_line(Span("Sub stays where it is.", 13, SOFT, bold=False), gap=7))
    return tuple(body), None


def _countdown(s: ScoutState) -> Body:
    left = s.countdown_s
    if left is None:
        raise ValueError("the countdown screen needs countdown_s")
    reason = s.notes.get("countdown_reason", "PARKED 15 MIN")
    return (_line(Span(reason, 14, AMBER)),
            _line(Span("Shutting down in", 26), gap=5),
            _line(Span(f"{left // 60}:{left % 60:02d}", 66), gap=5)), None


def _shutting_down(s: ScoutState) -> Body:
    return (_line(Span("Shutting down", 30)),
            _line(Span("Saving this drive's log", 16, SOFT, bold=False), gap=7),
            _line(Span("The screen goes dark when it's safe to unplug.", 14, bold=False), gap=7)), None


_BODIES = {
    Phase.STARTING: _starting,
    Phase.WATCHING: _watching,
    Phase.PROPOSING: _proposing,
    Phase.NOT_YET: _not_yet,
    Phase.TUNED: _tuned,
    Phase.NO_POSITION: _no_position,
    Phase.COUNTDOWN: _countdown,
    Phase.SHUTTING_DOWN: _shutting_down,
}


def screen_for(state: ScoutState) -> Screen:
    """The head unit's screen for this state, as drawn in the G1 pack."""
    body, note = _BODIES[state.phase](state)
    if state.phase is Phase.STARTING:
        status: tuple[Span, ...] = (Span("STARTING", 9, GREY),)
    elif state.phase in (Phase.COUNTDOWN, Phase.SHUTTING_DOWN):
        status = ()
    else:
        status = _status(state.health)
    corners = {button: label for button, action in actions(state).items()
               if (label := _corner_label(action, state)) is not None}
    return Screen(body, corners, status, note)


# --- The protocol: one JSON object per line ----------------------------------
#
# Pi to head unit: screen, lights, buzz, brightness. Head unit to Pi: hello
# (on boot, then every 2 s until the Pi first speaks), press and error.

def screen_message(screen: Screen) -> dict:
    return {
        "type": "screen",
        "status": [asdict(s) for s in screen.status],
        "corners": {button.value: asdict(s) for button, s in screen.corners.items()},
        "body": [{"gap": line.gap, "spans": [asdict(s) for s in line.spans]} for line in screen.body],
        "note": asdict(screen.note) if screen.note else None,
    }


def lights_message(lights: Mapping[Button, Light]) -> dict:
    return {"type": "lights", **{button.value: light.value for button, light in lights.items()}}


def buzz_message(buzz: Buzz) -> dict:
    return {"type": "buzz", "name": buzz.value, "ms": list(RHYTHMS[buzz])}


def brightness_message(level: float) -> dict:
    return {"type": "brightness", "level": level}


def encode(message: dict) -> bytes:
    """One line on the wire, UTF-8, ending in a newline."""
    return (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


@dataclass(frozen=True)
class Hello:
    """The head unit started (or hasn't heard from the Pi yet): send it everything."""
    firmware: str


@dataclass(frozen=True)
class Press:
    button: Button
    ms: int   # how long it was held; a press still held at HOLD_MS is reported then


@dataclass(frozen=True)
class HeadUnitError:
    """The firmware caught an exception; worth logging."""
    message: str


class ProtocolError(ValueError):
    """A line from the head unit that isn't a message: noise, a REPL banner,
    a traceback, or a message this version doesn't know."""


def parse(line: bytes | str) -> Hello | Press | HeadUnitError:
    """One line from the head unit, checked."""
    if isinstance(line, bytes):
        if len(line) > MAX_LINE:
            raise ProtocolError(f"line of {len(line)} bytes")
        try:
            line = line.decode()
        except UnicodeDecodeError as e:
            raise ProtocolError("not UTF-8") from e
    try:
        msg = json.loads(line)
    except ValueError as e:
        raise ProtocolError(f"not JSON: {line[:40]!r}") from e
    if not isinstance(msg, dict):
        raise ProtocolError("not a JSON object")
    kind = msg.get("type")
    if kind == "press":
        try:
            button = Button(msg.get("button"))
        except ValueError as e:
            raise ProtocolError(f"no such button: {msg.get('button')!r}") from e
        ms = msg.get("ms")
        if type(ms) is not int or ms < 0:
            raise ProtocolError(f"bad press duration: {ms!r}")
        return Press(button, ms)
    if kind == "hello":
        firmware = msg.get("firmware")
        if not isinstance(firmware, str) or not firmware:
            raise ProtocolError("hello without a firmware version")
        return Hello(firmware)
    if kind == "error":
        message = msg.get("message")
        if not isinstance(message, str):
            raise ProtocolError("error without a message")
        return HeadUnitError(message)
    raise ProtocolError(f"unknown message type: {kind!r}")
