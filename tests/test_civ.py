"""Tests for the ID-5100A's CI-V driver: the frame codec against the Full
Manual's byte layouts, the driver end to end against the CI-V simulator over a
pseudo-terminal, link loss, and the anti-probes for transmit commands,
writes to the other band and UR call signs, and
tuning one fixed band whichever one you're on."""

from __future__ import annotations

import asyncio
import copy
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.radio import civ  # noqa: E402
from scout.radio.civ_sim import REFUSED, SELECT, WRITE, Band, CivSimulator  # noqa: E402
from scout.radio.driver import MovedOff, RadioBusy, RadioError, RadioState, TuneRequest  # noqa: E402
from scout.radio.driver import Band as Which  # noqa: E402
from scout.radio.id5100 import Cmd, ID5100Driver, dstar_field  # noqa: E402
from scout.radio.serial_port import SerialPort  # noqa: E402

FM_TONE = TuneRequest(147_250_000, 147_850_000, "FM", ctcss_hz=136.5, label="147.250+ Grants Pass")
NARROW = TuneRequest(146_940_000, 146_340_000, "FM-N", ctcss_hz=100.0)
DCS = TuneRequest(444_500_000, 449_500_000, "FM", dcs_code="023")
NO_TONE = TuneRequest(147_000_000, 147_600_000, "FM")
DSTAR = TuneRequest(440_100_000, 445_100_000, "DV", dv_rpt1="KX0CCC  B", dv_rpt2="KX0CCC  G")
MINUS_WHERE_AUTO_SAYS_PLUS = TuneRequest(147_300_000, 146_700_000, "FM", ctcss_hz=103.5)
EVERY_KIND = (FM_TONE, NARROW, DCS, NO_TONE, DSTAR, MINUS_WHERE_AUTO_SAYS_PLUS)

# Commands that key the transmitter or change what or how you transmit
# (Full Manual p. 13-17, Release E2 notes). None may ever reach the radio.
FORBIDDEN = {
    b"\x1c": "1C 00 01 switches the radio to transmit",
    b"\x16\x46": "16 46 turns VOX on",
    b"\x14\x16": "14 16 sets VOX gain",
    b"\x22": "22 00 sends DV data, which DV Data TX Auto transmits",
    b"\x16\x5c": "16 5C sets GPS TX mode",
    b"\x18": "18 turns the radio off or on",
    b"\x1f\x00": "1F 00 sets MY call sign",
    b"\x1f\x02": "1F 02 sets the DV TX message",
    b"\x14\x0a": "14 0A sets RF power",
}


def forbidden(payload: bytes) -> str | None:
    return next((why for prefix, why in FORBIDDEN.items() if payload.startswith(prefix)), None)


def writes_while_main(sim: CivSimulator, band: str) -> list[bytes]:
    """Every frame that changed a setting while `band` was MAIN."""
    return [r.payload for r in sim.log if r.kind == WRITE and r.main == band]


def drive(scenario, tunes=Which.B, **sim_settings) -> tuple[object, CivSimulator]:
    """Runs scenario(sim, driver) against a fresh simulator over a
    pseudo-terminal, and returns its result and the simulator."""
    async def run():
        async with CivSimulator(**sim_settings) as sim:
            driver = ID5100Driver(sim.path, reply_timeout=0.3, tunes=tunes)
            try:
                return await scenario(sim, driver), sim
            finally:
                await driver.close()
    return asyncio.run(run())


def tune(*requests):
    async def scenario(sim, driver):
        for request in requests:
            await driver.tune(request)
    return scenario


def refused(request):
    """A scenario that expects tune to raise RadioError, and returns the error."""
    async def scenario(sim, driver):
        try:
            await driver.tune(request)
        except RadioError as e:
            return e
        raise AssertionError("tune didn't refuse")
    return scenario


