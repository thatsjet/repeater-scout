"""The head unit, seen from the Pi: what its screen shows, how its four
buttons are lit, its buzzer rhythms, what a press means, and the
newline-delimited JSON protocol over the one USB cable (ISC-45).

Everything here is drawn from a ScoutState and follows the big-text layout
Jet approved on the real screen on 2026-12-19: black, bold white type, one
amber accent and red for faults, and nothing smaller than SMALL, so it reads
at arm's length without glasses (ISC-80). Accept is top left with Skip below
it, Quiet top right with Power below it. A label with an arrow names the
button beside it; corner text with no arrow is only information.

A press comes out of here as an Action. What Accept, Skip and Quiet then do
to proposals, the radio and alerts belongs to the rest of the program.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from enum import Enum

from scout.position import MAX_FIX_AGE_S
from scout.state import Health, Link, Mode, Phase, ScoutState, Sdr, Target

WHITE = "#FFFFFF"
AMBER = "#FFB000"
RED = "#FF5A4F"
SOFT = "#BDBDBD"     # secondary text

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
    ACCEPT = "accept"                      # put the radio on the proposal (full mode only)
    SKIP = "skip"                          # show the next best candidate, just this once (ISC-69)
    CANCEL_TUNE = "cancel_tune"            # drop the accepted repeater still waiting for a quiet band
    TOGGLE_QUIET = "toggle_quiet"          # silence alerts, or bring them back (ISC-70)
    SHUT_DOWN = "shut_down"                # Power held HOLD_MS or longer (ISC-37)
    CANCEL_COUNTDOWN = "cancel_countdown"  # any press during the drive-end countdown (ISC-41)


@dataclass(frozen=True)
class TuneTo:
    """A repeater the operator picked on the phone view's map, to tune (ISC-78)."""
    listing_id: int


class Light(Enum):
    OFF = "off"
    STEADY = "steady"
    DIM = "dim"
    PULSE = "pulse"
    BLINK = "blink"


class Buzz(Enum):
    AHEAD = "ahead"         # two short: a repeater ahead is proposed
    TUNED = "tuned"         # one short: the radio is on the repeater you accepted
    NOT_YET = "not_yet"     # one long: it tunes once the band is quiet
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

# Font sizes: px of em height on the 320x240 screen, 0.13 mm each.
SMALL = 34    # the smallest text allowed; its capitals are 3 mm tall (ISC-80)
LARGE = 46
HUGE = 78     # the proposed frequency

# Baselines, px from the top.
TOP, FREQUENCY, TOWN, SITE, BOTTOM = 30, 101, 154, 189, 228
ROWS = (92, 148, 204)   # three LARGE lines under a TOP heading


@dataclass(frozen=True)
class Text:
    """One line of bold text. The head unit shrinks a line that's too wide,
    down to SMALL, and then drops whole words from its end."""
    text: str
    y: int
    size: int = SMALL
    colour: str = WHITE
    align: str = "left"   # or "right", "center"


@dataclass(frozen=True)
class Label:
    """What a button does, drawn SMALL in its corner with an arrow to it."""
    text: str
    colour: str = AMBER


@dataclass(frozen=True)
class Screen:
    texts: tuple[Text, ...]
    corners: Mapping[Button, Label] = field(default_factory=dict)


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


_LABELS = {Action.ACCEPT: Label("ACCEPT"), Action.SKIP: Label("SKIP", WHITE),
           Action.CANCEL_TUNE: Label("CANCEL"), Action.CANCEL_COUNTDOWN: Label("CANCEL")}
# Quiet and Power aren't here: their names are printed on the panel, so their
# corners are labelled only when they do something else (ISC-71).


def lights_for(state: ScoutState) -> dict[Button, Light]:
    """Accept pulses while it can tune a proposal, Skip is lit while it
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


def _miles(t: Target) -> str | None:
    return None if t.distance_m is None else f"{round(t.distance_m / _METRES_PER_MILE)} mi"


def _tone(t: Target) -> str:
    if t.tone is None:
        return "no tone"
    return f"DCS {t.tone[1:]}" if t.tone.startswith("D") else t.tone


def _signed(t: Target, text: str) -> str:
    """ "+ 136.5": the offset's direction, then text."""
    return f"{t.offset_sign} {text}".lstrip()


def _place(t: Target) -> tuple[str, str]:
    """RepeaterBook's "Fernhollow - Kestrel Butte" as a town and a site."""
    town, _, site = t.name.partition(" - ")
    return town, site


_ONE_LINE = 15   # characters that always fit one SMALL line


