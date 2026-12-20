"""Tests for scout/headunit.py against the big-text screens Jet approved on
2026-12-19 (ISC-27, ISC-35, ISC-36, ISC-41, ISC-47, ISC-55, ISC-70, ISC-71,
ISC-80), the Power hold rule (ISC-37, ISC-38), and the protocol end to end
through the real firmware (headunit/main.py) on fake hardware. Every repeater
here is made up."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "headunit"))

import logic  # noqa: E402
from scout import headunit as hu  # noqa: E402
from scout.headunit import (AMBER, RED, SOFT, WHITE, Action, Button, Buzz, HeadUnitError,  # noqa: E402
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
BAD_SDR = replace(HEALTHY, sdr=Sdr.FAULT)


def state(phase, mode=Mode.FULL, health=HEALTHY, **kw):
    return ScoutState(phase=phase, mode=mode, health=health, **kw)


# The approved screens, by the pack's board names.
STARTING = state(Phase.STARTING, health=Health(None, Link.OK, Sdr.OK, "ID-5100A"), listings_count=348)
PROPOSAL = state(Phase.PROPOSING, proposal=GRANTS_PASS, more_candidates=2)
TUNED = state(Phase.TUNED, proposal=GRANTS_PASS)
WATCHING = state(Phase.WATCHING, health=replace(HEALTHY, gps_fix_age_s=1.0),
                 targets_ahead=(WOLF_CREEK, target("KX0 Ridge", 145.130, 144.530, 35),
                                target("KX0 Butte", 442.100, 447.100, 38)))
NOT_YET = state(Phase.NOT_YET, proposal=GRANTS_PASS, not_yet_reason="band busy", more_candidates=2)
COLLECT = state(Phase.PROPOSING, mode=Mode.COLLECT, health=NO_RADIO, proposal=GRANTS_PASS, more_candidates=2)
TWO_LISTINGS = state(Phase.PROPOSING, proposal=MERLIN, same_frequency=(HUGO,), more_candidates=1)
DSTAR = state(Phase.PROPOSING, proposal=ASHLAND, more_candidates=2)
NO_POSITION = state(Phase.NO_POSITION, health=replace(HEALTHY, gps_fix_age_s=45.0))
COUNTDOWN = state(Phase.COUNTDOWN, countdown_s=42, notes={"countdown_reason": "parked"})
# Most listed names are "Town - Site", and some are longer than the screen.
RIDGE = replace(GRANTS_PASS, name="Fernhollow - Kestrel Butte")
LONG = replace(GRANTS_PASS, name="Crooked Canyon Ranch - Rocky Gate Country Club", output_hz=446_006_250,
               input_hz=441_006_250, tone="D023", distance_m=103 * MILE)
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
    "tuned, one band": replace(TUNED, band="channel"),
    "not yet, one band": replace(NOT_YET, band="channel"),
    "not yet, one band, no reason": replace(NOT_YET, band="channel", not_yet_reason=None),
    "not yet, just transmitted": replace(NOT_YET, not_yet_reason="just transmitted"),
    "watching, nothing ahead": replace(WATCHING, targets_ahead=()),
    "long names": replace(PROPOSAL, proposal=LONG),
    "long names, collect": replace(COLLECT, proposal=LONG),
    "long names, tuned": replace(TUNED, proposal=LONG),
    "long names, not yet": replace(NOT_YET, proposal=LONG, not_yet_reason=None),
    "long names, watching": replace(WATCHING, targets_ahead=(LONG,)),
    "two sites in one town": replace(TWO_LISTINGS, proposal=replace(MERLIN, name="Merlin - Rattlesnake Butte"),
                                     same_frequency=(replace(HUGO, name="Merlin - Highland Tower"),)),
    "collect, two listings": replace(TWO_LISTINGS, mode=Mode.COLLECT, health=NO_RADIO, proposal=RIDGE,
                                     same_frequency=(HUGO,)),
    "proposal, SDR fault": replace(PROPOSAL, proposal=RIDGE, health=BAD_SDR),
    "not yet, SDR fault": replace(NOT_YET, health=BAD_SDR),
    "watching, SDR fault": replace(WATCHING, health=BAD_SDR),
    "countdown, radio lost": replace(COUNTDOWN, notes={"countdown_reason": "radio"}),
    "starting, nothing ready": state(Phase.STARTING, health=Health(None, Link.NONE, Sdr.NONE), listings_count=1),
}


def lines(screen):
    """The screen's text from top to bottom, without the corner labels."""
    rows = {}
    for t in screen.texts:
        rows.setdefault(t.y, []).append(t.text)
    return [" | ".join(rows[y]) for y in sorted(rows)]


