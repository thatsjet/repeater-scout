"""Repeater Scout head unit firmware for a Pico 2 W with a Pimoroni Display
Pack 2.0, four lit arcade buttons and a piezo buzzer. It draws the screens
the Pi sends over USB serial, lights the buttons, plays buzzer rhythms and
reports each button press. logic.py holds the logic; this file makes the
hardware calls. See docs/headunit.md.
"""

import sys
import time

from machine import PWM, Pin
from picographics import DISPLAY_PICO_DISPLAY_2, PEN_RGB565, PicoGraphics

import logic

FONT_REGULAR = "/AtkinsonHyperlegible-Regular.af"
FONT_BOLD = "/AtkinsonHyperlegible-Bold.af"
# The converter shrinks each font until its largest glyph fits 127 units, and
# PicoVector draws size/128 px per unit. These bring the em back to the size
# asked for: 128/127 x the font's largest bounding box coordinate (1290 and
# 1382) / its 1000 units per em.
REGULAR_SCALE = 1.3002
BOLD_SCALE = 1.3929
HELLO_EVERY_MS = 2000
ERROR_EVERY_MS = 1000   # report a failing loop at most this often
TICK_MS = 5
_ASCII = {"·": "-", "−": "-"}


def _exists(path):
    try:
        open(path).close()
        return True
    except OSError:
        return False


def _ascii(text):
    """The bitmap font has ASCII only."""
    return "".join(_ASCII.get(ch, ch) for ch in text if ch in _ASCII or ord(ch) < 128)


