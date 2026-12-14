"""Tests for scout/headunit.py against the approved G1 design pack (ISC-27,
ISC-35, ISC-36, ISC-41, ISC-47, ISC-55, ISC-70, ISC-71), the Power hold rule
(ISC-37, ISC-38), and the protocol between the Pi and the firmware's
checks. Every repeater here is made up."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "headunit"))

import logic  # noqa: E402
from scout import headunit as hu  # noqa: E402
from scout.headunit import (AMBER, GREY, RED, SOFT, WHITE, Action, Button, Buzz, HeadUnitError,  # noqa: E402
                            Hello, Light, Press, ProtocolError)
from scout.state import Health, Link, Mode, Phase, ScoutState, Sdr, Target  # noqa: E402

MILE = 1609.344


def target(name, out_mhz, in_mhz, miles, tone="136.5", mode="FM", heard=2, trips=2, **kw):
    return Target(listing_id=hash(name) % 1000, output_hz=round(out_mhz * 1e6), input_hz=round(in_mhz * 1e6),
                  mode=mode, tone=tone, tone_confirmed=kw.pop("tone_confirmed", tone is not None), name=name,
                  callsign=kw.pop("callsign", "KX0ABC"), dv_rpt1=kw.pop("dv_rpt1", None), lat=42.4, lon=-123.3,
                  distance_m=None if miles is None else miles * MILE, heard_trips=heard, trips=trips,
                  last_heard="2026-11-29", **kw)


GRANTS_PASS = target("Grants Pass", 147.250, 147.850, 12)
WOLF_CREEK = target("Wolf Creek", 146.840, 146.240, 31)
MERLIN = target("Merlin", 147.300, 147.900, 9, tone="100.0", tone_confirmed=False)
HUGO = target("Hugo", 147.300, 147.900, 9.2, tone="131.8", tone_confirmed=False)
ASHLAND = target("Ashland", 443.950, 448.950, 22, tone=None, mode="DV", heard=1, dv_rpt1="KX0RPT  B",
                 callsign="KX0RPT")

HEALTHY = Health(gps_fix_age_s=2.0, radio=Link.OK, sdr=Sdr.OK, radio_name="ID-5100A")
NO_RADIO = Health(gps_fix_age_s=2.0, radio=Link.NONE, sdr=Sdr.OK)


def state(phase, mode=Mode.FULL, health=HEALTHY, **kw):
    return ScoutState(phase=phase, mode=mode, health=health, **kw)


# The approved screens, by the pack's board names.
STARTING = state(Phase.STARTING, health=Health(None, Link.OK, Sdr.OK, "ID-5100A"), listings_count=348)
PROPOSAL = state(Phase.PROPOSING, proposal=GRANTS_PASS, more_candidates=2)
TUNED = state(Phase.TUNED, proposal=GRANTS_PASS)
WATCHING = state(Phase.WATCHING, health=replace(HEALTHY, gps_fix_age_s=1.0),
                 targets_ahead=(WOLF_CREEK, target("KX0 Ridge", 145.130, 144.530, 35),
                                target("KX0 Butte", 442.100, 447.100, 38)))
NOT_YET = state(Phase.NOT_YET, proposal=GRANTS_PASS, not_yet_reason="sub busy", more_candidates=2)
COLLECT = state(Phase.PROPOSING, mode=Mode.COLLECT, health=NO_RADIO, proposal=GRANTS_PASS, more_candidates=2)
TWO_LISTINGS = state(Phase.PROPOSING, proposal=MERLIN, same_frequency=(HUGO,), more_candidates=1)
DSTAR = state(Phase.PROPOSING, proposal=ASHLAND, more_candidates=2)
NO_POSITION = state(Phase.NO_POSITION, health=replace(HEALTHY, gps_fix_age_s=45.0))
COUNTDOWN = state(Phase.COUNTDOWN, countdown_s=42)
SHUTTING_DOWN = state(Phase.SHUTTING_DOWN)
NIGHT = replace(PROPOSAL, night=True)

EVERY_STATE = {
    "starting": STARTING, "proposal": PROPOSAL, "tuned": TUNED, "watching": WATCHING, "not yet": NOT_YET,
    "collect": COLLECT, "two listings": TWO_LISTINGS, "d-star": DSTAR, "no position": NO_POSITION,
    "countdown": COUNTDOWN, "shutting down": SHUTTING_DOWN, "night": NIGHT,
    "collect, nothing to skip": replace(COLLECT, more_candidates=0),
    "collect, d-star": replace(DSTAR, mode=Mode.COLLECT, health=NO_RADIO),
    "collect, no position": replace(NO_POSITION, mode=Mode.COLLECT, health=replace(NO_RADIO, gps_fix_age_s=45.0)),
    "quiet, watching": replace(WATCHING, quiet=True),
    "quiet, countdown": replace(COUNTDOWN, quiet=True),
    "tuned, two listings": replace(TWO_LISTINGS, phase=Phase.TUNED),
    "tuned, d-star": replace(DSTAR, phase=Phase.TUNED),
    "not yet, just transmitted": replace(NOT_YET, not_yet_reason="just transmitted"),
    "watching, nothing ahead": replace(WATCHING, targets_ahead=()),
    "starting, nothing ready": state(Phase.STARTING, health=Health(None, Link.NONE, Sdr.NONE), listings_count=1),
}


def lines(screen):
    """Each body line's spans as plain text, joined by a space."""
    return [" ".join(s.text for s in line.spans) for line in screen.body]