class CodecTest(unittest.TestCase):
    def test_frames_follow_the_manuals_layout(self):
        self.assertEqual(civ.Frame(0x8C, 0xE0, b"\x03").encode(), bytes.fromhex("fefe8ce003fd"))
        self.assertEqual(civ.decode(bytes.fromhex("fefee08cfbfd")), civ.Frame(0xE0, 0x8C, civ.OK))
        self.assertEqual(civ.decode(bytes.fromhex("fefee08cfafd")), civ.Frame(0xE0, 0x8C, civ.NG))

    def test_decode_skips_extra_preambles_and_noise(self):
        power_on_at_4800 = b"\xfe" * 7 + bytes.fromhex("fefe8ce01801fd")   # Full Manual p. 13-18
        self.assertEqual(civ.decode(power_on_at_4800), civ.Frame(0x8C, 0xE0, b"\x18\x01"))
        self.assertEqual(civ.decode(b"\xfc\xfc\x00" + bytes.fromhex("fefee08c0f12fd")),
                         civ.Frame(0xE0, 0x8C, b"\x0f\x12"))

    def test_decode_finds_no_frame_in_a_fragment(self):
        for chunk in (b"\xfd", b"\x12\x34\xfd", bytes.fromhex("fefe8ce0fd"), bytes.fromhex("fefe8ce003")):
            self.assertIsNone(civ.decode(chunk), chunk.hex())

    def test_frequencies_are_bcd_least_significant_byte_first(self):
        cases = {147_250_000: "00 00 25 47 01", 446_000_000: "00 00 00 46 04",
                 146_520_000: "00 00 52 46 01", 145_006_250: "50 62 00 45 01"}
        for hz, wire in cases.items():
            self.assertEqual(civ.freq_bytes(hz), bytes.fromhex(wire))
            self.assertEqual(civ.freq_from(bytes.fromhex(wire)), hz)

    def test_offsets_count_100_hz_steps(self):
        self.assertEqual(civ.offset_bytes(600_000), bytes.fromhex("006000"))
        self.assertEqual(civ.offset_bytes(5_000_000), bytes.fromhex("000005"))
        self.assertEqual(civ.offset_from(bytes.fromhex("000005")), 5_000_000)
        with self.assertRaises(ValueError):
            civ.offset_bytes(600_050)

    def test_tones_and_dtcs_codes(self):
        self.assertEqual(civ.tone_bytes(136.5), bytes.fromhex("001365"))
        self.assertEqual(civ.tone_bytes(88.5), bytes.fromhex("000885"))
        self.assertEqual(civ.tone_bytes(254.1), bytes.fromhex("002541"))
        self.assertEqual(civ.dtcs_bytes("023"), bytes.fromhex("000023"))
        self.assertEqual(civ.dtcs_bytes("754", tx_reversed=True), bytes.fromhex("100754"))
        with self.assertRaises(ValueError):
            civ.dtcs_bytes("089")

    def test_a_reply_that_isnt_bcd_is_a_radio_error(self):
        with self.assertRaises(RadioError):
            civ.from_bcd(b"\x0a")
        with self.assertRaises(RadioError):
            civ.freq_from(b"\x00\x00\x25\x47")


class FakePort:
    """A port that plays back chunks the radio would send."""

    def __init__(self, *chunks: bytes):
        self.inbound = list(chunks)
        self.sent: list[bytes] = []

    def discard_input(self) -> None:
        pass

    async def write(self, data: bytes) -> None:
        self.sent.append(data)

    async def read_until(self, end: bytes, timeout: float | None) -> bytes:
        if not self.inbound:
            await asyncio.sleep(timeout or 0)
            raise TimeoutError
        return self.inbound.pop(0)