def _places(targets: tuple[Target, ...]) -> tuple[str, str]:
    """The town and site lines for listings that can't be told apart. Both of
    two are named (ISC-19)."""
    if len(targets) == 1:
        return _place(targets[0])
    towns = list(dict.fromkeys(_place(t)[0] for t in targets))
    sites = list(dict.fromkeys(_place(t)[1] for t in targets if _place(t)[1]))
    if len(towns) == 1 and len(sites) > 1:
        joined = " or ".join(sites)
        if len(joined) <= _ONE_LINE:
            return towns[0], joined
        towns = sites   # the sites tell them apart, not the town
    if len(towns) == 1:
        return towns[0], f"{len(targets)} listings"
    joined = " or ".join(towns)
    if len(joined) <= _ONE_LINE:
        return joined, ""
    return towns[0], f"or {towns[1]}" if len(towns) == 2 else f"or {len(towns) - 1} others"


def _dv_route(t: Target) -> str:
    """The D-STAR repeater's callsign and module: "KX0RPT  B" -> "KX0RPT B"."""
    return " ".join((t.dv_rpt1 or t.callsign or "").split())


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


def _what_accept_sets(s: ScoutState) -> str:
    t = _proposal(s)
    if t.mode == "DV":
        return "D-STAR"
    return _signed(t, _tone(t) if _writes_tone(s) else "no tone")


def _what_to_dial(s: ScoutState) -> str:
    """Offset and tone to set by hand, with a "?" on a tone that's only listed."""
    t = _proposal(s)
    if t.mode == "DV":
        return _signed(t, "D-STAR")
    if len({x.tone for x in (t, *s.same_frequency)}) > 1:
        return _signed(t, "tone?")
    return _signed(t, _tone(t) + ("" if t.tone is None or t.tone_confirmed else "?"))


NO_RADIO = ("NO RADIO", AMBER)
_SDR_FAULTS = {Sdr.FAULT: ("SDR FAULT", RED), Sdr.NONE: ("NO SDR", AMBER), Sdr.BLINDED: ("SDR BLINDED", AMBER)}


def _faults(h: Health) -> list[tuple[str, str]]:
    """What's wrong, worst first; empty when all is well (ISC-36)."""
    faults = []
    if h.gps_fix_age_s is None or h.gps_fix_age_s > MAX_FIX_AGE_S:
        faults.append(("NO GPS", RED))
    if h.sdr in _SDR_FAULTS:
        faults.append(_SDR_FAULTS[h.sdr])
    if h.radio is not Link.OK:
        faults.append(NO_RADIO)
    if h.gps_bench:
        faults.append(("BENCH POS", AMBER))
    return faults


def _line(words: tuple[str, str] | None, y: int) -> tuple[Text, ...]:
    """A (text, colour) line at y, or nothing."""
    return (Text(words[0], y, colour=words[1]),) if words and words[0] else ()


# --- One screen per phase ----------------------------------------------------

def _starting(s: ScoutState) -> tuple[Text, ...]:
    h = s.health
    sdr = {Sdr.OK: ("ready", WHITE), Sdr.NONE: ("not found", AMBER),
           Sdr.BLINDED: ("blinded", AMBER), Sdr.FAULT: ("fault", RED)}[h.sdr]
    radio = {Link.OK: ("ready", WHITE), Link.NONE: ("none", AMBER), Link.LOST: ("lost", AMBER)}[h.radio]
    has_fix = h.gps_fix_age_s is not None and h.gps_fix_age_s <= MAX_FIX_AGE_S
    gps = ("bench", AMBER) if h.gps_bench else ("ready", WHITE) if has_fix else ("waiting", AMBER)
    texts = [Text("Starting", 44, LARGE)]
    for y, name, (value, colour) in ((105, "SDR", sdr), (155, "Radio", radio), (205, "GPS", gps)):
        texts += [Text(name, y, colour=SOFT), Text(value, y, colour=colour, align="right")]
    return tuple(texts)


