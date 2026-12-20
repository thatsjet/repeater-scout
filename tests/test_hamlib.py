"""Tests for the shared radio driver (ISC-83): what Hamlib says about each
radio, against output captured from Hamlib 4.7.2; the driver end to end with a
stand-in rigctld run as a real program; and, where the real Hamlib 4.7 is
installed, with that, its own simulated radio and the CI-V simulator."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout.config import Config, ConfigError  # noqa: E402
from scout.radio import choose, models  # noqa: E402
from scout.radio.civ_sim import Band, CivSimulator  # noqa: E402
from scout.radio.driver import Band as Which  # noqa: E402
from scout.radio.driver import MovedOff, NoReply, RadioBusy, RadioError, TuneRequest  # noqa: E402
from scout.radio.hamlib import HamlibDriver  # noqa: E402
from scout.radio.profile import ID_5100A  # noqa: E402
from scout.radio.rigctld import Command  # noqa: E402
from scout.subband import Outcome, SubBandController  # noqa: E402
from scout.supervisor import ModeSupervisor  # noqa: E402
from tests.fake_rigctld import FIXTURES, band, radio, save  # noqa: E402

FM_TONE = TuneRequest(147_320_000, 147_920_000, "FM", ctcss_hz=100.0, label="147.320+ Testville")
NARROW = TuneRequest(444_500_000, 449_500_000, "FM-N", ctcss_hz=136.5)
MINUS = TuneRequest(146_940_000, 146_340_000, "FM", ctcss_hz=103.5)
NO_TONE = TuneRequest(146_960_000, 146_960_000, "FM")
DCS = TuneRequest(444_500_000, 449_500_000, "FM", dcs_code="023")
EVERY_KIND = (FM_TONE, NARROW, MINUS, NO_TONE, DCS)

CALLING = band(146_520_000)
DSTAR_BAND = band(446_000_000, mode="D-STAR", width=6000, TSQL=1)
ID_52, TM_V71, FT_818, DUMMY = 3093, 2035, 1041, 1


def about(number: int) -> models.Capabilities:
    return models.parse_capabilities((FIXTURES / f"caps_{number}.txt").read_text())


class Bench:
    """A folder with the stand-in programs in bin/ and a radio in radio.json."""

    def __init__(self, test: unittest.TestCase, state: dict):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name) / "bin"
        self.bin.mkdir()
        for name in ("rigctl", "rigctld"):
            script = self.bin / name
            script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT}/tests/fake_rigctld.py" {name} "$@"\n')
            script.chmod(0o755)
        self.path = Path(tmp.name) / "radio.json"
        self.state = state

    @property
    def state(self) -> dict:
        return json.loads(self.path.read_text())

    @state.setter
    def state(self, state: dict) -> None:
        save(self.path, state)

    def change(self, **settings) -> None:
        self.state = self.state | settings

    def change_band(self, name: str, **settings) -> None:
        state = self.state
        state["bands"][name] |= settings
        self.state = state

    @property
    def sent(self) -> list[tuple[str, str]]:
        """Every line rigctld received, with the band selected at the time."""
        log = Path(f"{self.path}.log")
        return [tuple(line.split("\t")) for line in log.read_text().splitlines()] if log.exists() else []

    @property
    def starts(self) -> list[str]:
        return Path(f"{self.path}.starts").read_text().splitlines()

    def written_to(self, name: str) -> list[str]:
        """Every line that could change a setting while that band was selected."""
        return [line for selected, line in self.sent if selected == name and line[1] in "FMROCDU"]

    def driver(self, number: int, tunes: Which = Which.B, **settings) -> HamlibDriver:
        quick = {"reply_timeout": 0.6, "first_reply_timeout": 5.0, "retry_s": (0.1,)}
        return HamlibDriver(about(number), str(self.bin / "rigctld"), str(self.path), tunes, **(quick | settings))


async def until(driver: HamlibDriver, up: bool = True, tries: int = 400):
    """Polls until the link is up, or down."""
    for _ in range(tries):
        state = await driver.poll()
        if state.link_up is up:
            return state
        await asyncio.sleep(0.02)
    raise AssertionError(f"the link never went {'up' if up else 'down'}")


def drive(driver: HamlibDriver, scenario):
    """Runs scenario(driver) once the radio answers, and returns its result."""
    async def go():
        try:
            await until(driver)
            return await scenario(driver)
        finally:
            await driver.close()
    return asyncio.run(go())


def tune(*requests):
    async def scenario(driver):
        for request in requests:
            await driver.tune(request)
        return await driver.poll()
    return scenario


def refused(request, error=RadioError):
    async def scenario(driver):
        try:
            await driver.tune(request)
        except error as e:
            return e
        raise AssertionError("tune didn't refuse")
    return scenario


class ModelsTest(unittest.TestCase):
    LISTED = models.parse_list((FIXTURES / "models.txt").read_text())

    def test_a_model_is_found_by_name_in_any_case_or_by_number(self):
        for wanted, number in (("ID-52A/E PLUS", 3093), ("id-52a/e plus", 3093), ("Icom ID-52A/E Plus", 3093),
                               ("3093", 3093), ("tm-v71(a)", 2035), ("Quisk", 10), ("NRD-545 DSP", 6007)):
            self.assertEqual(models.find(self.LISTED, wanted).number, number, wanted)

    def test_an_unknown_model_names_the_close_ones(self):
        for wanted, close in (("TM-V71", "TM-V71(A)"), ("ID-52A", "ID-52A/E PLUS"), ("ID52A/E PLUS", "ID-52A/E PLUS"),
                              ("FT818", "FT-818")):
            with self.assertRaisesRegex(models.ModelError, re.escape(close)):
                models.find(self.LISTED, wanted)
        with self.assertRaisesRegex(models.ModelError, "rigctl -l"):
            models.find(self.LISTED, "zzzzzz")

    def test_a_name_two_radios_share_asks_for_the_number(self):
        twins = (models.Listed(8001, "Acme", "SW/FM Radio"), models.Listed(9001, "Other", "SW/FM radio"))
        with self.assertRaisesRegex(models.ModelError, "8001.*9001"):
            models.find(twins, "sw/fm radio")
        self.assertEqual(models.find(twins, "Acme SW/FM Radio").number, 8001)

    def test_the_profile_is_the_us_part_of_what_it_transmits_fm_on(self):
        self.assertEqual(about(ID_52).profile.name, "Icom ID-52A/E PLUS")
        self.assertEqual(about(ID_52).profile.bands_hz, ((144_000_000, 148_000_000), (430_000_000, 450_000_000)))
        self.assertEqual(about(DUMMY).profile.bands_hz, models.US_BANDS_HZ)

    def test_modes_are_fm_and_narrow_fm_where_the_radio_has_it_never_dstar(self):
        self.assertEqual([about(n).profile.modes for n in (ID_52, TM_V71, FT_818)],
                         [("FM", "FM-N"), ("FM", "FM-N"), ("FM",)])

    def test_a_second_band_is_only_claimed_for_two_receivers(self):
        self.assertEqual({n: about(n).one_band for n in (ID_52, 3072, TM_V71, FT_818, 2046)},
                         {ID_52: False, 3072: False, TM_V71: False, FT_818: True, 2046: True})
        as_icom = replace(about(TM_V71), number=3090)      # the IC-905: VHF and up, and A and B on one receiver
        self.assertTrue(as_icom.one_band)

    def test_a_radio_that_cant_be_put_on_a_repeater_says_what_it_lacks(self):
        self.assertEqual([about(n).lacks for n in (ID_52, TM_V71, FT_818, DUMMY)], [()] * 4)
        self.assertEqual(about(2046).lacks, ("a way to set the offset direction", "a way to set the offset",
                                             "a way to set a CTCSS tone"))

    def test_output_that_isnt_a_radio_is_a_clear_error(self):
        with self.assertRaises(models.ModelError):
            models.parse_capabilities("Unknown rig num 99999, or initialization error.\n")


class ChooseTest(unittest.TestCase):
    """From the config to a radio (ISC-67, ISC-83, ISC-84)."""

    def config(self, **settings) -> Config:
        self.bench = Bench(self, radio(CALLING, DSTAR_BAND))
        cfg = Config()
        return replace(cfg, radio=replace(cfg.radio, **settings),
                       paths=replace(cfg.paths, hamlib_bin=str(self.bench.bin)))

    def test_the_default_is_the_id_5100a_in_collect_mode(self):
        self.assertEqual(choose.radio(Config()), (ID_5100A, None))

    def test_the_operator_picks_the_band_for_any_radio(self):
        for model in ("ID-5100A", "ID-52A/E PLUS", "2035"):
            for setting, tunes in (("B", Which.B), ("A", Which.A)):
                _, driver = choose.radio(self.config(model=model, device="/dev/x", accept_tunes=setting))
                self.assertIs(driver.tunes, tunes, (model, setting))

    def test_a_radio_with_one_receiver_has_that_one_tuned(self):
        _, driver = choose.radio(self.config(model="FT-818", device="/dev/x", accept_tunes="B"))
        self.assertIsNone(driver.tunes)

    def test_with_no_device_a_hamlib_radio_still_sets_the_profile(self):
        profile, driver = choose.radio(self.config(model="FT-818"))
        self.assertEqual((profile.name, profile.modes, driver), ("Yaesu FT-818", ("FM",), None))

    def test_an_unsupported_radio_is_named_once_with_what_it_lacks(self):
        with self.assertLogs("scout.radio.choose", logging.WARNING) as logs:
            profile, driver = choose.radio(self.config(model="PT-8000A", device="/dev/x"))
        self.assertIsNone(driver)
        self.assertEqual(profile.name, "Hilberling PT-8000A")
        [line] = logs.output
        for words in ("Hilberling PT-8000A", "offset direction", "CTCSS tone", "collect mode"):
            self.assertIn(words, line)

    def test_config_mistakes_are_config_errors(self):
        for settings, words in (({"model": "TM-V71"}, "TM-V71(A)"), ({"model": "ID-5100"}, "id-5100a"),
                                ({"model": "FT-818", "civ_address": 0x8C}, "civ_address"),
                                ({"model": "id-5100a", "device": "/dev/x", "baud": 1200}, "1200"),
                                ({"model": "id-5100a", "device": "bluetooth:AA:BB:CC:DD:EE:FF"}, "Bluetooth")):
            with self.assertRaisesRegex(ConfigError, re.escape(words)):
                choose.radio(self.config(**settings))

    def test_hamlib_missing_says_how_to_get_it(self):
        cfg = Config()
        cfg = replace(cfg, radio=replace(cfg.radio, model="TM-V71(A)"),
                      paths=replace(cfg.paths, hamlib_bin="/nonexistent"))
        with unittest.mock.patch.object(shutil, "which", return_value=None):
            with self.assertRaisesRegex(ConfigError, "hamlib-setup.sh"):
                choose.radio(cfg)


class TuneTest(unittest.TestCase):
    def test_b_gets_the_repeater_and_a_is_left_alone(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        state = drive(bench.driver(ID_52), tune(FM_TONE))
        after = bench.state
        got = after["bands"]["Sub"]
        self.assertEqual({k: got[k] for k in ("freq", "mode", "shift", "offset", "ctcss", "TONE", "TSQL")},
                         {"freq": 147_320_000, "mode": "FM", "shift": "+", "offset": 600_000, "ctcss": 1000,
                          "TONE": 1, "TSQL": 0})
        self.assertEqual((after["selected"], after["bands"]["Main"]), ("Main", CALLING))
        self.assertEqual(bench.written_to("Main"), [])
        self.assertEqual((state.main_hz, state.tuned_hz, state.transmitting), (146_520_000, 147_320_000, False))

    def test_two_tunes_in_a_row_land_on_the_chosen_band_whichever_one_youre_on(self):  # ISC-84, ISC-31
        """On a radio that can't say which band is selected, and on one that can."""
        bands = (band(146_520_000, TONE=1, ctcss=770), dict(DSTAR_BAND))
        for number, names, reports in ((ID_52, ("Main", "Sub"), False), (TM_V71, ("VFOA", "VFOB"), True)):
            for tunes, tuned, other in ((Which.B, names[1], names[0]), (Which.A, names[0], names[1])):
                for on in names:
                    before = radio(*bands, names=names, selected=on, reports_band=reports)
                    bench = Bench(self, before)
                    drive(bench.driver(number, tunes), tune(FM_TONE, MINUS))
                    after, case = bench.state, (number, tunes, on)
                    self.assertEqual((after["bands"][tuned]["freq"], after["bands"][tuned]["ctcss"]), (146_940_000, 1035), case)
                    self.assertEqual(after["bands"][other], before["bands"][other], case)
                    self.assertEqual(bench.written_to(other), [], case)
                    self.assertEqual(after["selected"], on, case)

    def test_bands_set_alike_leave_you_where_your_frequency_still_is(self):
        for tunes, tuned, other in ((Which.B, "Sub", "Main"), (Which.A, "Main", "Sub")):
            for on in ("Main", "Sub"):
                bench = Bench(self, radio(CALLING, dict(CALLING), selected=on))
                drive(bench.driver(ID_52, tunes), tune(FM_TONE))
                after = bench.state
                self.assertEqual((after["selected"], after["bands"][other]), (other, CALLING), (tunes, on))
                self.assertEqual((after["bands"][tuned]["freq"], bench.written_to(other)), (147_320_000, []))

    def test_bands_set_alike_are_no_puzzle_to_a_radio_that_reports_its_band(self):
        for on in ("VFOA", "VFOB"):
            bench = Bench(self, radio(CALLING, dict(CALLING), names=("VFOA", "VFOB"), selected=on, reports_band=True))
            drive(bench.driver(TM_V71), tune(FM_TONE))
            after = bench.state
            self.assertEqual((after["selected"], after["bands"]["VFOA"], after["bands"]["VFOB"]["freq"]),
                             (on, CALLING, 147_320_000))

    def test_the_other_band_may_be_on_the_repeater_already(self):
        bench = Bench(self, radio(band(147_320_000), DSTAR_BAND))
        drive(bench.driver(ID_52), tune(FM_TONE))
        after = bench.state
        self.assertEqual((after["selected"], after["bands"]["Main"]), ("Main", band(147_320_000)))
        self.assertEqual((after["bands"]["Sub"]["freq"], after["bands"]["Sub"]["TONE"]), (147_320_000, 1))

    def test_only_if_there_leaves_a_band_thats_been_moved(self):  # ISC-85
        async def scenario(driver):
            await driver.tune(FM_TONE)
            bench.change_band("Main", TONE=0)
            await driver.tune(FM_TONE, only_if_there=True)
            again = bench.state["bands"]["Main"]["TONE"]
            bench.change_band("Main", freq=146_460_000)
            with self.assertRaises(MovedOff):
                await driver.tune(FM_TONE, only_if_there=True)
            return again

        bench = Bench(self, radio(CALLING, DSTAR_BAND, selected="Sub"))
        self.assertEqual(drive(bench.driver(ID_52, Which.A), scenario), 1)
        self.assertEqual((bench.state["bands"]["Main"]["freq"], bench.state["selected"]), (146_460_000, "Sub"))

    def test_one_receiver_has_its_channel_tuned_without_choosing_a_band(self):
        unread = ["get_rptr_shift", "get_rptr_offs", "get_ctcss_tone", "get_dcs_code", "get_func"]
        bench = Bench(self, radio(CALLING, band(7_000_000), names=("VFOA", "VFOB"), reports_band=True, cannot=unread))
        with self.assertLogs("scout.radio.hamlib", logging.INFO) as logs:
            drive(bench.driver(FT_818), tune(FM_TONE))
        got = bench.state["bands"]["VFOA"]
        self.assertEqual((got["freq"], got["shift"], got["offset"], got["ctcss"], got["TONE"]),
                         (147_320_000, "+", 600_000, 1000, 1))
        self.assertEqual([line for _, line in bench.sent if line[1] in "rocduV"], [])
        self.assertTrue(any("without checking" in line and "offset" in line for line in logs.output), logs.output)

    def test_every_kind_of_repeater(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        for request, want in (
                (NARROW, {"freq": 444_500_000, "shift": "+", "offset": 5_000_000, "ctcss": 1365, "TONE": 1}),
                (MINUS, {"freq": 146_940_000, "shift": "-", "offset": 600_000, "ctcss": 1035, "TONE": 1}),
                (NO_TONE, {"freq": 146_960_000, "shift": "None", "TONE": 0, "TSQL": 0, "CSQL": 0}),
                (DCS, {"freq": 444_500_000, "dcs": 23, "CSQL": 1, "TONE": 0})):
            drive(bench.driver(ID_52), tune(request))
            got = bench.state["bands"]["Sub"]
            self.assertEqual({k: got[k] for k in want}, want)

    def test_narrow_fm_is_its_own_mode_where_hamlib_has_one(self):
        bench = Bench(self, radio(CALLING, band(446_000_000), names=("VFOA", "VFOB"), reports_band=True))
        drive(bench.driver(TM_V71), tune(NARROW))
        self.assertEqual(bench.state["bands"]["VFOB"]["mode"], "FMN")

    def test_the_knob_you_turn_is_seen(self):
        """Hamlib would go on answering from memory."""
        async def scenario(driver):
            before = (await driver.poll()).main_hz
            bench.change_band("Main", freq=146_460_000)
            return before, (await driver.poll()).main_hz

        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        self.assertEqual(drive(bench.driver(ID_52), scenario), (146_520_000, 146_460_000))

    def test_the_operators_baud_and_address_reach_hamlib_and_nothing_else_does(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        drive(bench.driver(ID_52), tune())
        drive(bench.driver(ID_52, baud=9600, civ_address=0xB4), tune())
        self.assertEqual(bench.starts, ["-m 3093", "-m 3093 -s 9600 -c 180"])


class RefusalTest(unittest.TestCase):
    def assert_untouched(self, bench: Bench, before: dict) -> None:
        after = bench.state
        self.assertEqual((after["selected"], after["bands"]), (before["selected"], before["bands"]))
        self.assertEqual(bench.written_to("Main") + bench.written_to("Sub"), [])

    def test_while_transmitting(self):  # ISC-9
        for tunes in Which:
            state = radio(CALLING, DSTAR_BAND, ptt=1)
            bench = Bench(self, state)
            self.assertEqual(drive(bench.driver(ID_52, tunes), refused(FM_TONE, RadioBusy)).reason, "transmitting")
            self.assert_untouched(bench, state)
            self.assertEqual([line for _, line in bench.sent if line.startswith("+V")], [])

    def test_while_the_band_about_to_be_tuned_receives(self):  # ISC-8
        for tunes, busy in ((Which.B, "Sub"), (Which.A, "Main")):
            state = radio(dict(CALLING), dict(DSTAR_BAND))
            state["bands"][busy]["squelch"] = 1
            bench = Bench(self, state)
            self.assertEqual(drive(bench.driver(ID_52, tunes), refused(FM_TONE, RadioBusy)).reason, "band busy")
            self.assert_untouched(bench, state)

    def test_a_signal_on_the_other_band_doesnt_matter(self):
        for tunes, busy, tuned in ((Which.B, "Main", "Sub"), (Which.A, "Sub", "Main")):
            state = radio(dict(CALLING), dict(DSTAR_BAND))
            state["bands"][busy]["squelch"] = 1
            bench = Bench(self, state)
            drive(bench.driver(ID_52, tunes), tune(FM_TONE))
            self.assertEqual(bench.state["bands"][tuned]["freq"], 147_320_000)

    def test_a_tone_the_radio_cant_send_is_refused_before_anything_is_written(self):  # ISC-83
        for number, request, words in ((TM_V71, DCS, "DCS 023"),
                                       (TM_V71, replace(FM_TONE, ctcss_hz=159.8), "159.8"),
                                       (ID_52, DCS, "DCS")):
            names = ("VFOA", "VFOB") if number == TM_V71 else ("Main", "Sub")
            bench = Bench(self, radio(CALLING, band(446_000_000), names=names, reports_band=number == TM_V71,
                                      refuses=["get_func CSQL"]))
            before = bench.state
            self.assertIn(words, str(drive(bench.driver(number), refused(request))))
            after = bench.state
            self.assertEqual((after["bands"], after["selected"]), (before["bands"], before["selected"]))

    def test_a_setting_that_reads_back_wrong(self):
        for command, words in (("set_rptr_offs", "get_rptr_offs"), ("set_mode", "get_mode"),
                               ("set_func", "get_func TONE")):
            bench = Bench(self, radio(CALLING, band(446_000_000, mode="AM", offset=5_000_000), ignores=[command]))
            self.assertIn(words, str(drive(bench.driver(ID_52), refused(FM_TONE))))
            self.assertEqual((bench.state["selected"], bench.state["bands"]["Main"]), ("Main", CALLING))

    def test_a_refused_write_still_gives_your_band_back(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND, refuses=["set_ctcss_tone"]))
        drive(bench.driver(ID_52), refused(FM_TONE))
        self.assertEqual((bench.state["selected"], bench.state["bands"]["Main"]), ("Main", CALLING))
        self.assertEqual(bench.written_to("Main"), [])

class TransmitReportTest(unittest.TestCase):
    """Whether a radio can say it's transmitting decides whether silence about it blocks."""

    def controlled(self, bench: Bench, number: int):
        async def scenario(driver):
            controller = SubBandController(driver)
            controller.observe(await driver.poll(), 0)
            return await controller.accept(FM_TONE, 0), controller.blocked(0)
        with self.assertLogs("scout.radio.hamlib", logging.INFO) as logs:
            result = drive(bench.driver(number), scenario)
        return result, [line for line in logs.output if "transmitting" in line]

    def test_one_that_cant_is_still_tuned_and_the_limit_is_logged_once(self):
        bench = Bench(self, radio(CALLING, band(446_000_000), names=("VFOA", "VFOB"), reports_band=True,
                                  cannot=["get_ptt"]))
        (outcome, _), told = self.controlled(bench, TM_V71)
        self.assertEqual((outcome, len(told)), (Outcome.TUNED, 1))

    def test_one_hamlib_wrongly_lists_as_able_to_is_too(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND, cannot=["get_ptt"]))
        (outcome, _), told = self.controlled(bench, ID_52)
        self.assertEqual((outcome, len(told)), (Outcome.TUNED, 1))

    def test_one_that_can_but_wont_say_blocks(self):
        bench = Bench(self, radio(CALLING, DSTAR_BAND, refuses=["get_ptt"]))
        (outcome, blocked), told = self.controlled(bench, ID_52)
        self.assertEqual((outcome, blocked, told), (Outcome.NOT_YET, "radio state unknown", []))
        self.assertEqual(bench.written_to("Sub"), [])


