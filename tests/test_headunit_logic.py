"""Tests for headunit/logic.py, the firmware's hardware-free half: press
timing (ISC-37, ISC-38), light waveforms, buzzer sequencing, the protocol's
checks, the screen layout and the pin plan. Written so MicroPython can run
them too: no pathlib, dataclasses or subTest."""

import json
import sys
import unittest

_HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
sys.path.insert(0, _HERE + "/../headunit")

import logic  # noqa: E402


def measure(text, size):
    """A stand-in for the font: Atkinson Hyperlegible Bold's characters
    average about 0.6 em."""
    return int(len(text) * size * 0.6)


def run_button(readings, step=5):
    """Feeds (pressed, for_ms) readings to a tracker every `step` ms; returns
    [(when, reported ms)]."""
    tracker = logic.ButtonTracker()
    t = 0
    reports = []
    for pressed, duration in readings:
        end = t + duration
        while t < end:
            ms = tracker.update(pressed, t)
            if ms is not None:
                reports.append((t, ms))
            t += step
    return reports


class ButtonTrackerTest(unittest.TestCase):
    def test_a_press_is_reported_once_at_release_with_its_duration(self):
        reports = run_button([(False, 100), (True, 180), (False, 200)])
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0][1], 180)
        self.assertGreaterEqual(reports[0][0], 280)   # after the release

    def test_contact_bounce_makes_one_press(self):
        bouncy = [(True, 5), (False, 5), (True, 5), (False, 5), (True, 300), (False, 5), (True, 5), (False, 200)]
        reports = run_button([(False, 50)] + bouncy)
        self.assertEqual(len(reports), 1)
        self.assertTrue(300 <= reports[0][1] <= 320, reports)

    def test_a_glitch_shorter_than_the_debounce_is_no_press(self):
        self.assertEqual(run_button([(False, 50), (True, 10), (False, 200)]), [])

    def test_a_hold_is_reported_at_3_s_while_still_down_and_not_again_at_release(self):
        reports = run_button([(False, 50), (True, 5000), (False, 200)])
        self.assertEqual(len(reports), 1)
        when, ms = reports[0]
        self.assertGreaterEqual(ms, logic.HOLD_MS)
        self.assertLess(when, 50 + 5000)   # before the release

    def test_a_press_just_under_3_s_reports_under_3_s_even_while_its_release_debounces(self):
        for held, step in ((2990, 5), (2985, 1), (2999, 1)):
            reports = run_button([(False, 50), (True, held), (False, 200)], step)
            self.assertEqual([ms for _, ms in reports], [held])

    def test_two_presses_make_two_reports(self):
        reports = run_button([(False, 50), (True, 100), (False, 100), (True, 150), (False, 100)])
        self.assertEqual([ms for _, ms in reports], [100, 150])