def _proposing(s: ScoutState) -> tuple[Text, ...]:
    t = _proposal(s)
    by_hand = s.mode is not Mode.FULL
    listings = (t, *s.same_frequency)
    town, site = _places(listings)
    detail = (site, WHITE)
    if by_hand and t.mode == "DV":
        detail = (_dv_route(t), WHITE)
    elif by_hand and len({x.tone for x in listings}) > 1:
        tones = " or ".join(dict.fromkeys(_tone(x) for x in listings))
        if site:   # the tones need its line
            town = f"{_place(t)[0]} +{len(listings) - 1}"
        detail = (tones, WHITE)
    faults = _faults(s.health)
    heading = None
    if by_hand and NO_RADIO in faults:   # Accept's corner is free: say why
        heading = NO_RADIO
        faults.remove(NO_RADIO)
    miles = _miles(t)
    return (*_line(heading, TOP),
            *((Text(miles, TOP, colour=AMBER, align="right"),) if miles else ()),
            Text(_mhz(t.output_hz), FREQUENCY, HUGE),
            Text(town, TOWN, LARGE),
            *_line(faults[0] if faults else detail, SITE),
            Text(_what_to_dial(s) if by_hand else _what_accept_sets(s), BOTTOM, align="right"))


def _tuned(s: ScoutState) -> tuple[Text, ...]:
    t = _proposal(s)
    town, site = _places((t, *s.same_frequency))
    faults = _faults(s.health)
    detail = ("not confirmed", AMBER) if t.tone_set_unconfirmed else faults[0] if faults else (site, WHITE)
    done = _what_accept_sets(s) + (" set" if t.mode == "DV" or _writes_tone(s) else "")
    return (Text(f"ON {s.band.upper()} NOW", TOP, colour=AMBER),
            Text(_mhz(t.output_hz), FREQUENCY, HUGE),
            Text(town, TOWN, LARGE),
            *_line(detail, SITE),
            Text(done, BOTTOM))


def _not_yet(s: ScoutState) -> tuple[Text, ...]:
    why = {"band busy": f"{s.band.capitalize()} is busy", "just transmitted": "You transmitted"}
    faults = _faults(s.health)
    return (Text("NOT YET", TOP, colour=AMBER),
            Text(why.get(s.not_yet_reason or "", f"Waiting for {s.band}"), ROWS[0], LARGE),
            Text(f"{_mhz(_proposal(s).output_hz)} waits", ROWS[1], LARGE),
            *_line(faults[0] if faults else None, SITE))


def _watching(s: ScoutState) -> tuple[Text, ...]:
    faults = _faults(s.health)
    heading = _line(faults[0] if faults else ("WATCHING", SOFT), TOP)
    if not s.targets_ahead:
        return (*heading, Text("Nothing ahead", ROWS[1], LARGE))
    t = s.targets_ahead[0]
    miles = _miles(t)
    return (*heading,
            Text(f"Next: {miles}" if miles else "Next", ROWS[0], LARGE),
            Text(f"{_mhz(t.output_hz)} {t.offset_sign}".rstrip(), ROWS[1], LARGE),
            Text(_place(t)[0], ROWS[2], LARGE))


def _no_position(s: ScoutState) -> tuple[Text, ...]:
    age = s.health.gps_fix_age_s
    how_long = "yet" if age is None else f"for {round(age)} s" if age < 120 else f"for {int(age // 60)} min"
    others = [f for f in _faults(s.health) if f[0] != "NO GPS"]
    return (Text("No GPS fix", 60, LARGE, RED),
            Text(how_long, 116, LARGE),
            Text("Proposals off", 190, LARGE),
            *_line(others[0] if others else None, BOTTOM))


_COUNTDOWN_REASONS = {"parked": "Parked. Off in", "radio": "No radio. Off in"}   # DriveEnd.reason


def _countdown(s: ScoutState) -> tuple[Text, ...]:
    left = s.countdown_s
    if left is None:
        raise ValueError("the countdown screen needs countdown_s")
    return (Text(_COUNTDOWN_REASONS.get(s.notes.get("countdown_reason"), "Off in"), 72),
            Text(f"{left // 60}:{left % 60:02d}", 168, 112, align="center"))


def _shutting_down(s: ScoutState) -> tuple[Text, ...]:
    return (Text("Shutting down", 60, LARGE),
            Text("Unplug when", 140, LARGE, SOFT),
            Text("screen is dark", 192, LARGE, SOFT))


_TEXTS = {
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
    """The head unit's screen for this state."""
    corners = {button: _LABELS[action] for button, action in actions(state).items() if action in _LABELS}
    return Screen(_TEXTS[state.phase](state), corners)


# --- The protocol: one JSON object per line ----------------------------------
#
# Pi to head unit: screen, lights, buzz, brightness. Head unit to Pi: hello
# (on boot, then every 2 s until the Pi first speaks), press and error.

def screen_message(screen: Screen) -> dict:
    return {
        "type": "screen",
        "corners": {button.value: asdict(label) for button, label in screen.corners.items()},
        "texts": [asdict(text) for text in screen.texts],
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