def corners(screen):
    return {button: label.text for button, label in screen.corners.items()}


def find(screen, text):
    for t in screen.texts:
        if t.text == text:
            return t
    raise AssertionError(f"{text!r} not on the screen: {lines(screen)}")


_WIDTHS = json.loads((ROOT / "tests" / "fixtures" / "atkinson_widths.json").read_text())


def measure(text, size):
    """Width in px from Atkinson Hyperlegible Bold's advance widths (written
    by tools/font_widths.py), the widths the board's converted font keeps. A
    character outside headunit/font-characters.txt raises KeyError: the
    board's font wouldn't have it either."""
    return round(sum(_WIDTHS["bold"][ch] for ch in text) * size / _WIDTHS["units_per_em"])


def drawn(st):
    """The text operations the head unit draws for a state: (x, baseline, text, size)."""
    msg = logic.parse_command(hu.encode(hu.screen_message(hu.screen_for(st))))
    return [op[1:5] for op in logic.layout(msg, measure) if op[0] == "text"]


class ApprovedScreensTest(unittest.TestCase):
    """Each screen Jet approved, word for word. The firmware draws the arrow
    beside every corner label."""

    def test_proposal(self):
        s = hu.screen_for(PROPOSAL)
        self.assertEqual(lines(s), ["12 mi", "147.250", "Grants Pass", "+ 136.5"])
        self.assertEqual((find(s, "12 mi").colour, find(s, "147.250").size), (AMBER, 78))
        self.assertEqual(corners(s), {Button.ACCEPT: "ACCEPT", Button.SKIP: "SKIP"})
        self.assertEqual((s.corners[Button.ACCEPT].colour, s.corners[Button.SKIP].colour), (AMBER, WHITE))

    def test_starting(self):
        s = hu.screen_for(STARTING)
        self.assertEqual(lines(s), ["Starting", "SDR | ready", "Radio | ready", "GPS | waiting"])
        self.assertEqual(find(s, "waiting").colour, AMBER)
        self.assertEqual(corners(s), {})

    def test_tuned(self):
        s = hu.screen_for(TUNED)
        self.assertEqual(lines(s), ["ON B NOW", "147.250", "Grants Pass", "+ 136.5 set"])
        self.assertEqual(corners(s), {})

    def test_watching(self):
        s = hu.screen_for(WATCHING)
        self.assertEqual(lines(s), ["WATCHING", "Next: 31 mi", "146.840 −", "Wolf Creek"])
        self.assertEqual(corners(s), {})

    def test_not_yet(self):
        s = hu.screen_for(NOT_YET)
        self.assertEqual(lines(s), ["NOT YET", "B is busy", "147.250 waits"])
        self.assertEqual(corners(s), {Button.SKIP: "CANCEL"})

    def test_the_band_accept_tunes_is_named(self):  # ISC-84
        for band, tuned, busy, waiting in (("A", "ON A NOW", "A is busy", "Waiting for A"),
                                           ("channel", "ON CHANNEL NOW", "Channel is busy", "Waiting for channel")):
            self.assertEqual(lines(hu.screen_for(replace(TUNED, band=band)))[0], tuned)
            self.assertEqual(lines(hu.screen_for(replace(NOT_YET, band=band)))[1], busy)
            self.assertEqual(lines(hu.screen_for(replace(NOT_YET, band=band, not_yet_reason=None)))[1], waiting)

    def test_no_radio(self):
        s = hu.screen_for(COLLECT)
        self.assertEqual(lines(s), ["NO RADIO | 12 mi", "147.250", "Grants Pass", "+ 136.5"])
        self.assertEqual(find(s, "NO RADIO").colour, AMBER)
        self.assertEqual(corners(s), {Button.SKIP: "SKIP"})   # Accept's corner has no label

    def test_two_listings(self):   # ISC-19
        s = hu.screen_for(TWO_LISTINGS)
        self.assertEqual(lines(s), ["9 mi", "147.300", "Merlin or Hugo", "+ no tone"])
        self.assertEqual(corners(s), {Button.ACCEPT: "ACCEPT", Button.SKIP: "SKIP"})

    def test_d_star(self):
        self.assertEqual(lines(hu.screen_for(DSTAR)), ["22 mi", "443.950", "Ashland", "D-STAR"])

    def test_no_position(self):
        s = hu.screen_for(NO_POSITION)
        self.assertEqual(lines(s), ["No GPS fix", "for 45 s", "Proposals off"])
        self.assertEqual(find(s, "No GPS fix").colour, RED)
        self.assertEqual(corners(s), {})

    def test_countdown(self):
        s = hu.screen_for(COUNTDOWN)
        self.assertEqual(lines(s), ["Parked. Off in", "0:42"])
        self.assertEqual(corners(s), dict.fromkeys(Button, "CANCEL"))

    def test_shutting_down(self):
        s = hu.screen_for(SHUTTING_DOWN)
        self.assertEqual(lines(s), ["Shutting down", "Unplug when", "screen is dark"])
        self.assertEqual(corners(s), {})

    def test_night_is_the_same_screen_dimmed(self):
        self.assertEqual(hu.screen_for(NIGHT), hu.screen_for(PROPOSAL))
        self.assertEqual(hu.brightness_for(NIGHT), hu.NIGHT_BRIGHTNESS)
        self.assertEqual(hu.brightness_for(PROPOSAL), 1.0)