class RequestTest(unittest.TestCase):
    def ask(self, port: FakePort, command: bytes, data: bytes = b"") -> bytes:
        return asyncio.run(civ.request(port, 0x8C, command, data, timeout=0.05))

    def test_skips_its_echo_and_other_traffic(self):
        port = FakePort(
            bytes.fromhex("fefe8ce003fd"),                 # our own frame, echoed by the bus
            bytes.fromhex("fefe008c000000254701fd"),       # a transceive broadcast
            bytes.fromhex("fefee0a2030000000000fd"),       # another radio on the bus
            bytes.fromhex("fefee08c030000254701fd"),       # the reply
        )
        self.assertEqual(self.ask(port, b"\x03"), bytes.fromhex("0000254701"))
        self.assertEqual(port.sent, [bytes.fromhex("fefe8ce003fd")])

    def test_ok_ng_and_silence(self):
        self.assertEqual(self.ask(FakePort(bytes.fromhex("fefee08cfbfd")), b"\x0f", b"\x12"), b"")
        with self.assertRaises(civ.Rejected):
            self.ask(FakePort(bytes.fromhex("fefee08cfafd")), b"\x0f", b"\x12")
        with self.assertRaises(civ.NoReply):
            self.ask(FakePort(bytes.fromhex("fefe8ce00ffd")), b"\x0f")


class DstarFieldTest(unittest.TestCase):
    def test_eight_characters_with_the_module_last(self):
        self.assertEqual(dstar_field("W7ABC  B"), b"W7ABC  B")
        self.assertEqual(dstar_field("KX0CCC  B"), b"KX0CCC B")
        self.assertEqual(dstar_field("kx0ccc g"), b"KX0CCC G")
        self.assertEqual(dstar_field("W7ABC"), b"W7ABC   ")
        self.assertEqual(dstar_field(None), b" " * 8)
        for bad in ("W7ABC-B", "VERYLONGCALL B", "W7ÄBC B"):
            with self.assertRaises(ValueError):
                dstar_field(bad)


class TuneTest(unittest.TestCase):
    def test_puts_sub_on_an_fm_repeater_with_its_tone(self):
        _, sim = drive(tune(FM_TONE))
        sub = sim.bands["B"]
        self.assertEqual((sub.hz, sub.mode, sub.duplex, sub.offset_hz, sub.tone, sub.ctcss_hz),
                         (147_250_000, "FM", "DUP+", 600_000, 1, 136.5))
        self.assertEqual((sim.main, sim.bands["A"]), ("A", Band(146_520_000)))
        sent = {r.payload for r in sim.log}
        for wire in ("07d1", "050000254701", "060501", "0f12", "0d006000", "1b00001365", "165d01", "07d0"):
            self.assertIn(bytes.fromhex(wire), sent)

    def test_narrow_dcs_and_toneless_repeaters(self):
        _, sim = drive(tune(NARROW))
        b = sim.bands["B"]
        self.assertEqual((b.mode, b.duplex, b.offset_hz, b.tone, b.ctcss_hz), ("FM-N", "DUP-", 600_000, 1, 100.0))
        _, sim = drive(tune(DCS))
        b = sim.bands["B"]
        self.assertEqual((b.duplex, b.offset_hz, b.tone, b.dtcs, b.dtcs_polarity), ("DUP+", 5_000_000, 6, "023", 0))
        _, sim = drive(tune(NO_TONE), bands={"A": Band(146_520_000), "B": Band(446_000_000, tone=2)})
        self.assertEqual((sim.bands["B"].duplex, sim.bands["B"].tone), ("DUP+", 0))

    def test_the_listings_duplex_beats_auto_repeater(self):
        _, sim = drive(tune(MINUS_WHERE_AUTO_SAYS_PLUS))
        self.assertEqual((sim.bands["B"].duplex, sim.bands["B"].offset_hz), ("DUP-", 600_000))

    def test_dstar_sets_dv_routing_and_ur_cqcqcq(self):
        before = Band(446_000_000, mode="DV", dv_squelch=1, ur="W7XYZ   ")
        _, sim = drive(tune(DSTAR), bands={"A": Band(146_520_000), "B": before})
        b = sim.bands["B"]
        self.assertEqual((b.hz, b.mode, b.duplex, b.offset_hz), (440_100_000, "DV", "DUP+", 5_000_000))
        self.assertEqual((b.ur, b.rpt1, b.rpt2, b.dv_squelch), ("CQCQCQ  ", "KX0CCC B", "KX0CCC G", 0))

    def test_a_memory_channel_on_sub_goes_to_vfo(self):
        _, sim = drive(tune(FM_TONE), bands={"A": Band(146_520_000), "B": Band(446_000_000, vfo=False)})
        self.assertTrue(sim.bands["B"].vfo)

    def test_tuning_twice_ends_the_same(self):
        _, once = drive(tune(FM_TONE))
        _, twice = drive(tune(FM_TONE, FM_TONE))
        self.assertEqual((twice.main, twice.bands), (once.main, once.bands))

    def test_works_without_an_echo(self):
        _, sim = drive(tune(FM_TONE), echo=False)
        self.assertEqual((sim.main, sim.bands["B"].hz), ("A", 147_250_000))

    def test_a_request_the_radio_cant_use_never_reaches_it(self):
        async def scenario(sim, driver):
            for request in (TuneRequest(52_810_000, 51_110_000, "FM"),
                            TuneRequest(442_000_000, 447_000_000, "C4FM"),
                            TuneRequest(146_000_000, 446_000_000, "FM"),
                            TuneRequest(440_100_000, 445_100_000, "DV", dv_rpt1="KX0-CCC B")):
                with self.assertRaises(ValueError):
                    await driver.tune(request)

        _, sim = drive(scenario)
        self.assertEqual(sim.log, [])


