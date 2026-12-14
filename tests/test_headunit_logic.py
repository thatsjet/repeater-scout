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


def measure(text, size, bold):
    """A stand-in for the font: Atkinson Hyperlegible's characters average
    about 0.55 em, a little wider in bold."""
    return int(len(text) * size * (0.6 if bold else 0.55))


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


def span(**changes):
    s = {"text": "Hi", "size": 12, "colour": "#FFFFFF", "bold": True, "gap": 8, "x": None}
    s.update(changes)
    return s


def screen_with(spans):
    return '{"type":"screen","status":[],"corners":{},"note":null,"body":[{"gap":0,"spans":%s}]}' % (
        json.dumps(spans))


class ParseCommandTest(unittest.TestCase):
    def test_accepts_each_kind_of_message(self):
        self.assertEqual(logic.parse_command(b'{"type":"brightness","level":0.45}\r')["level"], 0.45)
        self.assertEqual(logic.parse_command(b'{"type":"buzz","name":"ahead","ms":[120,100,120]}')["ms"],
                         [120, 100, 120])
        lights = b'{"type":"lights","accept":"pulse","skip":"steady","quiet":"off","power":"dim"}'
        self.assertEqual(logic.parse_command(lights)["accept"], "pulse")
        self.assertEqual(logic.parse_command(json.dumps(logic.BOOT_SCREEN))["type"], "screen")
        utf8 = screen_with([span(text="AHEAD · 12 MI"), span(text="−")]).encode()
        self.assertEqual(logic.parse_command(utf8)["body"][0]["spans"][0]["text"], "AHEAD · 12 MI")

    def test_rejects_malformed_lines(self):
        bad = [
            b"", b"MicroPython v1.29.0 on 2026-08-31", b"[1, 2]", b'{"type":"dance"}', b'{"no":"type"}',
            b'{"type":"brightness","level":1.5}', b'{"type":"brightness","level":"high"}',
            b'{"type":"buzz","ms":[]}', b'{"type":"buzz","ms":[120,-5]}', b'{"type":"buzz","ms":[120,true]}',
            b'{"type":"buzz","ms":' + str([50] * 17).encode() + b'}',
            b'{"type":"lights","accept":"pulse","skip":"disco","quiet":"off","power":"dim"}',
            b'{"type":"lights","accept":"pulse"}',
            screen_with([]).encode(),
            screen_with([span(size=True)]).encode(),
            screen_with([span(colour="amber")]).encode(),
            screen_with([span(gap=None)]).encode(),
            screen_with([span(x=-3)]).encode(),
            b'{"type":"screen","status":[],"corners":{"horn":' + json.dumps(span()).encode()
            + b'},"body":[],"note":null}',
            b'{"type":"screen","status":[],"corners":{},"body":"text","note":null}',
        ]
        for line in bad:
            with self.assertRaises(ValueError):
                logic.parse_command(line)


class OutgoingTest(unittest.TestCase):
    def test_press_and_hello_lines(self):
        self.assertEqual(json.loads(logic.press_line("power", 3005)),
                         {"type": "press", "button": "power", "ms": 3005})
        self.assertEqual(json.loads(logic.hello_line()), {"type": "hello", "firmware": logic.VERSION})
        self.assertTrue(logic.press_line("skip", 1).endswith("\n"))


def texts(ops):
    return [op[3] for op in ops if op[0] == "text"]


def corner_screen(corners, status=(), note=None, body=None):
    return {"type": "screen", "status": list(status), "corners": corners,
            "body": body or [{"gap": 0, "spans": [span(text="Body", size=20)]}], "note": note}