def corners(screen):
    return {button: s.text for button, s in screen.corners.items()}


def find(screen, text):
    for line in screen.body:
        for s in line.spans:
            if s.text == text:
                return s
    raise AssertionError(f"{text!r} not on the screen: {lines(screen)}")


_WIDTHS = json.loads((ROOT / "tests" / "fixtures" / "atkinson_widths.json").read_text())


def measure(text, size, bold):
    """Width in px from Atkinson Hyperlegible's advance widths (written by
    tools/font_widths.py), the widths the board's converted font keeps. A
    character outside headunit/font-characters.txt raises KeyError: the
    board's font wouldn't have it either."""
    table = _WIDTHS["bold" if bold else "regular"]
    return round(sum(table[ch] for ch in text) * size / _WIDTHS["units_per_em"])


class ApprovedScreensTest(unittest.TestCase):
    """Each screen of the approved pack, word for word. The pack's corner
    arrows (◀, ▶) are drawn by the firmware beside every corner label."""

    def test_proposal(self):
        s = hu.screen_for(PROPOSAL)
        self.assertEqual(lines(s), ["AHEAD · 12 MI", "147.250 +", "Grants Pass", "Tone 136.5 heard on 2 of 2 trips"])
        self.assertEqual(find(s, "AHEAD · 12 MI").colour, AMBER)
        self.assertEqual((find(s, "147.250").size, find(s, "+").colour), (60, AMBER))
        self.assertEqual(find(s, "heard on 2 of 2 trips").colour, SOFT)
        self.assertEqual(corners(s), {Button.ACCEPT: "ACCEPT", Button.SKIP: "SKIP · 2 more"})
        self.assertEqual(s.corners[Button.ACCEPT].colour, AMBER)
        self.assertEqual([x.text for x in s.status], ["GPS 2s", "RADIO", "SDR"])
        self.assertEqual({x.colour for x in s.status}, {GREY})
        self.assertIsNone(s.note)

    def test_starting(self):
        s = hu.screen_for(STARTING)
        self.assertEqual(lines(s), ["Repeater Scout", "Listings 348 repeaters", "SDR ready", "Radio ID-5100A",
                                    "GPS waiting for a fix"])
        self.assertEqual(find(s, "waiting for a fix").colour, AMBER)
        self.assertEqual({line.spans[1].x for line in s.body[1:]}, {148})
        self.assertEqual([x.text for x in s.status], ["STARTING"])
        self.assertEqual(s.note.text, "Proposals start once GPS has a fix.")
        self.assertEqual(corners(s), {})

    def test_tuned(self):
        s = hu.screen_for(TUNED)
        self.assertEqual(lines(s), ["✓ ON SUB NOW", "147.250 +", "Grants Pass", "Tone 136.5 set"])
        self.assertEqual(find(s, "+").colour, WHITE)
        self.assertEqual(s.note.text, "Back to watching the road in a few seconds.")
        self.assertEqual(corners(s), {})

    def test_watching(self):
        s = hu.screen_for(WATCHING)
        self.assertEqual(lines(s), ["WATCHING", "Nothing better ahead", "3 candidates in the next 40 mi",
                                    "Next up: 146.840 − Wolf Creek, 31 mi"])
        self.assertEqual([x.text for x in s.status], ["GPS 1s", "RADIO", "SDR"])
        self.assertEqual(corners(s), {})

    def test_not_yet(self):
        s = hu.screen_for(NOT_YET)
        self.assertEqual(lines(s), ["NOT YET", "Sub is busy", "Tunes to 147.250 + Grants Pass",
                                    "once Sub has been quiet for 10 s and you haven't transmitted"])
        self.assertEqual(corners(s), {Button.SKIP: "SKIP cancels"})

    def test_no_radio(self):
        s = hu.screen_for(COLLECT)
        self.assertEqual(lines(s), ["AHEAD · 12 MI", "147.250 +", "Grants Pass", "Tone 136.5 offset 600 kHz"])
        self.assertEqual([(x.text, x.colour) for x in s.status],
                         [("GPS 2s", GREY), ("NO RADIO", AMBER), ("SDR", GREY)])
        self.assertEqual(corners(s), {Button.SKIP: "SKIP · 2 more"})   # Accept's corner is empty
        self.assertEqual(s.note.text, "Dial it in by hand")

    def test_two_listings(self):
        s = hu.screen_for(TWO_LISTINGS)
        self.assertEqual(lines(s), ["AHEAD · 9 MI · TWO LISTINGS", "147.300 +", "Merlin · tone 100.0",
                                    "Hugo · tone 131.8", "Not told apart yet, so no tone is set."])
        self.assertTrue(find(s, "Merlin").bold)
        self.assertFalse(find(s, "· tone 100.0").bold)
        self.assertEqual(corners(s), {Button.ACCEPT: "ACCEPT", Button.SKIP: "SKIP · 1 more"})
        self.assertEqual(s.note.text, "Accept tunes it, no tone")

    def test_d_star(self):
        s = hu.screen_for(DSTAR)
        self.assertEqual(lines(s), ["AHEAD · 22 MI · D-STAR", "443.950 +", "Ashland", "KX0RPT B heard on 1 of 2 trips"])
        self.assertEqual(corners(s), {Button.ACCEPT: "ACCEPT", Button.SKIP: "SKIP · 2 more"})
        self.assertEqual(s.note.text, "Accept sets DV and routing")

    def test_no_position(self):
        s = hu.screen_for(NO_POSITION)
        self.assertEqual(lines(s), ["NO POSITION", "GPS fix is 45 s old", "No proposals until it's back",
                                    "Sub stays where it is."])
        self.assertEqual(find(s, "NO POSITION").colour, RED)
        self.assertEqual((s.status[0].text, s.status[0].colour), ("GPS 45s", RED))
        self.assertEqual(corners(s), {})

    def test_countdown(self):
        s = hu.screen_for(COUNTDOWN)
        self.assertEqual(lines(s), ["PARKED 15 MIN", "Shutting down in", "0:42"])
        self.assertEqual(corners(s), dict.fromkeys(Button, "CANCEL"))
        self.assertEqual({x.colour for x in s.corners.values()}, {AMBER})
        self.assertEqual(s.status, ())

    def test_shutting_down(self):
        s = hu.screen_for(SHUTTING_DOWN)
        self.assertEqual(lines(s), ["Shutting down", "Saving this drive's log",
                                    "The screen goes dark when it's safe to unplug."])
        self.assertEqual((corners(s), s.status, s.note), ({}, (), None))

    def test_night_is_the_same_screen_dimmed(self):
        self.assertEqual(hu.screen_for(NIGHT), hu.screen_for(PROPOSAL))
        self.assertEqual(hu.brightness_for(NIGHT), hu.NIGHT_BRIGHTNESS)
        self.assertEqual(hu.brightness_for(PROPOSAL), 1.0)

    def test_every_screen_fits_the_panel(self):
        for name, st in EVERY_STATE.items():
            with self.subTest(name):
                msg = json.loads(hu.encode(hu.screen_message(hu.screen_for(st))))
                self.assertLessEqual(logic.body_height(msg, measure), logic.HEIGHT - 2 * logic.BAR)
                for op in logic.layout(msg, measure):
                    if op[0] == "text":
                        _, x, baseline, text, size, _, bold = op
                        self.assertGreaterEqual(x, logic.MARGIN, text)
                        self.assertLessEqual(x + measure(text, size, bold), logic.WIDTH - logic.MARGIN, text)
                        self.assertTrue(0 < baseline <= logic.HEIGHT, text)