class LinkTest(unittest.TestCase):
    def test_no_radio_is_a_link_down_at_once_and_it_connects_when_plugged_in(self):
        async def go():
            driver = bench.driver(ID_52)
            away = bench.path.with_suffix(".away")
            bench.path.rename(away)
            try:
                loop = asyncio.get_running_loop()
                for _ in range(10):
                    start = loop.time()
                    self.assertFalse((await driver.poll()).link_up)
                    self.assertLess(loop.time() - start, 0.1)
                    await asyncio.sleep(0.02)
                with self.assertRaises(NoReply):
                    await driver.tune(FM_TONE)
                away.rename(bench.path)
                return await until(driver)
            finally:
                await driver.close()

        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        self.assertEqual(asyncio.run(go()).main_hz, 146_520_000)

    def test_a_hung_rigctld_is_killed_and_started_again(self):
        async def scenario(driver):
            first = driver._rig._process
            bench.change(answering=False)
            await until(driver, up=False)
            bench.change(answering=True)
            await until(driver)
            return first.returncode

        for stubborn in (False, True):
            bench = Bench(self, radio(CALLING, DSTAR_BAND, ignores_sigterm=stubborn))
            self.assertIsNotNone(drive(bench.driver(ID_52), scenario))
            self.assertGreaterEqual(len(bench.starts), 2)

    def test_close_leaves_no_rigctld_behind(self):
        async def scenario(driver):
            self.process = driver._rig._process
        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        drive(bench.driver(ID_52), scenario)
        self.assertIsNotNone(self.process.returncode)

    def test_after_a_link_lost_mid_tune_the_next_tune_still_lands_right(self):  # ISC-31
        """The radio comes back on whichever band the lost tune had selected."""
        async def scenario(driver):
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            bench.change(answering=True, silent_from=None)
            await until(driver)
            await driver.tune(FM_TONE)

        for on in ("Main", "Sub"):
            for silent_from in ("set_freq", "set_func", "set_vfo"):
                bench = Bench(self, radio(CALLING, DSTAR_BAND, selected=on, silent_from=silent_from))
                drive(bench.driver(ID_52), scenario)
                after, case = bench.state, (on, silent_from)
                self.assertEqual((after["selected"], after["bands"]["Main"]), (on, CALLING), case)
                self.assertEqual((after["bands"]["Sub"]["freq"], after["bands"]["Sub"]["TONE"]), (147_320_000, 1), case)
                self.assertEqual(bench.written_to("Main"), [], case)

    def test_your_selection_is_given_back_as_soon_as_the_link_returns(self):
        async def scenario(driver):
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            bench.change(answering=True, silent_from=None, ptt=1)
            while not (await driver.poll()).transmitting:
                await asyncio.sleep(0.02)
            talking = bench.state["selected"]
            bench.change(ptt=0)
            await driver.poll()
            return talking, bench.state["selected"]

        for on in ("Main", "Sub"):
            bench = Bench(self, radio(CALLING, DSTAR_BAND, selected=on, silent_from="set_rptr_shift"))
            self.assertEqual(drive(bench.driver(ID_52), scenario), ("Sub", on))
            self.assertEqual(bench.written_to("Main"), [])

    def test_a_radio_switched_off_and_on_gets_its_tone_back(self):  # ISC-85
        async def scenario(driver):
            supervisor, controller = ModeSupervisor(driver), SubBandController(driver)
            heard = []

            async def step(now: float) -> None:
                events = await supervisor.tick(now)
                heard.extend(events)
                if "radio_connected" in events:
                    controller.link_returned()
                controller.observe(supervisor.last_state, now)
                await controller.tick(now)

            await step(0)
            self.assertIs(await controller.accept(FM_TONE, 0), Outcome.TUNED)
            bench.change(answering=False)
            for now in range(1, 9):
                await step(now)
            bench.change_band("Sub", TONE=0)       # as the ID-52 does: the rest survived
            bench.change(answering=True)
            await until(driver)
            for now in range(9, 12):
                await step(now)
            return heard

        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        heard = drive(bench.driver(ID_52), scenario)
        self.assertEqual(heard, ["radio_connected", "radio_lost", "radio_connected"])
        self.assertEqual((bench.state["bands"]["Sub"]["TONE"], bench.state["bands"]["Main"]), (1, CALLING))
        self.assertEqual(bench.written_to("Main"), [])