class LegibilityTest(unittest.TestCase):
    """ISC-80, as the firmware lays each screen out."""

    def test_no_text_is_smaller_than_the_size_read_without_glasses(self):
        self.assertEqual((hu.SMALL, logic.SMALL), (34, 34))
        for name, st in EVERY_STATE.items():
            with self.subTest(name):
                self.assertGreaterEqual(min(size for _, _, _, size in drawn(st)), 34)

    def test_every_screen_fits_the_panel_with_nothing_overlapping(self):
        for name, st in EVERY_STATE.items():
            with self.subTest(name):
                boxes = []
                for x, baseline, text, size in drawn(st):
                    box = (x, baseline - 0.67 * size, x + measure(text, size), baseline + 0.2 * size, text)
                    self.assertTrue(0 <= box[0] and box[2] <= logic.WIDTH, box)
                    self.assertTrue(0 <= box[1] and box[3] <= logic.HEIGHT, box)
                    for other in boxes:
                        apart = box[2] <= other[0] or other[2] <= box[0] or box[3] <= other[1] or other[3] <= box[1]
                        self.assertTrue(apart, (text, other[4]))
                    boxes.append(box)


class NamesTest(unittest.TestCase):
    def names(self, *names, **kw):
        first, *others = (replace(MERLIN, name=n) for n in names)
        return lines(hu.screen_for(replace(TWO_LISTINGS, proposal=first, same_frequency=tuple(others), **kw)))[2:-1]

    def test_the_town_is_big_and_the_site_goes_under_it(self):
        s = hu.screen_for(replace(PROPOSAL, proposal=RIDGE))
        self.assertEqual(lines(s)[2:], ["Fernhollow", "Kestrel Butte", "+ 136.5"])
        self.assertGreater(find(s, "Fernhollow").size, find(s, "Kestrel Butte").size)
        self.assertEqual(self.names("Fernhollow - Twin Tanks - East Peak"), ["Fernhollow", "Twin Tanks - East Peak"])

    def test_a_name_too_long_at_the_smallest_size_loses_its_last_words(self):
        texts = [text for _, _, text, _ in drawn(EVERY_STATE["long names"])]
        self.assertIn("Crooked Canyon", texts)
        self.assertIn("Rocky Gate", texts)

    def test_both_of_two_listings_are_named_however_long(self):   # ISC-19
        self.assertEqual(self.names("Fernhollow - Kestrel Butte", "Scottsdale"), ["Fernhollow", "or Scottsdale"])
        self.assertEqual(self.names("Merlin - Mt A", "Merlin - Mt B"), ["Merlin", "Mt A or Mt B"])
        self.assertEqual(self.names("Merlin - Rattlesnake Butte", "Merlin - Highland Tower"),
                         ["Rattlesnake Butte", "or Highland Tower"])
        self.assertEqual(self.names("Merlin", "Merlin"), ["Merlin", "2 listings"])

    def test_three_or_more_listings_are_counted(self):
        self.assertEqual(self.names("Fernhollow", "Scottsdale", "Hugo"), ["Fernhollow", "or 2 others"])