class OtherStatesTest(unittest.TestCase):
    """States the pack didn't draw, built from its rules."""

    def test_status_line_faults(self):
        s = hu.screen_for(state(Phase.WATCHING, health=Health(None, Link.LOST, Sdr.FAULT)))
        self.assertEqual([(x.text, x.colour) for x in s.status],
                         [("NO GPS", RED), ("NO RADIO", AMBER), ("SDR FAULT", RED)])
        s = hu.screen_for(state(Phase.WATCHING, health=replace(HEALTHY, sdr=Sdr.BLINDED)))
        self.assertEqual((s.status[2].text, s.status[2].colour), ("SDR BLINDED", AMBER))

    def test_an_unconfirmed_tone_is_shown_as_listed_and_not_set(self):
        s = hu.screen_for(replace(PROPOSAL, proposal=replace(GRANTS_PASS, tone_confirmed=False)))
        self.assertEqual(lines(s)[3], "Listed tone 136.5 heard on 2 of 2 trips")
        self.assertEqual(s.note.text, "Accept tunes it, no tone")
        tuned = hu.screen_for(replace(TUNED, proposal=replace(GRANTS_PASS, tone_confirmed=False)))
        self.assertEqual(lines(tuned)[3], "No tone set")

    def test_tuned_on_a_shared_frequency_or_d_star(self):
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["tuned, two listings"]))[2:], ["Merlin or Hugo", "No tone set"])
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["tuned, d-star"]))[3], "DV and routing set")

    def test_collect_mode_d_star_and_no_position(self):
        s = hu.screen_for(EVERY_STATE["collect, d-star"])
        self.assertEqual(lines(s)[3], "KX0RPT B offset 5 MHz")
        self.assertEqual(s.note.text, "Dial it in by hand")
        self.assertNotIn("Sub stays where it is.", lines(hu.screen_for(EVERY_STATE["collect, no position"])))

    def test_words_for_odd_values(self):
        simplex = target("KX0 Simplex", 146.520, 146.520, 0.4, tone=None, trips=1, heard=1)
        s = hu.screen_for(replace(COLLECT, proposal=simplex))
        self.assertEqual(lines(s)[:2], ["AHEAD · 0 MI", "146.520"])
        self.assertEqual(lines(s)[3], "No tone simplex")
        dcs = hu.screen_for(replace(PROPOSAL, proposal=replace(GRANTS_PASS, tone="D023", output_hz=446_006_250,
                                                                          input_hz=451_006_250)))
        self.assertEqual(lines(dcs)[1:4:2], ["446.00625 +", "DCS 023 heard on 2 of 2 trips"])
        once = hu.screen_for(replace(PROPOSAL, proposal=replace(GRANTS_PASS, heard_trips=1, trips=1)))
        self.assertEqual(lines(once)[3], "Tone 136.5 heard on 1 of 1 trip")
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["not yet, just transmitted"]))[1], "You just transmitted")
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["watching, nothing ahead"])), ["WATCHING", "Nothing better ahead"])
        self.assertEqual(lines(hu.screen_for(replace(COUNTDOWN, countdown_s=60)))[2], "1:00")
        start = hu.screen_for(EVERY_STATE["starting, nothing ready"])
        self.assertEqual(lines(start)[1:], ["Listings 1 repeater", "SDR not found", "Radio not connected",
                                            "GPS waiting for a fix"])

    def test_three_or_more_listings_on_one_frequency(self):
        third = replace(HUGO, name="KX0 Third", tone="88.5")
        fourth = replace(HUGO, name="KX0 Fourth", tone=None)
        s = hu.screen_for(replace(TWO_LISTINGS, same_frequency=(HUGO, third, fourth)))
        self.assertEqual(lines(s)[0], "AHEAD · 9 MI · FOUR LISTINGS")
        self.assertEqual(lines(s)[2:6], ["Merlin · tone 100.0", "Hugo · tone 131.8", "KX0 Third · tone 88.5",
                                         "and 1 more"])

    def test_a_proposal_screen_without_a_proposal_is_refused(self):
        with self.assertRaises(ValueError):
            hu.screen_for(state(Phase.PROPOSING))


