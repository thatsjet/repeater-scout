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
        uncommented = re.sub(r"^# (\w+ = .*?)([ \t]+#.*)?$", r"\1", EXAMPLE.read_text(), flags=re.M)
        cfg = load(self.write(uncommented))
        self.assertEqual(cfg.radio.civ_address, 0x88)
        self.assertTrue(cfg.radio.model)
        self.assertTrue(cfg.radio.device.startswith("/dev/serial/by-id/"))

    def test_values_override_defaults(self):
        cfg = load(self.write("[sdr]\ngain_db = 30.0\n[proposer]\nhold_s = 10.0\n"))
        self.assertEqual((cfg.sdr.gain_db, cfg.proposer.hold_s, cfg.sdr.dwell_s), (30.0, 10.0, 1.0))

    def test_the_time_zone_follows_the_gps_unless_told_not_to(self):
        self.assertTrue(load(self.write("")).gps.set_time_zone)
        self.assertFalse(load(self.write("[gps]\nset_time_zone = false\n")).gps.set_time_zone)
        with self.assertRaisesRegex(ConfigError, "set_time_zone must be true or false"):
            load(self.write('[gps]\nset_time_zone = "America/Denver"\n'))

    def test_the_calling_frequencies_are_the_operators_to_choose(self):
        self.assertEqual(load(self.write("")).phoneview.calling_mhz, (146.52, 446.0))
        self.assertEqual(load(self.write("[phoneview]\ncalling_mhz = [145.500, 433]\n")).phoneview.calling_mhz, (145.5, 433.0))
        self.assertEqual(load(self.write("[phoneview]\ncalling_mhz = []\n")).phoneview.calling_mhz, ())
        for wrong in ("146.52", '["146.52"]', "[146520000]", "[true]", "[0]"):
            with self.assertRaisesRegex(ConfigError, "calling_mhz must be a list in MHz"):
                load(self.write(f"[phoneview]\ncalling_mhz = {wrong}\n"))

    def test_the_radio_by_model_and_device(self):
        cfg = load(self.write('[radio]\nmodel = "ID-52A/E PLUS"\ndevice = "bluetooth:AA:BB:CC:DD:EE:FF"\n'))
        self.assertEqual((cfg.radio.model, cfg.radio.device, cfg.radio.baud),
                         ("ID-52A/E PLUS", "bluetooth:AA:BB:CC:DD:EE:FF", None))
        self.assertEqual(load(self.write("[radio]\nmodel = 3093\n")).radio.model, "3093")

    def test_a_file_that_still_chooses_a_band_is_told_to_select_it_on_the_radio(self):
        for line in ('tune_band = "Sub"', 'tune_band = "Main"', 'accept_tunes = "B"'):
            key = line.split()[0]
            with self.assertRaisesRegex(ConfigError, f"{key} is gone: select the band you want tuned on the radio, "
                                                     "then press Tune radio"):
                load(self.write(f"[radio]\n{line}\n"))

    def test_mistakes_about_the_radio_are_named(self):
        for text, word in (('device = "bluetooth:AA:BB"', "device"), ('device = "bluetooth:"', "device"),
                           ("device = 3", "device"), ("model = true", "model"), ('model = ""\ndevice = "/dev/x"', "model"),
                           ('baud = "fast"', "baud"), ("baud = 0", "baud"), ("civ_address = 0xE0", "civ_address"),
                           ('profile = "x"', "profile"), ('civ_device = "/dev/x"', "civ_device")):
            with self.assertRaisesRegex(ConfigError, word):
                load(self.write(f"[radio]\n{text}\n"))

    def test_a_bench_position_is_a_latitude_and_longitude(self):
        self.assertEqual(Config().gps.bench_position, ())
        self.assertEqual(load(self.write("[gps]\nbench_position = [40, -105.25]\n")).gps.bench_position, (40.0, -105.25))
        for bad in ("[40.0]", "[95.0, 0.0]", "[40.0, -190.0]", '["40", "-105"]', "[true, false]", "[1.0, 2.0, 3.0]"):
            with self.assertRaisesRegex(ConfigError, r"bench_position must be \[latitude, longitude\]"):
                load(self.write(f"[gps]\nbench_position = {bad}\n"))

    def test_unknown_settings_and_sections_are_refused(self):
        for text, word in (("[sdr]\ngian_db = 30\n", "gian_db"), ("[radi0]\n", "radi0"), ("sdr = 3\n", "[sdr]"),
                           ("[sdr\n", "")):
            with self.assertRaisesRegex(ConfigError, re.escape(word)):
                load(self.write(text))


if __name__ == "__main__":
    unittest.main()