class LayoutTest(unittest.TestCase):
    def test_corner_labels_sit_beside_their_buttons_with_arrows_pointing_out(self):
        screen = corner_screen({"accept": span(text="ACCEPT"), "skip": span(text="SKIP"),
                                "quiet": span(text="CANCEL"), "power": span(text="CANCEL")})
        ops = logic.layout(screen, measure)
        by_text = {}
        for op in ops:
            if op[0] == "text" and op[3] in ("ACCEPT", "SKIP"):
                by_text[op[3]] = op
        self.assertLess(by_text["ACCEPT"][2], logic.BAR)                 # top bar
        self.assertGreater(by_text["SKIP"][2], logic.HEIGHT - logic.BAR)  # bottom bar
        arrows = [op[1] for op in ops if op[0] == "tri"]
        self.assertEqual(len(arrows), 4)
        tips = sorted((a[0], a[1]) for a in arrows)
        self.assertEqual([x for x, _ in tips], [logic.MARGIN, logic.MARGIN,
                                                logic.WIDTH - logic.MARGIN, logic.WIDTH - logic.MARGIN])
        for op in ops:
            if op[0] == "text" and op[3] == "CANCEL":
                self.assertLessEqual(op[1] + measure("CANCEL", 12, True), logic.WIDTH - logic.MARGIN)

    def test_status_line_is_right_aligned_in_the_top_bar_unless_quiet_has_a_label(self):
        status = [span(text="GPS 2s", size=9), span(text="RADIO", size=9, gap=7)]
        ops = logic.layout(corner_screen({}, status=status), measure)
        last = [op for op in ops if op[0] == "text" and op[3] == "RADIO"][0]
        self.assertEqual(last[1] + measure("RADIO", 9, True), logic.WIDTH - logic.MARGIN)
        quiet = logic.layout(corner_screen({"quiet": span(text="CANCEL")}, status=status), measure)
        self.assertNotIn("RADIO", texts(quiet))

    def test_a_note_takes_the_first_free_bottom_corner(self):
        note = span(text="Dial it in by hand", size=11, bold=False)
        alone = [op for op in logic.layout(corner_screen({}, note=note), measure) if op[0] == "text"]
        self.assertEqual([op[1] for op in alone if op[3] == note["text"]], [logic.MARGIN])
        beside_skip = logic.layout(corner_screen({"skip": span(text="SKIP")}, note=note), measure)
        x = [op[1] for op in beside_skip if op[0] == "text" and op[3] == note["text"]][0]
        self.assertEqual(x + measure(note["text"], 11, False), logic.WIDTH - logic.MARGIN)

    def test_spans_share_a_baseline_and_honour_columns(self):
        body = [{"gap": 0, "spans": [span(text="147.250", size=60), span(text="+", size=40)]},
                {"gap": 5, "spans": [span(text="SDR", size=15), span(text="ready", size=15, x=148)]}]
        ops = [op for op in logic.layout(corner_screen({}, body=body), measure) if op[0] == "text"]
        freq, sign, label, value = ops
        self.assertEqual(freq[2], sign[2])
        self.assertEqual(sign[1], logic.MARGIN + measure("147.250", 60, True) + 8)
        self.assertEqual(value[1], logic.MARGIN + 148)
        self.assertEqual(label[2], value[2])

    def test_the_body_is_centred_between_the_bars(self):
        body = [{"gap": 0, "spans": [span(text="Shutting down", size=30)]}]
        ops = [op for op in logic.layout(corner_screen({}, body=body), measure) if op[0] == "text"]
        top = ops[0][2] - int(30 * logic.ASCENT + 0.5)
        self.assertEqual(top, logic.BAR + (logic.HEIGHT - 2 * logic.BAR - 30) // 2)

    def test_a_long_line_wraps_inside_the_margins(self):
        text = "once Sub has been quiet for 10 s and you haven't transmitted"
        body = [{"gap": 0, "spans": [span(text=text, size=13, bold=False)]}]
        ops = [op for op in logic.layout(corner_screen({}, body=body), measure) if op[0] == "text"]
        self.assertGreater(len(ops), 1)
        self.assertEqual(" ".join(op[3] for op in ops), text)
        for op in ops:
            self.assertLessEqual(op[1] + measure(op[3], 13, False), logic.WIDTH - logic.MARGIN)

    def test_the_check_mark_is_drawn_as_shapes(self):
        body = [{"gap": 0, "spans": [span(text="✓", size=15), span(text="ON SUB NOW", size=14, gap=6)]}]
        ops = logic.layout(corner_screen({}, body=body), measure)
        self.assertEqual(texts(ops), ["ON SUB NOW"])
        self.assertEqual(len([op for op in ops if op[0] == "tri"]), 4)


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
        screens = [logic.BOOT_SCREEN] + [logic.bench_screen(i, 3) for i in range(len(logic.BENCH))]
        for screen in screens:
            logic.parse_command(json.dumps(screen))
            self.assertLessEqual(logic.body_height(screen, measure), logic.HEIGHT - 2 * logic.BAR)
        self.assertIn("Repeater Scout", texts(logic.layout(logic.BOOT_SCREEN, measure)))
        self.assertIn("Look at the screen", texts(logic.layout(logic.bench_screen(3, 3), measure)))


if __name__ == "__main__":
    unittest.main()