class FixedBandTest(unittest.TestCase):
    """Scout tunes one band, whichever one you're on."""

    BANDS = {"A": Band(146_520_000, tone=1, ctcss_hz=77.0), "B": Band(446_000_000, mode="DV")}

    def test_two_tunes_in_a_row_land_on_it_and_the_other_keeps_every_setting(self):
        for tunes, other in ((Which.B, "A"), (Which.A, "B")):
            for on in ("A", "B"):
                for pair in ((FM_TONE, NARROW), (DSTAR, DCS), (NO_TONE, NO_TONE)):
                    _, sim = drive(tune(*pair), tunes, main=on, bands=copy.deepcopy(self.BANDS))
                    self.assertEqual((sim.bands[tunes.value].hz, sim.bands[tunes.value].mode),
                                     (pair[-1].output_hz, pair[-1].mode))
                    self.assertEqual(sim.bands[other], self.BANDS[other])
                    self.assertEqual(writes_while_main(sim, other), [])
                    self.assertEqual(sim.main, on)

    def test_bands_set_alike_leave_you_where_your_frequency_still_is(self):
        for tunes, other in ((Which.B, "A"), (Which.A, "B")):
            for on in ("A", "B"):
                _, sim = drive(tune(FM_TONE), tunes, main=on, bands={b: Band(146_520_000) for b in "AB"})
                self.assertEqual((sim.main, sim.bands[other]), (other, Band(146_520_000)))
                self.assertEqual(sim.bands[tunes.value].hz, 147_250_000)
                self.assertEqual(writes_while_main(sim, other), [])

    def test_the_other_band_may_be_on_the_repeater_already(self):
        for on in ("A", "B"):
            _, sim = drive(tune(FM_TONE), main=on, bands={"A": Band(147_250_000), "B": Band(446_000_000)})
            self.assertEqual((sim.main, sim.bands["A"], sim.bands["B"].hz, sim.bands["B"].tone),
                             (on, Band(147_250_000), 147_250_000, 1))

    def test_single_watch_is_fine(self):
        _, sim = drive(tune(FM_TONE), dualwatch=False)
        self.assertEqual((sim.main, sim.dualwatch, sim.bands["B"].hz), ("A", False, 147_250_000))

    def test_only_the_tuned_bands_squelch_holds_it_back(self):
        def bands(busy):
            return {"A": Band(146_520_000, squelch_open=busy == "A"), "B": Band(446_000_000, squelch_open=busy == "B")}
        for tunes, other in ((Which.B, "A"), (Which.A, "B")):
            for on in ("A", "B"):
                error, sim = drive(refused(FM_TONE), tunes, main=on, bands=bands(tunes.value))
                self.assertIsInstance(error, RadioBusy)
                self.assertEqual(([r for r in sim.log if r.kind == WRITE], sim.main), ([], on))
                _, sim = drive(tune(FM_TONE), tunes, main=on, bands=bands(other))
                self.assertEqual(sim.bands[tunes.value].hz, 147_250_000)

    def test_only_if_there_leaves_a_band_thats_been_moved(self):
        async def scenario(sim, driver):
            await driver.tune(FM_TONE)
            sim.bands["A"].tone = 0
            await driver.tune(FM_TONE, only_if_there=True)
            again = sim.bands["A"].tone
            sim.bands["A"].hz = 146_460_000
            with self.assertRaises(MovedOff):
                await driver.tune(FM_TONE, only_if_there=True)
            return again
        for on in ("A", "B"):
            again, sim = drive(scenario, Which.A, main=on)
            self.assertEqual((again, sim.bands["A"].hz, sim.main), (1, 146_460_000, on))