class CornerRuleTest(unittest.TestCase):
    """ISC-71: a corner names what its button does, and an empty corner means
    the button does nothing. Quiet and Power carry their names on the panel,
    so their corners are labelled only when they do something else."""

    def test_every_state(self):
        for name, st in EVERY_STATE.items():
            with self.subTest(name):
                labelled = hu.screen_for(st).corners
                does = hu.actions(st)
                for button in (Button.ACCEPT, Button.SKIP):
                    self.assertEqual(button in labelled, does[button] is not None, button)
                for button in (Button.QUIET, Button.POWER):
                    self.assertEqual(button in labelled, does[button] is Action.CANCEL_COUNTDOWN, button)
                for button in Button:
                    if does[button] is None:
                        self.assertIsNone(hu.action_for(st, Press(button, 200)))
                        self.assertIsNone(hu.action_for(st, Press(button, 5000)))


class ButtonRulesTest(unittest.TestCase):
    def test_power_shuts_down_only_when_held_3_s_or_more(self):
        for running in (STARTING, WATCHING, PROPOSAL, NOT_YET, TUNED, NO_POSITION, COLLECT):
            with self.subTest(running.phase.value):
                for ms in (0, 200, 1000, 2500, 2999):
                    self.assertIsNone(hu.action_for(running, Press(Button.POWER, ms)))   # ISC-38
                for ms in (3000, 3001, 8000):
                    self.assertIs(hu.action_for(running, Press(Button.POWER, ms)), Action.SHUT_DOWN)   # ISC-37

    def test_any_press_during_the_countdown_cancels_it(self):
        for button in Button:
            for ms in (50, 3000):
                self.assertIs(hu.action_for(COUNTDOWN, Press(button, ms)), Action.CANCEL_COUNTDOWN)   # ISC-41

    def test_nothing_does_anything_while_shutting_down(self):
        for button in Button:
            self.assertIsNone(hu.action_for(SHUTTING_DOWN, Press(button, 4000)))

    def test_accept_skip_and_quiet(self):
        self.assertIs(hu.action_for(PROPOSAL, Press(Button.ACCEPT, 150)), Action.ACCEPT)
        self.assertIsNone(hu.action_for(COLLECT, Press(Button.ACCEPT, 150)))   # ISC-55: no radio, no tuning
        self.assertIs(hu.action_for(PROPOSAL, Press(Button.SKIP, 150)), Action.SKIP)
        self.assertIsNone(hu.action_for(replace(PROPOSAL, more_candidates=0), Press(Button.SKIP, 150)))
        self.assertIs(hu.action_for(NOT_YET, Press(Button.SKIP, 150)), Action.CANCEL_TUNE)
        self.assertIsNone(hu.action_for(WATCHING, Press(Button.ACCEPT, 150)))
        for st in (WATCHING, PROPOSAL, NO_POSITION):
            self.assertIs(hu.action_for(st, Press(Button.QUIET, 150)), Action.TOGGLE_QUIET)