class OtherStatesTest(unittest.TestCase):
    """States Jet didn't see drawn, built from the same rules."""

    def test_the_worst_fault_shows_and_nothing_shows_when_all_is_well(self):   # ISC-36
        def heading(**health):
            s = hu.screen_for(replace(WATCHING, health=replace(HEALTHY, **health)))
            return s.texts[0].text, s.texts[0].colour
        self.assertEqual(heading(), ("WATCHING", SOFT))
        self.assertEqual(heading(radio=Link.LOST), ("NO RADIO", AMBER))
        self.assertEqual(heading(radio=Link.LOST, sdr=Sdr.BLINDED), ("SDR BLINDED", AMBER))
        self.assertEqual(heading(radio=Link.LOST, sdr=Sdr.NONE), ("NO SDR", AMBER))
        self.assertEqual(heading(radio=Link.LOST, sdr=Sdr.FAULT), ("SDR FAULT", RED))
        self.assertEqual(heading(gps_fix_age_s=None, sdr=Sdr.FAULT), ("NO GPS", RED))
        self.assertEqual(heading(gps_fix_age_s=0.0, gps_bench=True), ("BENCH POS", AMBER))

    def test_a_fault_takes_the_site_line(self):
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["proposal, SDR fault"])),
                         ["12 mi", "147.250", "Fernhollow", "SDR FAULT", "+ 136.5"])
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["not yet, SDR fault"]))[-1], "SDR FAULT")
        both = replace(COLLECT, proposal=RIDGE, health=replace(NO_RADIO, sdr=Sdr.BLINDED))
        self.assertEqual(lines(hu.screen_for(both)),
                         ["NO RADIO | 12 mi", "147.250", "Fernhollow", "SDR BLINDED", "+ 136.5"])

    def test_an_unconfirmed_tone_is_not_set(self):   # ISC-32
        unconfirmed = replace(GRANTS_PASS, tone_confirmed=False)
        self.assertEqual(lines(hu.screen_for(replace(PROPOSAL, proposal=unconfirmed)))[-1], "+ no tone")
        self.assertEqual(lines(hu.screen_for(replace(TUNED, proposal=unconfirmed)))[-1], "+ no tone")
        self.assertEqual(lines(hu.screen_for(replace(COLLECT, proposal=unconfirmed)))[-1], "+ 136.5?")   # by hand
        picked = replace(unconfirmed, tone_set_unconfirmed=True)   # ISC-78
        s = hu.screen_for(replace(TUNED, proposal=picked))
        self.assertEqual(lines(s)[-2:], ["not confirmed", "+ 136.5 set"])

    def test_tuned_on_a_shared_frequency_or_d_star(self):
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["tuned, two listings"]))[2:], ["Merlin or Hugo", "+ no tone"])
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["tuned, d-star"]))[-1], "D-STAR set")

    def test_by_hand_shows_what_has_to_be_dialed(self):   # ISC-55
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["collect, d-star"])),
                         ["NO RADIO | 22 mi", "443.950", "Ashland", "KX0RPT B", "+ D-STAR"])
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["collect, two listings"]))[2:],
                         ["Fernhollow +1", "136.5 or 131.8", "+ tone?"])
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["collect, no position"]))[-1], "NO RADIO")

    def test_words_for_odd_values(self):
        simplex = target("KX0 Simplex", 146.520, 146.520, 0.4, tone=None, trips=1, heard=1)
        self.assertEqual(lines(hu.screen_for(replace(COLLECT, proposal=simplex))),
                         ["NO RADIO | 0 mi", "146.520", "KX0 Simplex", "no tone"])
        dcs = hu.screen_for(replace(PROPOSAL, proposal=replace(GRANTS_PASS, tone="D023", output_hz=446_006_250,
                                                               input_hz=451_006_250)))
        self.assertEqual(lines(dcs)[1::2], ["446.00625", "+ DCS 023"])
        nowhere = hu.screen_for(replace(PROPOSAL, proposal=replace(GRANTS_PASS, distance_m=None)))
        self.assertEqual(lines(nowhere)[0], "147.250")
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["not yet, just transmitted"]))[1], "You transmitted")
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["watching, nothing ahead"])), ["WATCHING", "Nothing ahead"])
        self.assertEqual(lines(hu.screen_for(replace(COUNTDOWN, countdown_s=60)))[1], "1:00")
        self.assertEqual(lines(hu.screen_for(EVERY_STATE["countdown, radio lost"]))[0], "No radio. Off in")
        start = hu.screen_for(EVERY_STATE["starting, nothing ready"])
        self.assertEqual(lines(start)[1:], ["SDR | not found", "Radio | none", "GPS | waiting"])
        bench = hu.screen_for(replace(STARTING, health=replace(HEALTHY, gps_fix_age_s=0.0, gps_bench=True)))
        self.assertEqual(lines(bench)[-1], "GPS | bench")
        for age, words in ((None, "yet"), (119.0, "for 119 s"), (150.0, "for 2 min")):
            gone = replace(NO_POSITION, health=replace(HEALTHY, gps_fix_age_s=age))
            self.assertEqual(lines(hu.screen_for(gone))[1], words)

    def test_a_proposal_screen_without_a_proposal_is_refused(self):
        with self.assertRaises(ValueError):
            hu.screen_for(state(Phase.PROPOSING))