class PollTest(unittest.TestCase):
    def test_reports_the_transmit_state(self):
        async def scenario(sim, driver):
            quiet = await driver.poll()
            sim.transmitting = True
            return quiet, await driver.poll()

        (quiet, keyed), _ = drive(scenario)
        self.assertEqual((quiet, keyed), (RadioState(True, False), RadioState(True, True)))


class RefusalTest(unittest.TestCase):
    def assert_untouched(self, sim: CivSimulator, main: str, bands: dict[str, Band]) -> None:
        self.assertEqual((sim.main, sim.bands), (main, bands))
        self.assertEqual([r.payload for r in sim.log if r.kind == WRITE], [])

    def test_while_transmitting(self):
        _, sim = drive(refused(FM_TONE), transmitting=True)
        self.assert_untouched(sim, "A", CivSimulator().bands)
        self.assertEqual([r for r in sim.log if r.kind == SELECT], [])

    def test_while_it_wont_say_whether_its_transmitting(self):
        error, sim = drive(refused(FM_TONE), missing=frozenset({Cmd.RF_METER.value}))
        self.assertEqual((type(error), error.reason), (RadioBusy, "transmitting"))     # so it's tried again later
        self.assert_untouched(sim, "A", CivSimulator().bands)
        self.assertEqual([r for r in sim.log if r.kind == SELECT], [])

    def test_while_sub_receives_a_signal(self):
        bands = {"A": Band(146_520_000), "B": Band(446_000_000, squelch_open=True)}
        _, sim = drive(refused(FM_TONE), bands=copy.deepcopy(bands))
        self.assert_untouched(sim, "A", bands)

    def test_while_sub_says_anything_but_closed(self):
        read = CivSimulator._read

        def odd_squelch(sim, band, payload):
            return b"\x02" if payload == Cmd.SQUELCH.value else read(sim, band, payload)

        with unittest.mock.patch.object(CivSimulator, "_read", odd_squelch):
            error, sim = drive(refused(FM_TONE))
        self.assertIsInstance(error, RadioBusy)
        self.assert_untouched(sim, "A", CivSimulator().bands)

    def test_gives_your_band_back_when_the_radio_refuses_a_write(self):
        for settings in ({"missing": frozenset({b"\x1b\x00"})}, {"firmware_e3": False}):
            _, sim = drive(refused(FM_TONE), **settings)
            self.assertEqual((sim.main, sim.bands["A"]), ("A", Band(146_520_000)), settings)
            self.assertEqual(writes_while_main(sim, "A"), [], settings)


