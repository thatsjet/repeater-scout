"""Tests for scout/idconfirm/ctcss.py (ISC-17) on synthetic audio."""

from __future__ import annotations

import random
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import synth  # noqa: E402
from scout.idconfirm import ctcss  # noqa: E402
from scout.idconfirm.audio import UnsupportedWav, read_wav  # noqa: E402


class CtcssTest(unittest.TestCase):
    def assertTone(self, audio, true_hz, standard):
        got = ctcss.detect(audio)
        self.assertIsNotNone(got, f"no tone found for {true_hz}")
        self.assertEqual(got.tone, standard)
        self.assertLessEqual(abs(got.hz - true_hz), 1.0)
        return got

    def test_every_standard_tone_at_16_khz(self):
        for hz in ctcss.TONES:
            rng = random.Random(hz)
            audio = synth.pcm(synth.tone(hz, 3, 16000, 500, phase=rng.random() * 6),
                              synth.noise(3, 16000, 2000, rng), rate=16000)
            self.assertTone(audio, hz, hz)

    def test_the_closest_tones_apart_at_24_khz(self):
        for hz in (67.0, 69.3, 71.9, 159.8, 162.2, 165.5, 167.9, 250.3, 254.1):
            rng = random.Random(hz)
            audio = synth.pcm(synth.tone(hz, 3, 24000, 500), synth.noise(3, 24000, 2000, rng), rate=24000)
            self.assertTone(audio, hz, hz)

    def test_an_off_frequency_encoder_is_measured_within_1_hz(self):
        rng = random.Random(1)
        audio = synth.pcm(synth.tone(100.6, 6, 16000, 600), synth.voice(6, 16000, 3000, rng, highpass=True),
                          rate=16000)
        got = self.assertTone(audio, 100.6, 100.0)
        self.assertAlmostEqual(got.hz, 100.6, delta=0.2)

    def test_a_tone_23_db_under_a_repeaters_voice(self):
        for rate in (16000, 24000):
            for seed in range(3):
                rng = random.Random(seed)
                audio = synth.pcm(synth.tone(136.5, 8, rate, 600),
                                  synth.voice(8, rate, 6000, rng, highpass=True), rate=rate)
                got = self.assertTone(audio, 136.5, 136.5)
                self.assertGreaterEqual(got.confidence, 0.5)

    def test_voice_alone_reports_no_tone(self):
        # Unfiltered voice puts its pitch in the CTCSS band; some of these
        # speakers barely move off a standard tone.
        for seed, pitch, glide in ((1, 120, 0.15), (2, 95, 0.15), (3, 210, 0.15), (4, 110.9, 0.03),
                                   (5, 88.5, 0.01), (6, 203.5, 0.03), (7, 151.4, 0.02)):
            audio = synth.pcm(synth.voice(10, 16000, 3000, random.Random(seed), pitch_hz=pitch, glide=glide),
                              rate=16000)
            self.assertIsNone(ctcss.detect(audio), f"voice at {pitch} Hz read as a tone")

    def test_noise_and_silence_report_no_tone(self):
        for seed in range(20):
            self.assertIsNone(ctcss.detect(synth.pcm(synth.noise(2, 16000, 3000, random.Random(seed)), rate=16000)))
        self.assertIsNone(ctcss.detect(synth.pcm(synth.silence(5, 16000), rate=16000)))

    def test_two_tones_at_once_report_no_tone(self):
        audio = synth.pcm(synth.tone(100.0, 5, 16000, 500), synth.tone(123.0, 5, 16000, 450),
                          synth.noise(5, 16000, 1000, random.Random(1)), rate=16000)
        self.assertIsNone(ctcss.detect(audio))

    def test_under_2_s_is_too_short_to_tell(self):
        self.assertIsNone(ctcss.detect(synth.pcm(synth.tone(100.0, 1.5, 16000, 3000), rate=16000)))

    def test_reads_a_wav_file(self):
        audio = synth.pcm(synth.tone(88.5, 3, 24000, 800), synth.noise(3, 24000, 1000, random.Random(1)), rate=24000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hearing.wav"
            synth.write_wav(audio, path)
            back = read_wav(path)
        self.assertEqual((back.rate, back.samples), (audio.rate, audio.samples))
        self.assertTone(back, 88.5, 88.5)

    def test_refuses_a_stereo_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stereo.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\0" * 400)
            with self.assertRaises(UnsupportedWav):
                read_wav(path)

    def test_a_10_s_clip_takes_under_a_tenth_of_real_time(self):
        rng = random.Random(9)
        audio = synth.pcm(synth.tone(136.5, 10, 24000, 600), synth.voice(10, 24000, 3000, rng, highpass=True),
                          rate=24000)
        elapsed = min(_timed(ctcss.detect, audio) for _ in range(3))
        self.assertLess(elapsed, 1.0)


def _timed(fn, *args) -> float:
    start = time.perf_counter()
    fn(*args)
    return time.perf_counter() - start


if __name__ == "__main__":
    unittest.main()
