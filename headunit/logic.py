"""The head unit's logic with no hardware in it, so it runs and is tested
under CPython as well as MicroPython: the pin plan, debouncing and press
timing, button light waveforms, buzzer sequencing, the protocol's checks and
the screen layout. main.py makes the hardware calls.

Plain Python that MicroPython also runs: no dataclasses, enums or typing.
"""

import json
import math

VERSION = "0.2.0"

WIDTH = 320
HEIGHT = 240
MARGIN = 8        # px, left and right
SMALL = 34        # the smallest font size allowed; scout/headunit.py's SMALL (ISC-80)
TOP = 30          # the baselines of the corner labels
BOTTOM = 228
CAP = 0.67        # capital letters' height, as a fraction of the font size

HOLD_MS = 3000    # a press still down this long is reported then; scout/headunit.py acts on it (ISC-37)
DEBOUNCE_MS = 20
MAX_LINE = 8192   # bytes; a screen message is under 1 KB

# The four arcade buttons: name, switch GPIO (pulled up, so a press reads
# low), LED GPIO, and the screen corner beside it. These are slots 1, 2, 4 and
# 5 of the build guide's pin table. On the RP2350, GPIO n drives PWM channel
# ((n >> 1) % 8, A or B), so these four LEDs, the backlight (GP20, 2A) and a
# passive buzzer (GP27, 5B) each get a channel of their own. Slot 3's LED
# (GP11) would share 5B with the buzzer, and slot 6's (GP26) 5A with GP10.
BUTTONS = (
    ("accept", 0, 9, "top left"),
    ("skip", 1, 10, "bottom left"),
    ("quiet", 3, 21, "top right"),
    ("power", 4, 22, "bottom right"),
)
BUTTON_NAMES = tuple(b[0] for b in BUTTONS)
BUZZER_PIN = 27
BUZZER_TONE_HZ = 0          # 0: an active buzzer, switched on and off. A passive one needs its tone, such as 2700.
BACKLIGHT_PIN = 20          # PWM, driven by PicoGraphics
RGB_LED_PINS = (6, 7, 8)    # the Display Pack's own LED: plain outputs held high (off), never PWM

LIGHT_MODES = ("off", "steady", "dim", "pulse", "blink")
DIM_LEVEL = 0.15   # Power's glow while Repeater Scout runs
PULSE_MS = 1600    # one breath of Accept's pulse
BLINK_MS = 1000    # Power's blink during the countdown: on for half, off for half
GAMMA = 2.2        # so a level reads as that fraction of full brightness to the eye


def pwm_channel(gpio):
    """The RP2350 PWM channel a GPIO drives, such as (5, "B") for GP27."""
    return ((gpio >> 1) % 8, "AB"[gpio & 1])


# --- Buttons -----------------------------------------------------------------

class ButtonTracker:
    """Debounces one button and reports each press exactly once: when it's
    released, or when it has been held HOLD_MS, whichever comes first."""

    def __init__(self):
        self.raw = False          # the last reading
        self.raw_since = 0        # when the reading last changed
        self.down = False         # the debounced state
        self.down_since = 0
        self.reported = True      # this press has been reported

    def update(self, pressed, now_ms):
        """Feeds one reading (True while pressed). Returns the press's
        duration in ms when it's time to report it, otherwise None."""
        if pressed != self.raw:
            self.raw = pressed
            self.raw_since = now_ms
        if pressed != self.down and now_ms - self.raw_since >= DEBOUNCE_MS:
            self.down = pressed
            if pressed:
                self.down_since = self.raw_since
                self.reported = False
            elif not self.reported:
                self.reported = True
                return self.raw_since - self.down_since
        # A hold needs the switch closed now, not just a press still being
        # debounced: a 2990 ms press must never become a 3000 ms one (ISC-38).
        if pressed and self.down and not self.reported and now_ms - self.down_since >= HOLD_MS:
            self.reported = True
            return now_ms - self.down_since
        return None