class LightsTest(unittest.TestCase):
    def lights(self, st):
        return [hu.lights_for(st)[b] for b in Button]

    def test_lights_follow_the_pack(self):
        off, steady, dim, pulse, blink = Light.OFF, Light.STEADY, Light.DIM, Light.PULSE, Light.BLINK
        self.assertEqual(self.lights(PROPOSAL), [pulse, steady, off, dim])
        self.assertEqual(self.lights(COLLECT), [off, steady, off, dim])          # Accept dark with no radio
        self.assertEqual(self.lights(replace(PROPOSAL, more_candidates=0)), [pulse, off, off, dim])
        self.assertEqual(self.lights(WATCHING), [off, off, off, dim])
        self.assertEqual(self.lights(EVERY_STATE["quiet, watching"]), [off, off, steady, dim])
        self.assertEqual(self.lights(NOT_YET), [off, steady, off, dim])
        self.assertEqual(self.lights(COUNTDOWN), [off, off, off, blink])
        self.assertEqual(self.lights(EVERY_STATE["quiet, countdown"]), [off, off, steady, blink])
        self.assertEqual(self.lights(replace(SHUTTING_DOWN, quiet=True)), [off, off, off, off])


class RhythmsTest(unittest.TestCase):
    def test_the_five_rhythms(self):
        self.assertEqual(hu.RHYTHMS, {
            Buzz.AHEAD: (120, 100, 120), Buzz.TUNED: (120,), Buzz.NOT_YET: (600,),
            Buzz.LOOK: (80, 80, 80, 80, 80, 80, 80), Buzz.SHUTDOWN: (400, 150, 120, 150, 400)})
        self.assertEqual(hu.SHUTDOWN_REPEAT_S, 15)

    def test_the_bench_test_plays_what_the_pi_sends(self):
        self.assertEqual({name: segments for name, _, _, segments in logic.BENCH},
                         {buzz.value: rhythm for buzz, rhythm in hu.RHYTHMS.items()})

    def test_pi_and_firmware_agree_on_the_hold_and_the_buttons(self):
        self.assertEqual(hu.HOLD_MS, logic.HOLD_MS)
        self.assertEqual(logic.BUTTON_NAMES, tuple(b.value for b in Button))