class SafetyTest(unittest.TestCase):
    """The anti-probes (ISC-30)."""

    FORBIDDEN = {"T", "b", "w", "W", "G", "g", "E", "H", "set_ptt", "send_morse", "send_voice_mem", "send_dtmf",
                 "send_cmd", "send_cmd_rx", "send_raw", "set_powerstat", "vfo_op", "set_vfo_opt", "set_channel", "set_mem", "reset"}

    def test_the_command_list_has_nothing_that_transmits_or_switches_the_radio(self):
        for command in Command:
            self.assertFalse({part.lstrip("\\") for part in command.value} & self.FORBIDDEN, command)

    def test_nothing_off_the_list_is_ever_sent(self):
        allowed = {c.value[0] for c in Command}
        for number, names in ((ID_52, ("Main", "Sub")), (TM_V71, ("VFOA", "VFOB")), (FT_818, ("VFOA", "VFOB"))):
            for tunes in Which:
                bench = Bench(self, radio(CALLING, DSTAR_BAND, names=names, reports_band=number != ID_52))

                async def scenario(driver):
                    for request in EVERY_KIND:
                        try:
                            await driver.tune(request)
                        except (RadioError, ValueError):
                            pass
                        await driver.poll()
                drive(bench.driver(number, tunes), scenario)
                self.assertGreater(len(bench.sent), 20)
                for _, line in bench.sent:
                    self.assertTrue(line.startswith("+"), line)
                    self.assertIn(line[1:].split()[0], allowed, line)

    def test_free_text_never_reaches_rigctld(self):
        async def scenario(driver):
            for text in ("FM 0\n+T 1", "bogus text", "", "\\send_morse", "FM;T"):
                with self.assertRaises(ValueError):
                    await driver._rig.ask(Command.SET_MODE, text, timeout=1.0)

        bench = Bench(self, radio(CALLING, DSTAR_BAND))
        drive(bench.driver(ID_52), scenario)
        self.assertEqual([line for _, line in bench.sent if line[1] == "M"], [])