class CornerRuleTest(unittest.TestCase):
    """ISC-71: a corner's label names what its button does, and a corner with
    no label means the button does nothing. Quiet and Power carry their names on the panel,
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


# --- The real firmware on fake hardware --------------------------------------

class FakePin:
    IN, OUT, PULL_UP = "in", "out", "pull_up"

    def __init__(self, gpio, mode=None, pull=None, value=None):
        self.gpio, self.level = gpio, 1 if value is None else value

    def value(self, v=None):
        if v is None:
            return self.level
        self.level = v


class FakePWM:
    """Like the RP2350's: the pin stays off until a frequency is set on its slice."""

    def __init__(self, pin, freq=None, duty_u16=0):
        self.pin, self.hz, self.asked = pin, freq, duty_u16

    @property
    def duty(self):
        return self.asked if self.hz else 0

    def duty_u16(self, duty):
        self.asked = duty


class FakeDisplay:
    def __init__(self, display=None, pen_type=None):
        self.drawn, self.updates, self.backlight, self.pen = [], 0, None, None

    def create_pen(self, r, g, b):
        return f"#{r:02X}{g:02X}{b:02X}"

    def set_pen(self, pen):
        self.pen = pen

    def clear(self):
        self.drawn = []

    def set_font(self, name):
        pass

    def measure_text(self, text, scale=1):
        return len(text) * 6 * scale

    def text(self, text, x, y, wordwrap, scale):
        self.drawn.append((text, self.pen))

    def triangle(self, *points):
        self.drawn.append(("triangle", self.pen))

    def update(self):
        self.updates += 1

    def set_backlight(self, level):
        self.backlight = level


class FakeVector:
    """PicoVector's text: y is the baseline, and size is in the font file's
    own units, which the converter shrinks to fit a fixed box."""

    def __init__(self, display):
        self.display, self.size = display, None
        self.placed, self.letter_spacing, self.word_spacing = [], 95, 200   # PicoVector's defaults

    def set_font_letter_spacing(self, percent):
        self.letter_spacing = percent

    def set_font_word_spacing(self, percent):
        self.word_spacing = percent

    def set_antialiasing(self, mode):
        pass

    def set_font(self, path, size):
        self.size = size
        return True

    def set_font_size(self, size):
        self.size = size

    def measure_text(self, text, x=0, y=0, angle=None):
        return 0, 0, len(text) * 0.38 * self.size, 0.5 * self.size

    def text(self, text, x, y, angle=None, max_width=0, max_height=0):
        self.display.drawn.append((text, self.display.pen))
        self.placed.append((text, x, y, self.size))


