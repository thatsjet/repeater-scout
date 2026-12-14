"""Tests for scout/idconfirm/cw.py (ISC-15) on synthetic audio."""

from __future__ import annotations

import random
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import synth  # noqa: E402
from scout.idconfirm import callsign, cw  # noqa: E402

ID = "KX0ABC/R"


def keyed(text, wpm, hz, rate, seed, noise_rms=2000.0, jitter=0.15):
    rng = random.Random(seed)
    signal = synth.cw(text, wpm, hz, rate, 3000, rng, jitter=jitter)
    return synth.pcm(signal, synth.noise(len(signal) / rate, rate, noise_rms, rng), rate=rate)


class CwTest(unittest.TestCase):
    def test_reads_an_id_at_repeater_speeds_tones_and_rates(self):
        for rate in (16000, 24000):
            for wpm in (15, 20, 25):
                for hz in (450, 800, 1150):
                    with self.subTest(rate=rate, wpm=wpm, hz=hz):
                        got = cw.decode(keyed(ID, wpm, hz, rate, seed=wpm + hz + rate))
                        self.assertIsNotNone(got)
                        self.assertIn(ID, got.text)
                        self.assertAlmostEqual(got.wpm, wpm, delta=0.1 * wpm)
                        self.assertAlmostEqual(got.tone_hz, hz, delta=10)

    def test_reads_every_letter_digit_and_the_slash(self):
        text = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG 0123456789/"
        self.assertEqual(cw.decode(keyed(text, 20, 700, 16000, seed=1, jitter=0.1)).text, text)

    def test_ids_of_only_dashes_or_only_dots(self):
        # Every mark is the same length, so only the gaps give the dot away.
        for text in ("MOTO 0", "5 EISH 5"):
            self.assertEqual(cw.decode(keyed(text, 18, 800, 16000, seed=2, jitter=0.1)).text, text)

    def test_an_id_after_voice_and_over_a_ctcss_tone(self):
        rate, rng = 16000, random.Random(3)
        signal = synth.voice(4, rate, 3000, rng, highpass=True) + synth.cw(ID, 20, 900, rate, 1500, rng, jitter=0.1)
        seconds = len(signal) / rate
        audio = synth.pcm(signal, synth.tone(100.0, seconds, rate, 600), synth.noise(seconds, rate, 500, rng),
                          rate=rate)
        self.assertIn("KX0ABC", callsign.extract(cw.decode(audio).text))

    def test_audio_without_cw_yields_no_callsign(self):
        rate = 16000
        clips = [synth.pcm(synth.voice(8, rate, 3000, random.Random(s), highpass=bool(s % 2)), rate=rate)
                 for s in range(8)]
        clips += [synth.pcm(synth.noise(8, rate, 3000, random.Random(s)), rate=rate) for s in range(3)]
        clips.append(synth.pcm(synth.silence(3, rate), rate=rate))
        for clip in clips:
            got = cw.decode(clip)
            self.assertTrue(got is None or not callsign.extract(got.text), got)

    def test_a_10_s_clip_takes_under_a_tenth_of_real_time(self):
        rate, rng = 24000, random.Random(4)
        signal = (synth.cw(f"{ID} {ID}", 15, 800, rate, 3000, rng, jitter=0.1) + synth.silence(10, rate))[:10 * rate]
        audio = synth.pcm(signal, synth.noise(10, rate, 1000, rng), rate=rate)
        start = time.perf_counter()
        self.assertIn(ID, cw.decode(audio).text)
        self.assertLess(time.perf_counter() - start, 1.0)


if __name__ == "__main__":
    unittest.main()
