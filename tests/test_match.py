"""Tests for scout/idconfirm/match.py: the rules that gate every tone write
(ISC-18, ISC-19, ISC-32). Every listing here is made up."""

from __future__ import annotations

import random
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import synth  # noqa: E402
from scout.idconfirm import callsign, ctcss, cw  # noqa: E402
from scout.idconfirm.match import Evidence, Verdict, confirm  # noqa: E402
from scout.listings import StoredListing  # noqa: E402
from scout.radio.driver import tune_request  # noqa: E402
from scout.radio.profile import ID_5100A  # noqa: E402

HZ = 147_250_000


def listing(id, callsign, tone_up, tone_down=None, output_hz=HZ):
    return StoredListing(callsign=callsign, output_hz=output_hz, input_hz=output_hz + 600_000, icom_mode="FM",
                         tone_up=tone_up, tone_down=tone_down, latitude=42.4, longitude=-123.3,
                         position_exact=True, location=f"Site {id}", county="Nowhere", state="OR",
                         modes="FM", dstar_repeater=None, dstar_gateway=None, id=id)


A = listing(1, "KX0AAA", "100.0")
B = listing(2, "KX0BBB", "123.0", "123.0")
SAME_TONE = listing(3, "KX0CCC", "100.0")
ELSEWHERE = listing(4, "KX0AAA", "100.0", output_hz=146_940_000)


def written_tone(match):
    """The CTCSS tone a tune request for the match would write, if any."""
    target = match.listing or match.listings[0]
    return tune_request(target, ID_5100A, match.tone_confirmed).ctcss_hz


class MatchTest(unittest.TestCase):
    def test_a_heard_callsign_confirms_its_listing_and_its_tone(self):
        m = confirm(HZ, [A, B], callsigns=["KX0AAA/R"])
        self.assertEqual((m.verdict, m.listing, m.evidence), (Verdict.CONFIRMED, A, {Evidence.CALLSIGN}))
        self.assertEqual(written_tone(m), 100.0)

    def test_a_frequency_match_alone_never_writes_a_tone(self):
        m = confirm(HZ, [A, ELSEWHERE])
        self.assertEqual((m.verdict, m.listings), (Verdict.UNCONFIRMED, (A,)))
        self.assertFalse(m.tone_confirmed)
        self.assertIsNone(written_tone(m))

    def test_shared_frequency_with_no_evidence_is_ambiguous_and_writes_no_tone(self):
        m = confirm(HZ, [A, B])
        self.assertEqual((m.verdict, set(m.listings)), (Verdict.AMBIGUOUS, {A, B}))
        self.assertIsNone(m.listing)
        self.assertFalse(m.tone_confirmed)

    def test_a_tone_that_tells_the_listings_apart_confirms_one(self):
        m = confirm(HZ, [A, B], tone_hz=123.0)
        self.assertEqual((m.verdict, m.listing, m.evidence), (Verdict.CONFIRMED, B, {Evidence.TONE}))
        self.assertEqual(written_tone(m), 123.0)

    def test_a_tone_both_listings_carry_stays_ambiguous(self):
        m = confirm(HZ, [A, SAME_TONE], tone_hz=100.0)
        self.assertEqual(m.verdict, Verdict.AMBIGUOUS)
        self.assertFalse(m.tone_confirmed)

    def test_a_downlink_tone_counts_and_a_measured_tone_within_1_hz_matches(self):
        downlink_only = listing(5, "KX0DDD", "D023", "131.8")
        self.assertEqual(confirm(HZ, [A, downlink_only], tone_hz=131.4).listing, downlink_only)

    def test_the_tone_confirms_a_lone_listing(self):
        m = confirm(HZ, [A], tone_hz=100.0)
        self.assertEqual(m.verdict, Verdict.CONFIRMED)
        self.assertTrue(m.tone_confirmed)

    def test_callsign_and_tone_together_pick_one_of_two_same_call_listings(self):
        twin = replace(B, id=6, callsign="KX0AAA")      # one call, two sites, two tones
        m = confirm(HZ, [A, twin], callsigns=["KX0AAA"], tone_hz=123.0)
        self.assertEqual((m.listing, m.evidence), (twin, {Evidence.CALLSIGN, Evidence.TONE}))

    def test_callsign_and_tone_pointing_at_different_listings_is_ambiguous(self):
        m = confirm(HZ, [A, B], callsigns=["KX0AAA"], tone_hz=123.0)
        self.assertEqual((m.verdict, set(m.listings)), (Verdict.AMBIGUOUS, {A, B}))
        self.assertFalse(m.tone_confirmed)

    def test_a_tone_the_listing_doesnt_list_disputes_its_tone(self):
        m = confirm(HZ, [A], callsigns=["KX0AAA"], tone_hz=146.2)
        self.assertEqual(m.verdict, Verdict.CONFIRMED)
        self.assertTrue(m.tone_disputed)
        self.assertIsNone(written_tone(m))

    def test_an_unlisted_callsign_is_ignored_and_the_tone_still_counts(self):
        m = confirm(HZ, [A, B], callsigns=["KX0ZZZ"], tone_hz=100.0)
        self.assertEqual((m.listing, m.evidence), (A, {Evidence.TONE}))

    def test_a_listing_without_a_callsign_can_only_be_confirmed_by_tone(self):
        nocall = listing(7, None, "88.5")
        self.assertEqual(confirm(HZ, [nocall], callsigns=["KX0AAA"]).verdict, Verdict.UNCONFIRMED)
        self.assertEqual(confirm(HZ, [nocall], tone_hz=88.5).listing, nocall)

    def test_listings_on_other_frequencies_are_never_matched(self):
        self.assertEqual(confirm(HZ, [ELSEWHERE], callsigns=["KX0AAA"]).listings, ())
        self.assertEqual(confirm(HZ, [], callsigns=["KX0AAA"], tone_hz=100.0).verdict, Verdict.UNCONFIRMED)


class FromAudioTest(unittest.TestCase):
    """The whole chain on synthetic audio: decoders, callsigns, matching, tune request."""

    def test_a_cw_id_confirms_one_of_two_listings_and_its_tone_is_written(self):
        rate, rng = 16000, random.Random(11)
        signal = synth.cw("KX0BBB/R", 20, 1000, rate, 3000, rng, jitter=0.1)
        seconds = len(signal) / rate
        audio = synth.pcm(signal, synth.tone(123.0, seconds, rate, 500), synth.noise(seconds, rate, 1000, rng),
                          rate=rate)
        heard_tone = ctcss.detect(audio)
        m = confirm(HZ, [A, B], callsigns=callsign.extract(cw.decode(audio).text), tone_hz=heard_tone.tone)
        self.assertEqual((m.listing, m.evidence), (B, {Evidence.CALLSIGN, Evidence.TONE}))
        self.assertEqual(written_tone(m), 123.0)

    def test_voice_with_no_id_and_no_tone_leaves_two_listings_ambiguous(self):
        rate = 16000
        audio = synth.pcm(synth.voice(8, rate, 3000, random.Random(12)), rate=rate)
        decoded = cw.decode(audio)
        m = confirm(HZ, [A, B], callsigns=callsign.extract(decoded.text) if decoded else [],
                    tone_hz=(t.tone if (t := ctcss.detect(audio)) else None))
        self.assertEqual(m.verdict, Verdict.AMBIGUOUS)
        self.assertIsNone(written_tone(m))


if __name__ == "__main__":
    unittest.main()