FAKE_HARDWARE = {
    "machine": types.SimpleNamespace(Pin=FakePin, PWM=FakePWM),
    "picographics": types.SimpleNamespace(PicoGraphics=FakeDisplay, DISPLAY_PICO_DISPLAY_2=0, PEN_RGB565=0),
    "picovector": types.SimpleNamespace(PicoVector=FakeVector, ANTIALIAS_BEST=0),
}


def load_firmware():
    with mock.patch.dict(sys.modules, FAKE_HARDWARE):
        sys.modules.pop("main", None)
        import main
    return main


class Rig:
    """The firmware's HeadUnit wired to fake hardware, with a clock."""

    def __init__(self, main, fonts):
        with tempfile.TemporaryDirectory() as tmp:
            font = Path(tmp, "bold.af")
            if fonts:
                font.touch()
            with mock.patch.object(main, "FONT", str(font)), \
                    mock.patch.dict(sys.modules, FAKE_HARDWARE):
                self.panel = main.Panel()
        self.lights = main.Lights()
        self.buzzer = main.Buzzer()
        self.switches = [FakePin(gpio, FakePin.IN, FakePin.PULL_UP) for _, gpio, _, _ in logic.BUTTONS]
        self.sent = []
        self.unit = main.HeadUnit(self.panel, self.lights, self.buzzer, self.switches, self.sent.append)
        self.now = 0

    def send(self, *messages):
        self.unit.receive(b"".join(hu.encode(m) for m in messages), self.now)

    def run(self, ms, step=5):
        end = self.now + ms
        while self.now < end:
            self.unit.tick(self.now)
            self.now += step

    def press(self, button, ms):
        switch = self.switches[logic.BUTTON_NAMES.index(button.value)]
        switch.level = 0
        self.run(ms)
        switch.level = 1
        self.run(100)

    def texts(self):
        return [t for t, _ in self.panel.display.drawn if t != "triangle"]

    def received(self):
        """What the Pi makes of everything the firmware sent."""
        return [hu.parse(line.encode()) for line in self.sent]