class LinkTest(unittest.TestCase):
    def test_poll_reports_a_silent_radio_within_the_reply_timeout(self):
        async def scenario(sim, _):
            shipped = ID5100Driver(sim.path)   # the default reply_timeout
            sim.answering = False
            start = time.monotonic()
            down = await shipped.poll()
            elapsed = time.monotonic() - start
            sim.answering = True
            up = await shipped.poll()
            await shipped.close()
            return down, elapsed, up

        (down, elapsed, up), _ = drive(scenario)
        self.assertFalse(down.link_up)
        self.assertLess(elapsed, 1.0)
        self.assertTrue(up.link_up)

    def test_a_silent_radio_fails_a_tune_without_a_write(self):
        async def scenario(sim, driver):
            sim.answering = False
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)

        _, sim = drive(scenario)
        self.assertEqual(sim.log, [])

    def test_a_pulled_cable(self):
        async def scenario(sim, driver):
            await driver.poll()
            sim.unplug()
            state = await driver.poll()
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            return state

        state, _ = drive(scenario)
        self.assertFalse(state.link_up)

    def test_a_link_lost_mid_tune_raises_and_leaves_your_band_alone(self):
        _, sim = drive(refused(FM_TONE), silent_from=b"\x05")
        self.assertEqual(sim.bands["A"], Band(146_520_000))
        self.assertEqual(writes_while_main(sim, "A"), [])

    def test_after_a_link_lost_mid_tune_the_next_tune_still_lands_right(self):
        """The simulator stays wherever the lost tune left it, as the radio would."""
        async def scenario(sim, driver):
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            sim.silent_from, sim.answering = None, True
            await driver.tune(FM_TONE)

        yours = Band(146_520_000)
        for on in ("A", "B"):
            for silent_from in (b"\x05", b"\x0f\x12", b"\x16\x5d\x01", b"\x07\xd1", b"\x07\xd0"):
                if (on, silent_from) == ("A", b"\x07\xd0"):
                    continue        # that's the last step: the tune is done and only A's check is missing
                _, sim = drive(scenario, main=on, silent_from=silent_from)
                self.assertEqual((sim.main, sim.bands["A"]), (on, yours), (on, silent_from))
                self.assertEqual((sim.bands["B"].hz, sim.bands["B"].tone), (147_250_000, 1))
                self.assertEqual(writes_while_main(sim, "A"), [])

    def test_your_band_is_given_back_at_the_first_poll_that_finds_you_not_transmitting(self):
        """A reply lost mid-tune leaves B MAIN, so PTT would transmit on it."""
        async def scenario(sim, driver):
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            sim.silent_from, sim.answering, sim.transmitting = None, True, True
            await driver.poll()
            talking = sim.main
            sim.transmitting = False
            await driver.poll()
            return talking

        for silent_from in (b"\x05", b"\x0f\x12", b"\x16\x5d\x01"):
            talking, sim = drive(scenario, silent_from=silent_from)
            self.assertEqual((talking, sim.main, sim.bands["A"]), ("B", "A", Band(146_520_000)), silent_from)
            self.assertEqual([r for r in sim.log if r.kind == REFUSED], [], silent_from)   # nothing tried while you talk
            self.assertEqual(writes_while_main(sim, "A"), [], silent_from)

    def test_a_link_lost_on_the_way_to_the_other_band(self):
        """The radio took the selection, and only its answer was lost."""
        async def scenario(sim, driver):
            with self.assertRaises(RadioError):
                await driver.tune(FM_TONE)
            sim.silent_from, sim.answering, sim.main = None, True, "B"
            await driver.tune(FM_TONE)

        for on in ("A", "B"):
            _, sim = drive(scenario, main=on, silent_from=b"\x07\xd1")
            self.assertEqual((sim.main, sim.bands["A"], sim.bands["B"].hz), (on, Band(146_520_000), 147_250_000))
            self.assertEqual(writes_while_main(sim, "A"), [])


