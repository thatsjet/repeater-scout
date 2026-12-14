"""The head unit's logic with no hardware in it, so it runs and is tested
under CPython as well as MicroPython: the pin plan, debouncing and press
timing, button light waveforms, buzzer sequencing, the protocol's checks and
the screen layout. main.py makes the hardware calls.

Plain Python that MicroPython also runs: no dataclasses, enums or typing.
"""

import json
import math

VERSION = "0.1.0"

WIDTH = 320
HEIGHT = 240
MARGIN = 12       # px, left and right
BAR = 30          # px, the top and bottom bars that hold the corner labels
ASCENT = 0.8      # a line's baseline sits this far down its height
CAP = 0.7         # capital letters' height, as a fraction of the font size

HOLD_MS = 3000    # a press still down this long is reported then; scout/headunit.py acts on it (ISC-37)
DEBOUNCE_MS = 20
MAX_LINE = 8192   # bytes; a screen message is about 2 KB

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


def _check_span(s):
    _check(type(s) is dict and type(s.get("text")) is str and _is_int(s.get("size"), 4, 160)
           and _is_colour(s.get("colour")) and type(s.get("bold")) is bool
           and _is_int(s.get("gap"), 0, WIDTH) and (s.get("x") is None or _is_int(s.get("x"), 0, WIDTH)),
           "span")


def parse_command(line):
    """A message from the Pi, checked so that drawing or playing it can't
    fail. Raises ValueError for anything else: noise, a partial line, or a
    message this firmware doesn't know."""
    msg = json.loads(line)
    _check(type(msg) is dict, "message")
    kind = msg.get("type")
    if kind == "screen":
        _check(type(msg.get("status")) is list and type(msg.get("corners")) is dict
               and type(msg.get("body")) is list, "screen")
        for span in msg["status"]:
            _check_span(span)
        for name in msg["corners"]:
            _check(name in BUTTON_NAMES, "corner")
            _check_span(msg["corners"][name])
        for line_ in msg["body"]:
            _check(type(line_) is dict and _is_int(line_.get("gap"), 0, HEIGHT)
                   and type(line_.get("spans")) is list and len(line_["spans"]) > 0, "line")
            for span in line_["spans"]:
                _check_span(span)
        if msg.get("note") is not None:
            _check_span(msg["note"])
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
#   ("text", x, baseline, text, size, colour, bold)
#   ("tri", (x1, y1, x2, y2, x3, y3), colour)
# measure(text, size, bold) gives a text's width in px; on the Pico it's the
# font's own measurement.

ICONS = ("✓",)   # drawn as shapes, since the font may not have them


def _width(span, measure):
    if span["text"] in ICONS:
        return span["size"]
    return measure(span["text"], span["size"], span["bold"])


def _emit(ops, span, x, baseline):
    if span["text"] == "✓":
        _check_mark(ops, x, baseline, span["size"], span["colour"])
    else:
        ops.append(("text", x, baseline, span["text"], span["size"], span["colour"], span["bold"]))


def _stroke(ops, a, b, half, colour):
    """A thick line from a to b, as two triangles."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.sqrt(dx * dx + dy * dy)
    nx, ny = -dy / length * half, dx / length * half
    p1 = (int(a[0] + nx), int(a[1] + ny))
    p2 = (int(b[0] + nx), int(b[1] + ny))
    p3 = (int(b[0] - nx), int(b[1] - ny))
    p4 = (int(a[0] - nx), int(a[1] - ny))
    ops.append(("tri", p1 + p2 + p3, colour))
    ops.append(("tri", p1 + p3 + p4, colour))


def _check_mark(ops, x, baseline, size, colour):
    """The pack's check: M5 16 L12 23 L25 8 in a 30-unit box, stroke 4."""
    k = size / 30
    top = baseline - size * 0.85

    def at(px, py):
        return (x + px * k, top + py * k)

    half = max(1.0, 2 * k)
    _stroke(ops, at(5, 16), at(12, 23), half, colour)
    _stroke(ops, at(12, 23), at(25, 8), half, colour)


