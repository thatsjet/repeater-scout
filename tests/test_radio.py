"""Tests for scout/radio: profiles (ISC-64), tune requests and tone gating
(ISC-18, ISC-32), and the simulated radio. Every record here is made up."""

from __future__ import annotations

import asyncio
import inspect
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.radio import driver as driver_module  # noqa: E402
from scout.radio.driver import RadioError, TuneRequest, tune_request  # noqa: E402
from scout.radio.profile import ID_5100A, RadioProfile, modes_of  # noqa: E402
from scout.radio.sim import SimulatedRadio  # noqa: E402


@dataclass(frozen=True)
class L:
    output_hz: int
    input_hz: int
    icom_mode: str = "FM"
    modes: str = "FM"
    tone_up: str | None = None
    dstar_repeater: str | None = None
    dstar_gateway: str | None = None


FM = L(147_250_000, 147_850_000, tone_up="136.5")
NARROW = L(146_940_000, 146_340_000, icom_mode="FM-N", tone_up="100.0")
DCS = L(444_500_000, 449_500_000, tone_up="D023")
DSTAR = L(440_100_000, 445_100_000, icom_mode="DV", modes="DSTAR",
          dstar_repeater="KX0CCC  B", dstar_gateway="KX0CCC  G")
MIXED = L(442_000_000, 447_000_000, icom_mode="DV", modes="FM DSTAR", tone_up="88.5")
DMR = L(443_000_000, 448_000_000, modes="DMR")
SIX = L(52_810_000, 51_110_000)
TWO22 = L(224_500_000, 222_900_000)
FUSION_FM = L(145_290_000, 144_690_000, modes="FM Fusion WIRES-X", tone_up="123.0")


class ProfileTest(unittest.TestCase):
    def test_modes_from_repeaterbook_words(self):
        self.assertEqual(modes_of(FM), {"FM"})
        self.assertEqual(modes_of(NARROW), {"FM-N"})
        self.assertEqual(modes_of(DSTAR), {"DV"})
        self.assertEqual(modes_of(MIXED), {"FM", "DV"})
        self.assertEqual(modes_of(DMR), {"DMR"})
        self.assertEqual(modes_of(FUSION_FM), {"FM", "C4FM"})
        self.assertEqual(modes_of(L(1, 1, modes="FM AllStar EchoLink IRLP")), {"FM"})

    def test_the_id_5100a_uses_only_its_bands_and_modes(self):
        usable = [x for x in (FM, NARROW, DCS, DSTAR, MIXED, DMR, SIX, TWO22, FUSION_FM) if ID_5100A.can_use(x)]
        self.assertEqual(usable, [FM, NARROW, DCS, DSTAR, MIXED, FUSION_FM])

    def test_a_mixed_repeater_uses_the_preferred_mode(self):
        self.assertEqual(ID_5100A.mode_for(MIXED), "FM")
        dv_first = RadioProfile("DV first", ID_5100A.bands_hz, ("DV", "FM"))
        self.assertEqual(dv_first.mode_for(MIXED), "DV")

    def test_another_profile_picks_differently_from_the_same_listings(self):
        dmr_tri = RadioProfile("tri-band DMR", ((144_000_000, 148_000_000), (222_000_000, 225_000_000),
                                                 (420_000_000, 450_000_000)), ("FM", "DMR"))
        listings = [FM, NARROW, DCS, DSTAR, MIXED, DMR, SIX, TWO22]
        self.assertEqual([x for x in listings if dmr_tri.can_use(x)], [FM, DCS, MIXED, DMR, TWO22])


class TuneRequestTest(unittest.TestCase):
    def test_a_confirmed_ctcss_listing(self):
        req = tune_request(FM, ID_5100A, tone_confirmed=True)
        self.assertEqual((req.mode, req.ctcss_hz, req.dcs_code, req.offset_hz), ("FM", 136.5, None, 600_000))

    def test_a_frequency_only_match_never_carries_a_tone(self):
        for listing in (FM, DCS, NARROW):
            req = tune_request(listing, ID_5100A, tone_confirmed=False)
            self.assertEqual((req.ctcss_hz, req.dcs_code), (None, None))

    def test_dcs_and_narrow(self):
        self.assertEqual(tune_request(DCS, ID_5100A, True).dcs_code, "023")
        req = tune_request(NARROW, ID_5100A, True)
        self.assertEqual((req.mode, req.ctcss_hz, req.offset_hz), ("FM-N", 100.0, -600_000))

    def test_dstar_carries_routing_and_no_tone(self):
        req = tune_request(DSTAR, ID_5100A, tone_confirmed=True)
        self.assertEqual((req.mode, req.dv_rpt1, req.dv_rpt2, req.ctcss_hz), ("DV", "KX0CCC  B", "KX0CCC  G", None))

    def test_unusable_listing_is_refused(self):
        with self.assertRaises(ValueError):
            tune_request(DMR, ID_5100A, True)

    def test_a_request_cannot_hold_two_tones(self):
        with self.assertRaises(ValueError):
            TuneRequest(1, 1, "FM", ctcss_hz=100.0, dcs_code="023")
        with self.assertRaises(ValueError):
            TuneRequest(1, 1, "DV", ctcss_hz=100.0)

    def test_an_odd_tone_text_sends_no_tone(self):
        req = tune_request(L(147_000_000, 147_600_000, tone_up="CC1"), ID_5100A, True)
        self.assertEqual((req.ctcss_hz, req.dcs_code), (None, None))


class InterfaceTest(unittest.TestCase):
    def test_the_driver_interface_has_no_transmit_or_main_band_calls(self):
        names = {n.lower() for n, _ in inspect.getmembers(driver_module.RadioDriver) if not n.startswith("_")}
        self.assertLessEqual({"poll", "tune_sub", "close"}, names)
        for word in ("tx", "transmit", "ptt", "main", "key"):
            self.assertFalse([n for n in names if word in n], word)


class SimulatedRadioTest(unittest.TestCase):
    def test_records_commands_and_fails_without_a_link(self):
        async def run():
            radio = SimulatedRadio()
            await radio.tune_sub(tune_request(FM, ID_5100A, True))
            state = await radio.poll()
            radio.link_up = False
            with self.assertRaises(RadioError):
                await radio.tune_sub(tune_request(FM, ID_5100A, True))
            return radio, state, await radio.poll()

        radio, up, down = asyncio.run(run())
        self.assertEqual(up.sub_hz, 147_250_000)
        self.assertFalse(down.link_up)
        self.assertEqual([c for c, _ in radio.commands], ["tune_sub"])


if __name__ == "__main__":
    unittest.main()