class FirmwareTest(unittest.TestCase):
    main = load_firmware()

    def test_boot_says_hello_every_2_s_until_the_pi_speaks(self):
        rig = Rig(self.main, fonts=True)
        rig.run(4500)
        self.assertEqual(rig.received(), [Hello(logic.VERSION)] * 3)
        self.assertCountEqual(rig.texts(), ["Repeater Scout", "Starting"])
        rig.send(hu.brightness_message(1.0))
        rig.run(5000)
        self.assertEqual(len(rig.sent), 3)

    def test_a_proposal_end_to_end(self):
        rig = Rig(self.main, fonts=True)
        rig.run(10)
        rig.send(hu.screen_message(hu.screen_for(NIGHT)), hu.lights_message(hu.lights_for(NIGHT)),
                 hu.brightness_message(hu.brightness_for(NIGHT)), hu.buzz_message(Buzz.AHEAD))
        buzzer = []
        for _ in range(80):
            rig.run(5)
            buzzer.append(rig.buzzer.pin.level)
        # two short: 120 ms on, 100 off, 120 on, then quiet
        self.assertEqual("".join(map(str, buzzer)), "1" * 24 + "0" * 20 + "1" * 24 + "0" * 12)
        self.assertIn("147.250", rig.texts())
        self.assertIn("ACCEPT", rig.texts())
        self.assertEqual(rig.panel.display.backlight, hu.NIGHT_BRIGHTNESS)
        accept, skip, quiet, power = (pwm.duty for pwm in rig.lights.pwms)
        self.assertEqual(skip, logic.led_duty("steady", 0, hu.NIGHT_BRIGHTNESS))
        self.assertEqual((quiet, power), (0, logic.led_duty("dim", 0, hu.NIGHT_BRIGHTNESS)))
        pulse = set()
        for _ in range(40):
            rig.run(40)
            pulse.add(rig.lights.pwms[0].duty)
        self.assertGreater(len(pulse), 10)   # Accept breathes

    def test_the_screen_waits_for_the_rhythm_to_end(self):
        rig = Rig(self.main, fonts=True)
        rig.run(10)
        rig.send(hu.buzz_message(Buzz.NOT_YET), hu.screen_message(hu.screen_for(NOT_YET)))
        rig.run(500)
        self.assertNotIn("NOT YET", rig.texts())
        rig.run(200)
        self.assertIn("NOT YET", rig.texts())

    def test_presses_reach_the_pi_as_actions(self):
        rig = Rig(self.main, fonts=True)
        rig.send(hu.screen_message(hu.screen_for(PROPOSAL)))
        rig.run(50)
        rig.press(Button.ACCEPT, 180)
        rig.press(Button.POWER, 2500)
        rig.press(Button.POWER, 4000)
        presses = [m for m in rig.received() if isinstance(m, Press)]
        self.assertEqual([(p.button, p.ms) for p in presses[:2]], [(Button.ACCEPT, 180), (Button.POWER, 2500)])
        self.assertEqual(len(presses), 3)
        self.assertGreaterEqual(presses[2].ms, hu.HOLD_MS)
        self.assertEqual([hu.action_for(PROPOSAL, p) for p in presses], [Action.ACCEPT, None, Action.SHUT_DOWN])
        self.assertIs(hu.action_for(COUNTDOWN, presses[1]), Action.CANCEL_COUNTDOWN)

    def test_garbage_and_split_lines(self):
        rig = Rig(self.main, fonts=True)
        rig.run(10)
        line = hu.encode(hu.screen_message(hu.screen_for(COUNTDOWN)))
        rig.unit.receive(b"\x00garbage\n" + line[:100], rig.now)
        rig.unit.receive(line[100:] + b'{"type":"lights"}\n', rig.now)
        rig.run(10)
        self.assertEqual(rig.texts().count("CANCEL"), 4)
        self.assertEqual([p.duty for p in rig.lights.pwms], [0, 0, 0, 0])

    def test_without_the_font_file_the_bitmap_font_draws_ascii(self):
        rig = Rig(self.main, fonts=False)
        rig.send(hu.screen_message(hu.screen_for(WATCHING)))
        rig.run(10)
        self.assertIn("146.840 -", rig.texts())

    def test_text_sits_on_its_baseline_at_the_design_size_and_spacing(self):
        rig = Rig(self.main, fonts=True)
        vector = rig.panel.vector
        screen = logic.parse_command(hu.encode(hu.screen_message(hu.screen_for(PROPOSAL))).strip())
        rig.panel.draw(screen)
        # the converted font file draws a 1000-unit em 1.3929 times too small
        want = [(text, x, baseline, round(size * 1.3929)) for _, x, baseline, text, size, _ in
                (op for op in logic.layout(screen, rig.panel.measure) if op[0] == "text")]
        self.assertEqual(vector.placed, want)
        self.assertIn(("147.250", hu.FREQUENCY, 109), [(text, y, size) for text, _, y, size in vector.placed])
        self.assertEqual((vector.letter_spacing, vector.word_spacing), (100, 100))

    def test_a_font_file_the_board_cannot_read_falls_back_to_the_bitmap_font(self):
        # set_font() returns False for it, and the board hangs if it then draws
        with mock.patch.object(FakeVector, "set_font", lambda self, path, size: False), \
                mock.patch.object(FakeVector, "text", side_effect=AssertionError("drew with no font")), \
                mock.patch.object(FakeVector, "measure_text", side_effect=AssertionError("measured with no font")):
            rig = Rig(self.main, fonts=True)
            rig.send(hu.screen_message(hu.screen_for(PROPOSAL)))
            rig.run(10)
        self.assertIn("147.250", rig.texts())

    def test_the_bench_buzzer_script_plays_each_rhythm(self):
        sleeps = []
        with mock.patch.dict(sys.modules, {"main": self.main}):
            sys.modules.pop("buzzer_test", None)
            import buzzer_test
        levels = []
        buzzer = types.SimpleNamespace(set=lambda on: levels.append(on))
        with mock.patch.object(buzzer_test, "time", types.SimpleNamespace(sleep_ms=sleeps.append)):
            buzzer_test.play(buzzer, (400, 150, 120, 150, 400))
        self.assertEqual(sleeps, [400, 150, 120, 150, 400])
        self.assertEqual(levels, [True, False, True, False, True, False])


if __name__ == "__main__":
    unittest.main()