def _corner(ops, span, side, middle, measure):
    """A corner label with an arrow pointing out at its button."""
    size = span["size"]
    aw, ah = size * 6 // 10, size * 8 // 10
    baseline = middle + int(size * CAP / 2 + 0.5)
    if side == "left":
        ax = MARGIN
        ops.append(("tri", (ax, middle, ax + aw, middle - ah // 2, ax + aw, middle + ah // 2), span["colour"]))
        x = ax + aw + size // 3
    else:
        ax = WIDTH - MARGIN
        ops.append(("tri", (ax, middle, ax - aw, middle - ah // 2, ax - aw, middle + ah // 2), span["colour"]))
        x = ax - aw - size // 3 - measure(span["text"], size, span["bold"])
    ops.append(("text", x, baseline, span["text"], size, span["colour"], span["bold"]))


def _run(ops, spans, x, middle, measure):
    """Spans in a row from x, centred on the bar's middle."""
    size = max(s["size"] for s in spans)
    baseline = middle + int(size * CAP / 2 + 0.5)
    for i, s in enumerate(spans):
        if i:
            x += s["gap"]
        _emit(ops, s, x, baseline)
        x += _width(s, measure)


def _run_width(spans, measure):
    return sum(_width(s, measure) for s in spans) + sum(s["gap"] for s in spans[1:])


def _wrap(text, size, bold, width, measure):
    lines = []
    current = ""
    for word in text.split(" "):
        trial = word if not current else current + " " + word
        if current and measure(trial, size, bold) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    lines.append(current)
    return lines


def _rows(body, measure):
    """Each body line as rows of (gap above, height, [(x, span)]); a line of
    one span wraps onto as many rows as it needs."""
    rows = []
    for line in body:
        spans = line["spans"]
        if len(spans) == 1 and spans[0].get("x") is None and spans[0]["text"] not in ICONS:
            s = spans[0]
            pieces = _wrap(s["text"], s["size"], s["bold"], WIDTH - 2 * MARGIN, measure)
            for i, text in enumerate(pieces):
                piece = dict(s)
                piece["text"] = text
                rows.append((line["gap"] if i == 0 else s["size"] // 6, s["size"], [(MARGIN, piece)]))
            continue
        placed = []
        x = MARGIN
        for i, s in enumerate(spans):
            if s.get("x") is not None:
                x = MARGIN + s["x"]
            elif i:
                x += s["gap"]
            placed.append((x, s))
            x += _width(s, measure)
        rows.append((line["gap"], max(s["size"] for s in spans), placed))
    return rows


def body_height(screen, measure):
    rows = _rows(screen["body"], measure)
    return sum(gap + height for gap, height, _ in rows) - (rows[0][0] if rows else 0)


def layout(screen, measure):
    """The draw operations for a screen message. Accept and Quiet label the
    top corners, Skip and Power the bottom ones. The status line takes the top
    right when Quiet's corner is blank, and the note takes the first free
    bottom corner."""
    ops = []
    corner = {}
    for name, _, _, place in BUTTONS:
        if name in screen["corners"]:
            corner[place] = screen["corners"][name]

    top, bottom = BAR // 2, HEIGHT - BAR // 2
    if "top left" in corner:
        _corner(ops, corner["top left"], "left", top, measure)
    if "top right" in corner:
        _corner(ops, corner["top right"], "right", top, measure)
    elif screen["status"]:
        _run(ops, screen["status"], WIDTH - MARGIN - _run_width(screen["status"], measure), top, measure)
    if "bottom left" in corner:
        _corner(ops, corner["bottom left"], "left", bottom, measure)
    if "bottom right" in corner:
        _corner(ops, corner["bottom right"], "right", bottom, measure)
    note = screen.get("note")
    if note and "bottom left" not in corner:
        _run(ops, [note], MARGIN, bottom, measure)
    elif note and "bottom right" not in corner:
        _run(ops, [note], WIDTH - MARGIN - _width(note, measure), bottom, measure)

    rows = _rows(screen["body"], measure)
    y = BAR + (HEIGHT - 2 * BAR - body_height(screen, measure)) // 2
    for i, (gap, height, placed) in enumerate(rows):
        if i:
            y += gap
        baseline = y + int(height * ASCENT + 0.5)
        for x, s in placed:
            _emit(ops, s, x, baseline)
        y += height
    return ops


# --- Screens the head unit draws on its own ----------------------------------

def span(text, size, colour="#FFFFFF", bold=True, gap=8, x=None):
    return {"text": text, "size": size, "colour": colour, "bold": bold, "gap": gap, "x": x}


def screen(body, status=(), note=None):
    """A screen message with no corner labels; body is [(gap, [span, ...])]."""
    return {"type": "screen", "status": list(status), "corners": {},
            "body": [{"gap": gap, "spans": spans} for gap, spans in body], "note": note}


# Until the Pi first speaks: the starting screen's title.
BOOT_SCREEN = screen([(0, [span("Repeater Scout", 22)])], status=[span("STARTING", 9, "#8F8F8F")])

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
    _, rhythm, meaning, segments = BENCH[i]
    return screen(
        [(0, [span(rhythm.upper(), 14, "#FFB000")]),
         (6, [span(meaning, 26)]),
         (6, [span(" ".join(str(ms) for ms in segments) + " ms", 15, "#BDBDBD", bold=False)])],
        status=[span("BUZZER TEST " + str(i + 1) + " OF " + str(len(BENCH)), 9, "#8F8F8F")],
        note=span("Plays " + str(plays) + " times, then the next", 11, "#BDBDBD", bold=False))