def real_hamlib() -> bool:
    """Whether Hamlib 4.7 or later is installed: 4.6 doesn't know the ID-52."""
    try:
        said = subprocess.run([models.program(Config().paths.hamlib_bin, "rigctl"), "--version"],
                              capture_output=True, text=True, timeout=20).stdout
    except (models.ModelError, OSError, subprocess.TimeoutExpired):
        return False
    version = re.search(r"Hamlib (\d+)\.(\d+)", said)
    return version is not None and (int(version[1]), int(version[2])) >= (4, 7)


@unittest.skipUnless(real_hamlib(), "needs Hamlib 4.7 or later")
class RealHamlibTest(unittest.TestCase):
    """The same driver on the real library (ISC-83)."""

    def driver(self, model: str, device: str, tunes: Which = Which.B) -> HamlibDriver:
        hamlib_bin = Config().paths.hamlib_bin
        return HamlibDriver(models.look_up(hamlib_bin, model), models.program(hamlib_bin, "rigctld"), device, tunes)

    def test_hamlibs_own_simulated_radio(self):
        async def scenario(driver):
            for request in (FM_TONE, NARROW, MINUS, DCS, NO_TONE):
                try:
                    await driver.tune(request)
                except RadioBusy:              # it says its squelch is open every second time it's asked
                    await driver.tune(request)
            return await driver.poll()

        for tunes, main_hz in ((Which.B, 145_000_000), (Which.A, 146_960_000)):      # it starts on A
            state = drive(self.driver("Dummy", "/dev/null", tunes), scenario)
            self.assertEqual((state.main_hz, state.tuned_hz), (main_hz, 146_960_000))

    def test_icoms_by_model_name_alone(self):
        """The CI-V simulator at three radios' addresses, by what reached each band."""
        bands = {"A": Band(146_520_000, tone=1, ctcss_hz=77.0), "B": Band(446_000_000, mode="DV", tone=2)}

        async def go(model, address, tunes, on):
            async with CivSimulator(address=address, echo=False, bands=copy.deepcopy(bands)) as sim:
                driver = self.driver(model, sim.path, tunes)
                got = {}
                try:
                    await until(driver)
                    sim.main = on          # only now: Hamlib selects A itself when it opens an IC-2730
                    for name, request in (("tone", FM_TONE), ("narrow", NARROW), ("none", NO_TONE)):
                        await driver.tune(request)
                        b = sim.bands[tunes.value]
                        got[name] = (b.hz, b.mode, b.duplex, b.offset_hz, b.tone, b.ctcss_hz)
                finally:
                    await driver.close()
                return got, sim

        for model, address in (("ID-52A/E PLUS", 0xB4), ("IC-2730", 0x90), ("ID-4100", 0x9A)):
            for tunes in Which:
                for on in ("A", "B"):
                    got, sim = asyncio.run(go(model, address, tunes, on))
                    self.assertEqual(got, {"tone": (147_320_000, "FM", "DUP+", 600_000, 1, 100.0),
                                           "narrow": (444_500_000, "FM-N", "DUP+", 5_000_000, 1, 136.5),
                                           "none": (146_960_000, "FM", "simplex", 600_000, 0, 136.5)}, (model, tunes, on))
                    other = tunes.other.value
                    self.assertEqual((sim.main, sim.bands[other], sim.transmitting), (on, bands[other], False))
                    self.assertEqual([r.payload for r in sim.log if r.kind == "write" and r.main == other], [])
                    self.assertFalse([r for r in sim.log if r.payload.startswith(b"\x1c\x00") and len(r.payload) > 2])


if __name__ == "__main__":
    unittest.main()
