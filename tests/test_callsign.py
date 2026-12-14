"""Tests for scout/idconfirm/callsign.py. Every callsign here is made up."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.idconfirm.callsign import base, extract  # noqa: E402


class ExtractTest(unittest.TestCase):
    def test_written_callsigns(self):
        self.assertEqual(extract("KX0ABC"), ["KX0ABC"])
        self.assertEqual(extract("This is KX7IY/R, the Grants Pass repeater."), ["KX7IY"])
        self.assertEqual(extract("kx0abc portable"), ["KX0ABC"])
        self.assertEqual(extract("VE7/KX0ABC"), ["KX0ABC"])

    def test_spoken_forms_whisper_writes(self):
        for text in ("K X 7 I Y", "K-X-7-I-Y", "K.X.7.I.Y.", "Kilo X-ray Seven India Yankee.",
                     "kilo xray seven india yankee", "Kilo, X ray, 7, India, Yankee", "KX7 IY",
                     "K X seven I Y slash R", "This is kilo x-ray seven india yankee repeater"):
            with self.subTest(text=text):
                self.assertIn("KX7IY", extract(text))

    def test_what_whisper_tiny_en_wrote_for_spoken_ids(self):
        # whisper-cli 1.9.5 with ggml-tiny.en, transcribing macOS `say` speaking made-up IDs.
        for text, call in (("This is kilo x-ray 0 alpha bravo Charlie repeater.", "KX0ABC"),
                           ("KX7, IY repeater.", "KX7IY"),
                           ("This is the KX7IY repeater in Grant's Pass.", "KX7IY"),
                           ("Kilo X-Ray Niner, Zulu Zulu.", "KX9ZZ"),
                           ("W7 ABC.", "W7ABC"),
                           ("Kilo X-Ray 7, India Yankee/R.", "KX7IY")):
            with self.subTest(text=text):
                self.assertEqual(extract(text)[0], call)

    def test_mixed_letters_and_number_words(self):
        self.assertIn("W7ABC", extract("W seven ABC"))
        self.assertIn("KX9ZZ", extract("K X niner Z Z"))
        self.assertIn("KX0ZZ", extract("Kilo X-ray zero Zulu Zulu"))

    def test_cw_decoder_output(self):
        self.assertEqual(extract("KX0ABC/R"), ["KX0ABC"])
        self.assertIn("KX0ABC", extract("DE KX0ABC/R PL 100"))
        self.assertIn("KX0AB", extract("KX0AB R"))   # a word space before the indicator
        self.assertNotIn("KX0ABC", extract("KX0A*C/R"))   # an unreadable character breaks it

    def test_the_first_reading_is_the_whole_spoken_callsign(self):
        self.assertEqual(extract("This is K X zero A B C repeater")[0], "KX0ABC")
        self.assertEqual(extract("W seven A B C"), ["W7ABC", "W7AB", "W7A"])

    def test_two_callsigns_in_one_transcript(self):
        found = extract("KX0ABC from KX7IY, go ahead")
        self.assertLess(found.index("KX0ABC"), found.index("KX7IY"))

    def test_ordinary_words_and_numbers_are_not_callsigns(self):
        for text in ("", "This is a test of the repeater.", "146.940 minus, PL 100.0",
                     "meet at 7 PM on 2 meters", "It's 73 from me", "TTTTOG O O *"):
            with self.subTest(text=text):
                self.assertEqual(extract(text), [])

    def test_a_spoken_callsign_after_a_word_is_still_found(self):
        self.assertIn("KX0ABC", extract("a K X zero A B C"))
        self.assertIn("KX0ABC", extract("I'm Mike, KX0ABC"))


class BaseTest(unittest.TestCase):
    def test_base_callsigns(self):
        self.assertEqual(base("KX0ABC"), "KX0ABC")
        self.assertEqual(base("kx0abc/r"), "KX0ABC")
        self.assertEqual(base("VE7/KX0ABC/P"), "KX0ABC")
        self.assertIsNone(base("NOCALL"))
        self.assertIsNone(base(""))


if __name__ == "__main__":
    unittest.main()