SCENARIOS = {
    "every kind of request, you on A": ({}, EVERY_KIND),
    "every kind of request, you on B": ({"main": "B"}, EVERY_KIND),
    "no echo": ({"echo": False}, EVERY_KIND),
    "transmitting": ({"transmitting": True}, (FM_TONE,)),
    "link lost mid-tune, you on B": ({"main": "B", "silent_from": b"\x05"}, (FM_TONE,)),
    "bands alike, you on B": ({"main": "B", "bands": {"A": Band(146_520_000), "B": Band(146_520_000)}}, (FM_TONE,)),
    "single watch": ({"dualwatch": False}, (FM_TONE,)),
    "B busy": ({"bands": {"A": Band(146_520_000), "B": Band(446_000_000, squelch_open=True)}}, (FM_TONE,)),
    "A on the repeater": ({"bands": {"A": Band(147_250_000), "B": Band(446_000_000)}}, (FM_TONE,)),
    "bands alike": ({"bands": {"A": Band(146_520_000), "B": Band(146_520_000)}}, (FM_TONE,)),
    "firmware before E3": ({"firmware_e3": False}, EVERY_KIND),
    "tone refused after the first writes": ({"missing": frozenset({b"\x1b"})}, EVERY_KIND),
    "link lost mid-tune": ({"silent_from": b"\x05"}, (FM_TONE,)),
}


def run_scenarios() -> dict[str, tuple[str, Band, CivSimulator]]:
    """Every scenario, with the band you were on and the A band's state before it ran."""
    async def scenario(sim, driver, requests):
        for request in requests:
            try:
                await driver.tune(request)
            except RadioError:
                pass
            await driver.poll()

    results = {}
    for name, (settings, requests) in SCENARIOS.items():
        sim_settings = copy.deepcopy(settings)
        before = CivSimulator(**copy.deepcopy(settings))
        _, sim = drive(lambda s, d, r=requests: scenario(s, d, r), **sim_settings)
        results[name] = (before.main, before.bands["A"], sim)
    return results


class SafetyTest(unittest.TestCase):
    """The anti-probes, over every scenario above."""

    @classmethod
    def setUpClass(cls):
        cls.results = run_scenarios()

    def test_the_command_table_has_no_command_that_keys_or_changes_transmission(self):
        for cmd in Cmd:
            self.assertIsNone(forbidden(cmd.value), cmd.name)

    def test_no_scenario_sends_a_forbidden_command_or_one_off_the_table(self):
        for name, (_, _, sim) in self.results.items():
            for r in sim.log:
                self.assertIsNone(forbidden(r.payload), name)
                self.assertTrue(any(r.payload.startswith(c.value) for c in Cmd), (name, r.payload.hex(" ")))
            self.assertEqual(sim.transmitting, name == "transmitting", name)

    def test_nothing_is_ever_written_to_a(self):
        for name, (_, before, sim) in self.results.items():
            self.assertEqual(writes_while_main(sim, "A"), [], name)
            self.assertEqual(sim.bands["A"], before, name)

    def test_the_band_you_were_on_is_main_again(self):
        for name, (on, _, sim) in self.results.items():
            if name == "bands alike, you on B":
                self.assertEqual(sim.main, "A", name)      # the one still on your frequency
            elif name != "link lost mid-tune":
                self.assertEqual(sim.main, on, name)

    def test_ur_is_only_ever_cqcqcq(self):
        calls = [r.payload for _, _, sim in self.results.values() for r in sim.log
                 if r.kind == WRITE and r.payload.startswith(Cmd.DV_CALLS.value)]
        self.assertTrue(calls)
        for payload in calls:
            self.assertEqual(payload[2:10], b"CQCQCQ  ")

    def test_the_probes_catch_a_client_that_breaks_the_rules(self):
        async def bad_client(sim, driver):
            port = SerialPort.open(sim.path, 19200)
            try:
                await civ.request(port, 0x8C, b"\x05", civ.freq_bytes(146_940_000), timeout=0.3)
                await civ.request(port, 0x8C, b"\x1c\x00", b"\x01", timeout=0.3)
            finally:
                port.close()

        _, sim = drive(bad_client)
        self.assertEqual(writes_while_main(sim, "A"), [b"\x05" + civ.freq_bytes(146_940_000), b"\x1c\x00\x01"])
        self.assertTrue(sim.transmitting)
        self.assertEqual([forbidden(r.payload) for r in sim.log], [None, FORBIDDEN[b"\x1c"]])


if __name__ == "__main__":
    unittest.main()