def _scale(size):
    return max(1, (size + 4) // 8)


class Panel:
    """The 320x240 screen. Text is drawn with PicoVector in Atkinson
    Hyperlegible when both font files are on the board and readable, and with
    PicoGraphics' bitmap font when they aren't."""

    def __init__(self):
        self.display = PicoGraphics(display=DISPLAY_PICO_DISPLAY_2, pen_type=PEN_RGB565)
        self.pens = {}
        self.vector = None
        self.font = None
        if _exists(FONT_REGULAR) and _exists(FONT_BOLD):
            from picovector import ANTIALIAS_BEST, PicoVector
            vector = PicoVector(self.display)
            vector.set_antialiasing(ANTIALIAS_BEST)
            vector.set_font_letter_spacing(100)   # percent; the defaults are 95 and 200
            vector.set_font_word_spacing(100)
            # set_font() returns False for a file it can't read. Any later
            # call, even another set_font(), can then hang the board, so the
            # first False ends PicoVector's use.
            if vector.set_font(FONT_REGULAR, 16) and vector.set_font(FONT_BOLD, 16):
                self.vector = vector
        if self.vector is None:
            self.display.set_font("bitmap8")

    def set_backlight(self, level):
        self.display.set_backlight(level)

    def draw(self, screen):
        d = self.display
        d.set_pen(self._pen("#000000"))
        d.clear()
        for op in logic.layout(screen, self.measure):
            if op[0] == "tri":
                d.set_pen(self._pen(op[2]))
                d.triangle(*op[1])
            else:
                _, x, baseline, text, size, colour, bold = op
                d.set_pen(self._pen(colour))
                self._text(text, x, baseline, size, bold)
        d.update()

    def measure(self, text, size, bold):
        if self.vector:
            self._font(size, bold)
            return int(self.vector.measure_text(text)[2])
        return self.display.measure_text(_ascii(text), _scale(size))

    def _text(self, text, x, baseline, size, bold):
        if self.vector:
            self._font(size, bold)
            self.vector.text(text, x, baseline)
        else:
            scale = _scale(size)
            self.display.text(_ascii(text), x, baseline - 7 * scale, 1000, scale)

    def _font(self, size, bold):
        path = FONT_BOLD if bold else FONT_REGULAR
        size = round(size * (BOLD_SCALE if bold else REGULAR_SCALE))
        if path != self.font:
            self.vector.set_font(path, size)
            self.font = path
        else:
            self.vector.set_font_size(size)

    def _pen(self, colour):
        if colour not in self.pens:
            self.pens[colour] = self.display.create_pen(*logic.rgb(colour))
        return self.pens[colour]


class Lights:
    """The four button LEDs. Their PWM frequency is never set: GP21 shares a
    PWM slice with the backlight, and setting it would change the
    backlight's."""

    def __init__(self):
        self.pwms = [PWM(Pin(led)) for _, _, led, _ in logic.BUTTONS]

    def show(self, modes, t_ms, brightness):
        for pwm, mode in zip(self.pwms, modes):
            pwm.duty_u16(logic.led_duty(mode, t_ms, brightness))


class Buzzer:
    """GP27 through the transistor: switched for an active buzzer, a PWM tone
    for a passive one (logic.BUZZER_TONE_HZ)."""

    def __init__(self):
        if logic.BUZZER_TONE_HZ:
            self.pin = None
            self.pwm = PWM(Pin(logic.BUZZER_PIN), freq=logic.BUZZER_TONE_HZ, duty_u16=0)
        else:
            self.pin = Pin(logic.BUZZER_PIN, Pin.OUT, value=0)

    def set(self, on):
        if self.pin is not None:
            self.pin.value(1 if on else 0)
        else:
            self.pwm.duty_u16(32768 if on else 0)


class HeadUnit:
    """What the Pi last asked for (lights, brightness, a rhythm and a screen
    waiting to be drawn), and the buttons' trackers."""

    def __init__(self, panel, lights, buzzer, switches, write):
        self.panel = panel
        self.lights = lights
        self.buzzer = buzzer
        self.switches = switches
        self.write = write
        self.trackers = [logic.ButtonTracker() for _ in switches]
        self.reader = logic.LineReader()
        self.modes = ["off"] * len(switches)
        self.brightness = 1.0
        self.rhythm = None          # (ms on, off, on..., when it started)
        self.pending = logic.BOOT_SCREEN
        self.heard_from_pi = False
        self.last_hello = None

    def receive(self, data, now):
        for line in self.reader.feed(data):
            try:
                msg = logic.parse_command(line)
            except ValueError:
                continue   # noise or a partial line; the Pi resends its state
            self.heard_from_pi = True
            kind = msg["type"]
            if kind == "screen":
                self.pending = msg
            elif kind == "lights":
                self.modes = [msg[name] for name in logic.BUTTON_NAMES]
            elif kind == "buzz":
                self.rhythm = (msg["ms"], now)
            else:
                self.brightness = msg["level"]
                self.panel.set_backlight(self.brightness)

    def tick(self, now):
        for name, switch, tracker in zip(logic.BUTTON_NAMES, self.switches, self.trackers):
            ms = tracker.update(switch.value() == 0, now)
            if ms is not None:
                self.write(logic.press_line(name, ms))
        on = None
        if self.rhythm is not None:
            on = logic.buzzer_on(self.rhythm[0], now - self.rhythm[1])
            if on is None:
                self.rhythm = None
        self.buzzer.set(bool(on))
        # Drawing takes long enough to stretch a beep, so a new screen waits
        # for the rhythm to end.
        if self.pending is not None and self.rhythm is None:
            screen, self.pending = self.pending, None
            self.panel.draw(screen)
        self.lights.show(self.modes, now, self.brightness)
        if not self.heard_from_pi and (self.last_hello is None or now - self.last_hello >= HELLO_EVERY_MS):
            self.write(logic.hello_line())
            self.last_hello = now


class Clock:
    """Milliseconds since start, without ticks_ms()'s wraparound."""

    def __init__(self):
        self.last = time.ticks_ms()
        self.now = 0

    def ms(self):
        t = time.ticks_ms()
        self.now += time.ticks_diff(t, self.last)
        self.last = t
        return self.now


def _read(poll):
    data = b""
    while len(data) < 4096 and poll.poll(0):
        data += sys.stdin.buffer.read(1)
    return data


def _write(line):
    sys.stdout.write(line)


def run():
    import select

    for pin in logic.RGB_LED_PINS:
        Pin(pin, Pin.OUT, value=1)
    switches = [Pin(gpio, Pin.IN, Pin.PULL_UP) for _, gpio, _, _ in logic.BUTTONS]
    unit = HeadUnit(Panel(), Lights(), Buzzer(), switches, _write)
    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    clock = Clock()
    last_error = -ERROR_EVERY_MS
    while True:
        now = clock.ms()
        try:
            unit.receive(_read(poll), now)
            unit.tick(now)
        except Exception as e:   # keep reading the buttons whatever one message did
            if now - last_error >= ERROR_EVERY_MS:
                _write(logic.error_line(repr(e)))
                last_error = now
        time.sleep_ms(TICK_MS)


if __name__ == "__main__":
    run()