class LightsTest(unittest.TestCase):
    def test_off_steady_and_dim(self):
        self.assertEqual(logic.led_duty("off", 123, 1.0), 0)
        self.assertEqual(logic.led_duty("steady", 123, 1.0), 65535)
        dim = logic.led_duty("dim", 123, 1.0)
        self.assertTrue(0 < dim < 65535 // 10, dim)

    def test_pulse_breathes_between_low_and_full(self):
        levels = [logic.light_level("pulse", t) for t in range(0, logic.PULSE_MS, 10)]
        self.assertAlmostEqual(min(levels), 0.1, places=2)
        self.assertAlmostEqual(max(levels), 1.0, places=2)
        self.assertAlmostEqual(logic.light_level("pulse", 250), logic.light_level("pulse", 250 + logic.PULSE_MS))

    def test_blink_is_on_for_the_first_half_second_and_off_for_the_next(self):
        self.assertEqual(logic.light_level("blink", 0), 1.0)
        self.assertEqual(logic.light_level("blink", 499), 1.0)
        self.assertEqual(logic.light_level("blink", 500), 0.0)
        self.assertEqual(logic.light_level("blink", 999), 0.0)
        self.assertEqual(logic.light_level("blink", 1000), 1.0)

    def test_night_brightness_dims_every_light(self):
        for mode in ("steady", "dim", "pulse", "blink"):
            self.assertLess(logic.led_duty(mode, 0, 0.45), logic.led_duty(mode, 0, 1.0))


class BuzzerTest(unittest.TestCase):
    def test_two_short(self):
        on = [logic.buzzer_on((120, 100, 120), t) for t in (0, 119, 120, 219, 220, 339, 340)]
        self.assertEqual(on, [True, True, False, False, True, True, None])

    def test_one_long(self):
        self.assertTrue(logic.buzzer_on((600,), 599))
        self.assertIsNone(logic.buzzer_on((600,), 600))


class LineReaderTest(unittest.TestCase):
    def test_lines_arrive_whole_however_the_bytes_are_split(self):
        reader = logic.LineReader()
        self.assertEqual(reader.feed(b'{"type":'), [])
        self.assertEqual(reader.feed(b'"x"}\n{"a"'), [b'{"type":"x"}'])
        self.assertEqual(reader.feed(b':1}\r\n'), [b'{"a":1}\r'])

    def test_an_overlong_line_is_dropped_and_the_next_one_kept(self):
        reader = logic.LineReader()
        self.assertEqual(reader.feed(b"x" * (logic.MAX_LINE + 1)), [])
        self.assertEqual(reader.feed(b"tail of the long line\n"), [])
        self.assertEqual(reader.feed(b"next\n"), [b"next"])


def text(words="Hi", **changes):
    s = {"text": words, "y": 100, "size": 46, "colour": "#FFFFFF", "align": "left"}
    s.update(changes)
    return s


def screen_with(*texts, **corners):
    return {"type": "screen", "corners": corners, "texts": list(texts)}


def line(screen):
    return json.dumps(screen).encode()


class ParseCommandTest(unittest.TestCase):
    def test_accepts_each_kind_of_message(self):
        self.assertEqual(logic.parse_command(b'{"type":"brightness","level":0.45}\r')["level"], 0.45)
        self.assertEqual(logic.parse_command(b'{"type":"buzz","name":"ahead","ms":[120,100,120]}')["ms"],
                         [120, 100, 120])
        lights = b'{"type":"lights","accept":"pulse","skip":"steady","quiet":"off","power":"dim"}'
        self.assertEqual(logic.parse_command(lights)["accept"], "pulse")
        self.assertEqual(logic.parse_command(json.dumps(logic.BOOT_SCREEN))["type"], "screen")
        utf8 = '{"type":"screen","corners":{},"texts":[{"text":"146.840 −","y":148,"size":46,' \
               '"colour":"#FFFFFF","align":"left"}]}'
        self.assertEqual(logic.parse_command(utf8.encode())["texts"][0]["text"], "146.840 −")

    def test_rejects_malformed_lines(self):
        bad = [
            b"", b"MicroPython v1.29.0 on 2026-08-31", b"[1, 2]", b'{"type":"dance"}', b'{"no":"type"}',
            b'{"type":"brightness","level":1.5}', b'{"type":"brightness","level":"high"}',
            b'{"type":"buzz","ms":[]}', b'{"type":"buzz","ms":[120,-5]}', b'{"type":"buzz","ms":[120,true]}',
            b'{"type":"buzz","ms":' + str([50] * 17).encode() + b'}',
            b'{"type":"lights","accept":"pulse","skip":"disco","quiet":"off","power":"dim"}',
            b'{"type":"lights","accept":"pulse"}',
            line(screen_with(text(size=True))),
            line(screen_with(text(size=logic.SMALL - 1))),   # too small to read (ISC-80)
            line(screen_with(text(colour="amber"))),
            line(screen_with(text(y=None))),
            line(screen_with(text(y=-3))),
            line(screen_with(text(align="middle"))),
            line(screen_with(horn={"text": "HONK", "colour": "#FFFFFF"})),
            line(screen_with(skip={"text": "SKIP"})),
            b'{"type":"screen","corners":{},"texts":"words"}',
            b'{"type":"screen","corners":{}}',
        ]
        for message in bad:
            with self.assertRaises(ValueError):
                logic.parse_command(message)


class OutgoingTest(unittest.TestCase):
    def test_press_and_hello_lines(self):
        self.assertEqual(json.loads(logic.press_line("power", 3005)),
                         {"type": "press", "button": "power", "ms": 3005})
        self.assertEqual(json.loads(logic.hello_line()), {"type": "hello", "firmware": logic.VERSION})
        self.assertTrue(logic.press_line("skip", 1).endswith("\n"))


def texts(ops):
    return [op[3] for op in ops if op[0] == "text"]


class LayoutTest(unittest.TestCase):
    def test_corner_labels_sit_beside_their_buttons_with_arrows_pointing_out(self):
        def label(words):
            return {"text": words, "colour": "#FFB000"}
        ops = logic.layout(screen_with(accept=label("ACCEPT"), skip=label("SKIP"), quiet=label("QUIET"),
                                       power=label("POWER")), measure)
        at = {}
        for op in ops:
            if op[0] == "text":
                at[op[3]] = op
        self.assertEqual((at["ACCEPT"][2], at["SKIP"][2]), (logic.TOP, logic.BOTTOM))
        self.assertEqual((at["QUIET"][2], at["POWER"][2]), (logic.TOP, logic.BOTTOM))
        self.assertLess(at["ACCEPT"][1], logic.WIDTH // 4)
        self.assertGreater(at["QUIET"][1], logic.WIDTH // 2)
        arrows = [op[1] for op in ops if op[0] == "tri"]
        self.assertEqual(sorted(a[0] for a in arrows), [2, 2, logic.WIDTH - 2, logic.WIDTH - 2])
        for a in arrows:   # the arrow is between the text and the screen's edge
            if a[0] == 2:
                self.assertLess(a[2], at["SKIP"][1])
            else:
                self.assertGreater(a[2], at["POWER"][1] + measure("POWER", logic.SMALL))

    def test_lines_align_left_right_and_center(self):
        ops = logic.layout(screen_with(text("left"), text("right", align="right"), text("mid", align="center")), measure)
        left, right, mid = [op[1] for op in ops]
        self.assertEqual(left, logic.MARGIN)
        self.assertEqual(right + measure("right", 46), logic.WIDTH - logic.MARGIN)
        self.assertTrue(abs(2 * mid + measure("mid", 46) - logic.WIDTH) <= 1)

    def test_a_wide_line_shrinks_only_as_far_as_it_must(self):
        words, size = logic.fit("Merlin or Hugo", 46, 304, measure)
        self.assertEqual(words, "Merlin or Hugo")
        self.assertTrue(logic.SMALL < size < 46)
        self.assertTrue(measure(words, size) <= 304 < measure(words, size + 1))
        self.assertEqual(logic.fit("Bend", 46, 304, measure), ("Bend", 46))

    def test_a_line_too_wide_at_the_smallest_size_loses_whole_words(self):
        self.assertEqual(logic.fit("Rocky Gate / Country Club", 46, 304, measure), ("Rocky Gate", logic.SMALL))


class PinPlanTest(unittest.TestCase):
    def test_every_pwm_output_has_a_channel_of_its_own(self):
        pwm_pins = [led for _, _, led, _ in logic.BUTTONS] + [logic.BACKLIGHT_PIN, logic.BUZZER_PIN]
        channels = [logic.pwm_channel(p) for p in pwm_pins]
        self.assertEqual(len(set(channels)), len(channels), channels)
        self.assertEqual(logic.pwm_channel(27), (5, "B"))
        self.assertEqual(logic.pwm_channel(11), (5, "B"))

    def test_no_pin_is_used_twice_or_taken_by_the_display_pack_or_the_wireless_chip(self):
        taken = {6, 7, 8, 12, 13, 14, 15, 16, 17, 18, 19, 20, 23, 24, 25, 29}
        ours = [sw for _, sw, _, _ in logic.BUTTONS] + [led for _, _, led, _ in logic.BUTTONS] + [logic.BUZZER_PIN]
        self.assertEqual(len(set(ours)), len(ours))
        self.assertEqual(set(ours) & taken, set())

    def test_each_corner_has_one_button(self):
        self.assertEqual(sorted(b[3] for b in logic.BUTTONS),
                         ["bottom left", "bottom right", "top left", "top right"])


class LocalScreensTest(unittest.TestCase):
    def test_boot_and_bench_screens_are_valid_messages_that_fit(self):
        for screen in [logic.BOOT_SCREEN] + [logic.bench_screen(i, 3) for i in range(len(logic.BENCH))]:
            logic.parse_command(json.dumps(screen))
            for _, x, _, words, size, _ in logic.layout(screen, measure):
                self.assertTrue(x + measure(words, size) <= logic.WIDTH - logic.MARGIN)
        self.assertEqual(texts(logic.layout(logic.BOOT_SCREEN, measure)), ["Repeater Scout", "Starting"])
        self.assertIn("5 of 5", texts(logic.layout(logic.bench_screen(4, 3), measure)))


if __name__ == "__main__":
    unittest.main()
