"""Tests for scout/pairing.py (ISC-78)."""

from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.pairing import LOCK_S, Pairing, load_or_create  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class CodeFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "data" / "pair_code"

    def test_made_once_six_digits_readable_only_by_its_owner(self):
        code = load_or_create(self.path)
        self.assertRegex(code, r"^\d{6}$")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(load_or_create(self.path), code)

    def test_a_damaged_file_gets_a_new_code(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("12ab\n")
        self.assertRegex(load_or_create(self.path), r"^\d{6}$")


class CheckTest(unittest.TestCase):
    def test_right_and_wrong(self):
        p = Pairing("123456")
        self.assertEqual([p.check(c) for c in ("123456", "123457", None, "")], ["ok", "wrong", "wrong", "wrong"])

    def test_five_wrong_lock_for_ten_minutes_then_unlock(self):
        clock = Clock()
        p = Pairing("123456", clock)
        self.assertEqual([p.check("000000") for _ in range(5)], ["wrong"] * 5)
        self.assertEqual(p.check("123456"), "locked")
        self.assertAlmostEqual(p.locked_for(), LOCK_S)
        clock.t += LOCK_S
        self.assertEqual((p.check("123456"), p.locked_for()), ("ok", 0.0))

    def test_wrong_codes_spread_over_more_than_ten_minutes_never_lock(self):
        clock = Clock()
        p = Pairing("123456", clock)
        for _ in range(10):
            self.assertEqual(p.check("000000"), "wrong")
            clock.t += LOCK_S / 4
        self.assertEqual(p.check("123456"), "ok")

    def test_the_right_code_clears_earlier_wrong_ones(self):
        p = Pairing("123456", Clock())
        for _ in range(4):
            p.check("000000")
        p.check("123456")
        self.assertEqual([p.check("000000") for _ in range(4)], ["wrong"] * 4)
        self.assertEqual(p.check("123456"), "ok")


if __name__ == "__main__":
    unittest.main()
