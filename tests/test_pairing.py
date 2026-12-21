"""Tests for scout/pairing.py (ISC-78): one code per phone, and a key of its own."""

from __future__ import annotations

import io
import stat
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.pairing import LOCK_S, OFFER_S, Paired, Phones, main  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class PhonesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "data" / "phones"
        self.clock = Clock()
        self.phones = Phones(self.folder, self.clock)

    def paired(self, name: str) -> Paired:
        got = self.phones.pair(self.phones.offer(name))
        self.assertIsInstance(got, Paired)
        return got

    def test_a_code_pairs_one_phone_once(self):
        code = self.phones.offer("Pixel")
        self.assertRegex(code, r"^\d{6}$")
        got = self.phones.pair(code)
        self.assertEqual(got.name, "Pixel")
        self.assertTrue(self.phones.knows(got.key))
        self.assertEqual(self.phones.pair(code), "wrong")
        self.assertEqual([p.name for p in self.phones.phones()], ["Pixel"])

    def test_each_phone_has_its_own_key_and_removing_one_leaves_the_others(self):
        pixel, iphone = self.paired("Pixel"), self.paired("iPhone")
        self.assertNotEqual(pixel.key, iphone.key)
        self.assertTrue(self.phones.remove("pixel"))
        self.assertEqual((self.phones.knows(pixel.key), self.phones.knows(iphone.key)), (False, True))
        self.assertFalse(self.phones.remove("Pixel"))

    def test_another_process_sees_a_removal_at_once(self):  # the command line removes; the daemon checks
        pixel = self.paired("Pixel")
        Phones(self.folder).remove("Pixel")
        self.assertFalse(self.phones.knows(pixel.key))

    def test_a_code_is_good_for_ten_minutes(self):
        for late in (OFFER_S + 1, -60):          # -60: the Pi's clock went back since the code was made
            code = self.phones.offer("Pixel")
            phones = Phones(self.folder, self.clock, wall=lambda: time.time() + late)
            self.assertEqual(phones.pair(code), "wrong", late)
            self.assertEqual(phones.waiting(), [])
        code = self.phones.offer("Pixel")
        on_time = Phones(self.folder, self.clock, wall=lambda: time.time() + OFFER_S - 5)
        self.assertIsInstance(on_time.pair(code), Paired)

    def test_five_wrong_codes_lock_pairing_for_ten_minutes_then_the_code_still_works(self):
        code = self.phones.offer("Pixel")
        self.assertEqual([self.phones.pair("000000") for _ in range(5)], ["wrong"] * 5)
        self.assertEqual(self.phones.pair(code), "locked")
        self.assertAlmostEqual(self.phones.locked_for(), LOCK_S)
        self.clock.t += LOCK_S
        self.assertIsInstance(self.phones.pair(code), Paired)
        self.assertEqual(self.phones.locked_for(), 0.0)

    def test_wrong_codes_spread_over_more_than_ten_minutes_never_lock(self):
        for _ in range(10):
            self.assertEqual(self.phones.pair("000000"), "wrong")
            self.clock.t += LOCK_S / 4
        self.paired("Pixel")

    def test_anything_but_six_digits_is_wrong_and_reaches_no_file(self):
        self.folder.mkdir(parents=True)
        (self.folder / "123456").write_text("Pixel")    # beside offers/, not in it: never a code
        for code in (None, "", "12345", "1234567", "../123456", "12345a", "123456"):
            self.assertEqual(Phones(self.folder).pair(code), "wrong", code)
        self.assertTrue((self.folder / "123456").exists())
        self.assertEqual(self.phones.phones(), [])

    def test_the_pi_keeps_only_a_hash_of_each_key_readable_by_its_owner_only(self):
        waiting = self.phones.offer("Pixel")
        self.assertEqual(stat.S_IMODE((self.folder / "offers" / waiting).stat().st_mode), 0o600)
        got = self.phones.pair(waiting)
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)
        (record,) = self.folder.glob("*.json")
        self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
        self.assertNotIn(got.key, record.read_text())
        self.assertGreaterEqual(len(got.key), 40)    # 32 random bytes

    def test_a_paired_name_gets_no_new_code_until_its_phone_is_removed(self):
        self.paired("Pixel")
        with self.assertRaisesRegex(ValueError, "already paired"):
            self.phones.offer("PIXEL")
        self.phones.remove("Pixel")
        self.paired("Pixel")

    def test_a_new_code_for_a_name_ends_the_one_still_waiting(self):
        first = self.phones.offer("Pixel")
        second = self.phones.offer("Pixel")
        self.assertEqual(self.phones.pair(first), "wrong")
        self.assertEqual(self.phones.pair(second).name, "Pixel")

    def test_names(self):
        for bad in ("", "   ", "x" * 41, "bell\x07"):
            with self.assertRaises(ValueError, msg=bad):
                self.phones.offer(bad)
        self.assertEqual(self.paired("  Jet's   Pixel ").name, "Jet's Pixel")

    def test_a_damaged_phone_file_pairs_nothing_and_the_others_still_tune(self):
        pixel = self.paired("Pixel")
        (self.folder / "broken.json").write_text("{not json")
        with self.assertLogs("scout.pairing", "WARNING"):
            self.assertTrue(self.phones.knows(pixel.key))
        self.assertFalse(self.phones.knows(""))
        self.assertFalse(self.phones.knows(None))


class CommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.phones = Phones(Path(tmp.name) / "phones")

    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main(list(args), self.phones)
        return status, out.getvalue(), err.getvalue()

    def test_new_list_and_remove(self):
        status, out, _ = self.run_main("new", "Jet's", "Pixel")
        code = out.splitlines()[0]
        self.assertEqual(status, 0)
        self.assertRegex(code, r"^\d{6}$")
        self.assertIn("within 10 minutes", out)
        self.assertEqual(self.run_main("list")[1], "No phones are paired.\nCodes not used yet:\n  Jet's Pixel, 10 min left\n")
        self.phones.pair(code)
        listed = self.run_main("list")[1]
        self.assertRegex(listed, r"^Paired phones:\n  Jet's Pixel, paired \d{4}-\d\d-\d\d\n$")
        self.assertNotIn(code, listed)
        self.assertEqual(self.run_main("remove", "jet's", "pixel")[:2], (0, "jet's pixel can't tune any more.\n"))
        self.assertEqual(self.run_main("list")[1], "No phones are paired.\n")

    def test_refusals(self):
        self.assertEqual(self.run_main("remove", "Nobody")[0], 1)
        self.assertEqual(self.run_main()[0], 2)
        self.assertEqual(self.run_main("new")[0], 2)
        self.run_main("new", "Pixel")
        self.phones.pair(self.phones.offer("Pixel"))
        status, _, err = self.run_main("new", "Pixel")
        self.assertEqual(status, 1)
        self.assertIn("remove it first: python3 -m scout.pairing remove Pixel", err)


if __name__ == "__main__":
    unittest.main()