# --- Lights and buzzer -------------------------------------------------------

def light_level(mode, t_ms):
    """How bright a button light is at time t_ms, from 0 to 1."""
    if mode == "steady":
        return 1.0
    if mode == "dim":
        return DIM_LEVEL
    if mode == "pulse":
        return 0.1 + 0.9 * (0.5 - 0.5 * math.cos(2 * math.pi * (t_ms % PULSE_MS) / PULSE_MS))
    if mode == "blink":
        return 1.0 if t_ms % BLINK_MS < BLINK_MS // 2 else 0.0
    return 0.0


def led_duty(mode, t_ms, brightness):
    """The PWM duty (0 to 65535) for a button light, dimmed by brightness."""
    return int(65535 * (light_level(mode, t_ms) * brightness) ** GAMMA + 0.5)


def buzzer_on(segments, elapsed_ms):
    """Whether a rhythm sounds elapsed_ms after it started: True in an on
    segment, False in a gap, None once it has finished. segments are ms on,
    off, on and so on."""
    end = 0
    for i, ms in enumerate(segments):
        end += ms
        if elapsed_ms < end:
            return i % 2 == 0
    return None


# --- The protocol ------------------------------------------------------------

class LineReader:
    """Splits the bytes from the Pi into lines, dropping any line longer than
    MAX_LINE."""

    def __init__(self):
        self.buffer = b""
        self.skipping = False    # inside a line that grew too long

    def feed(self, data):
        self.buffer += data
        lines = []
        while True:
            i = self.buffer.find(b"\n")
            if i < 0:
                break
            line, self.buffer = self.buffer[:i], self.buffer[i + 1:]
            if self.skipping:
                self.skipping = False
            else:
                lines.append(line)
        if len(self.buffer) > MAX_LINE:
            self.buffer = b""
            self.skipping = True
        return lines


def _check(ok, what):
    if not ok:
        raise ValueError("bad " + what)


def _is_int(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def _is_colour(c):
    return (type(c) is str and len(c) == 7 and c[0] == "#"
            and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]))


def _check_label(s):
    _check(type(s) is dict and type(s.get("text")) is str and _is_colour(s.get("colour")), "label")


def _check_text(s):
    _check_label(s)
    _check(_is_int(s.get("size"), SMALL, 160) and _is_int(s.get("y"), 0, HEIGHT)
           and s.get("align") in ("left", "right", "center"), "text")


def parse_command(line):
    """A message from the Pi, checked so that drawing or playing it can't
    fail. Raises ValueError for anything else: noise, a partial line, or a
    message this firmware doesn't know."""
    msg = json.loads(line)
    _check(type(msg) is dict, "message")
    kind = msg.get("type")
    if kind == "screen":
        _check(type(msg.get("corners")) is dict and type(msg.get("texts")) is list, "screen")
        for name in msg["corners"]:
            _check(name in BUTTON_NAMES, "corner")
            _check_label(msg["corners"][name])
        for text in msg["texts"]:
            _check_text(text)
    elif kind == "lights":
        for name in BUTTON_NAMES:
            _check(msg.get(name) in LIGHT_MODES, "light")
    elif kind == "buzz":
        ms = msg.get("ms")
        _check(type(ms) is list and 0 < len(ms) <= 16, "rhythm")
        for d in ms:
            _check(_is_int(d, 1, 5000), "rhythm")
    elif kind == "brightness":
        level = msg.get("level")
        _check(type(level) in (int, float) and 0 <= level <= 1, "brightness")
    else:
        raise ValueError("unknown message type")
    return msg


def _send(msg):
    return json.dumps(msg) + "\n"


def hello_line():
    return _send({"type": "hello", "firmware": VERSION})


def press_line(name, ms):
    return _send({"type": "press", "button": name, "ms": ms})


def error_line(message):
    return _send({"type": "error", "message": message[:200]})


def rgb(colour):
    v = int(colour[1:], 16)
    return v >> 16, (v >> 8) & 255, v & 255


