"""Tests for scout/config.py and pi/config.example.toml."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout.config import Config, ConfigError, load  # noqa: E402

EXAMPLE = ROOT / "pi" / "config.example.toml"


class ConfigTest(unittest.TestCase):
    def write(self, text):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
        tmp.write(text)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_missing_file_means_defaults(self):
        self.assertEqual(load(Path("/nonexistent/config.toml")), Config())

    def test_the_example_as_shipped_is_all_defaults(self):
        self.assertEqual(load(EXAMPLE), Config())

    def test_every_setting_in_the_example_is_a_real_one(self):
        uncommented = re.sub(r"^# (\w+ = .*?)(\s+#.*)?$", r"\1", EXAMPLE.read_text(), flags=re.M)
        cfg = load(self.write(uncommented))
        self.assertEqual(cfg.radio.civ_address, 0x8C)
        self.assertTrue(cfg.radio.civ_device.startswith("/dev/serial/by-id/"))

    def test_values_override_defaults(self):
        cfg = load(self.write("[sdr]\ngain_db = 30.0\n[proposer]\nhold_s = 10.0\n"))
        self.assertEqual((cfg.sdr.gain_db, cfg.proposer.hold_s, cfg.sdr.dwell_s), (30.0, 10.0, 1.0))

    def test_unknown_settings_and_sections_are_refused(self):
        for text, word in (("[sdr]\ngian_db = 30\n", "gian_db"), ("[radi0]\n", "radi0"), ("sdr = 3\n", "[sdr]"),
                           ("[sdr\n", "")):
            with self.assertRaisesRegex(ConfigError, re.escape(word)):
                load(self.write(text))


if __name__ == "__main__":
    unittest.main()