class ProtocolTest(unittest.TestCase):
    def test_every_pi_message_is_one_line_the_firmware_accepts(self):
        messages = [hu.screen_message(hu.screen_for(st)) for st in EVERY_STATE.values()]
        messages += [hu.lights_message(hu.lights_for(PROPOSAL)), hu.brightness_message(0.45)]
        messages += [hu.buzz_message(b) for b in Buzz]
        for msg in messages:
            line = hu.encode(msg)
            self.assertTrue(line.endswith(b"\n"))
            self.assertEqual(line.count(b"\n"), 1)
            self.assertEqual(logic.parse_command(line), msg)

    def test_firmware_lines_parse_on_the_pi(self):
        self.assertEqual(hu.parse(logic.press_line("power", 3004).encode()), Press(Button.POWER, 3004))
        self.assertEqual(hu.parse(logic.hello_line().encode() + b"\r"), Hello(logic.VERSION))
        self.assertEqual(hu.parse(logic.error_line("OSError(5,)")), HeadUnitError("OSError(5,)"))

    def test_malformed_lines_are_refused(self):
        bad = [b"", b"\xff\xfe", b"MicroPython v1.29.0 on 2026-08-31; Raspberry Pi Pico 2 W", b">>> ",
               b'Traceback (most recent call last):', b"[]", b'"press"', b'{"type":"press"}',
               b'{"type":"press","button":"horn","ms":10}', b'{"type":"press","button":"power","ms":-1}',
               b'{"type":"press","button":"power","ms":3000.0}', b'{"type":"press","button":"power","ms":true}',
               b'{"type":"press","button":"power","ms":"3000"}', b'{"type":"hello"}', b'{"type":"hello","firmware":""}',
               b'{"type":"error"}', b'{"type":"reboot"}', b'{"type":"press","button":"power","ms":3000' + b" " * 300 + b"}"]
        for line in bad:
            with self.subTest(line[:40]):
                with self.assertRaises(ProtocolError):
                    hu.parse(line)


if __name__ == "__main__":
    unittest.main()