# --- Layout ------------------------------------------------------------------
#
# layout() turns a screen message into draw operations:
#   ("text", x, baseline, text, size, colour)
#   ("tri", (x1, y1, x2, y2, x3, y3), colour)
# measure(text, size) gives a text's width in px; on the Pico it's the font's
# own measurement.

ARROW_W = 12      # px
ARROW_H = 18
ARROW_EDGE = 2    # px from the screen's edge to the arrow's tip
LABEL_X = 18      # px from the screen's edge to a label's text


def fit(text, size, width, measure):
    """(text, size) to draw so it's no wider than width: smaller, down to
    SMALL, and then without its last words."""
    w = measure(text, size)
    if w > width:
        size = max(SMALL, size * width // w)
        while size > SMALL and measure(text, size) > width:
            size -= 1
        while " " in text and measure(text, size) > width:
            text = text[:text.rindex(" ")].rstrip(" -/")
    return text, size


def _corner(ops, label, place, measure):
    """A button's label, with an arrow pointing out at the button."""
    vertical, side = place.split(" ")
    baseline = TOP if vertical == "top" else BOTTOM
    middle = baseline - int(SMALL * CAP / 2 + 0.5)
    if side == "left":
        tip, base, x = ARROW_EDGE, ARROW_EDGE + ARROW_W, LABEL_X
    else:
        tip, base = WIDTH - ARROW_EDGE, WIDTH - ARROW_EDGE - ARROW_W
        x = WIDTH - LABEL_X - measure(label["text"], SMALL)
    ops.append(("tri", (tip, middle, base, middle - ARROW_H // 2, base, middle + ARROW_H // 2), label["colour"]))
    ops.append(("text", x, baseline, label["text"], SMALL, label["colour"]))


def layout(screen, measure):
    """The draw operations for a screen message."""
    ops = []
    for name, _, _, place in BUTTONS:
        if name in screen["corners"]:
            _corner(ops, screen["corners"][name], place, measure)
    for s in screen["texts"]:
        text, size = fit(s["text"], s["size"], WIDTH - 2 * MARGIN, measure)
        x = MARGIN
        if s["align"] != "left":
            x = WIDTH - MARGIN - measure(text, size)
            if s["align"] == "center":
                x = (x + MARGIN) // 2
        ops.append(("text", x, s["y"], text, size, s["colour"]))
    return ops


# --- Screens the head unit draws on its own ----------------------------------

def _text(text, y, size=SMALL, colour="#FFFFFF"):
    return {"text": text, "y": y, "size": size, "colour": colour, "align": "left"}


def _screen(*texts):
    return {"type": "screen", "corners": {}, "texts": list(texts)}


# Until the Pi first speaks.
BOOT_SCREEN = _screen(_text("Repeater Scout", 105, 46), _text("Starting", 160, 46, "#BDBDBD"))

# The five buzzer rhythms, for headunit/buzzer_test.py: name, rhythm, meaning,
# ms on, off, on... A test keeps them equal to scout/headunit.py's RHYTHMS,
# which is what the Pi sends during a drive.
BENCH = (
    ("ahead", "Two short", "Repeater ahead", (120, 100, 120)),
    ("tuned", "One short", "Tuned", (120,)),
    ("not_yet", "One long", "Not yet", (600,)),
    ("look", "Four quick", "Look at the screen", (80, 80, 80, 80, 80, 80, 80)),
    ("shutdown", "Long, short, long", "Shutting down", (400, 150, 120, 150, 400)),
)


def bench_screen(i, plays):
    """The buzzer test's screen for rhythm i."""
    _, rhythm, meaning, _ = BENCH[i]
    return _screen(_text(rhythm, 60, 46, "#FFB000"), _text(meaning, 115, 46),
                   _text("Plays " + str(plays) + " times", 180, colour="#BDBDBD"),
                   _text(str(i + 1) + " of " + str(len(BENCH)), BOTTOM, colour="#BDBDBD"))
