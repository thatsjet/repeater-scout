"""Tests for scout/dstar.py (ISC-66). The header coding and matching tests
run anywhere; the modem tests need numpy and skip without it.

Expected values come from the JARL D-STAR standard (Ap1, Ap2), RFC 1662 and
the CRC RevEng catalogue, worked by hand, not from the code under test.
Every callsign here is made up, with the repo's KX0 test prefix, and no
RepeaterBook data is used.
"""

from __future__ import annotations

import random
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout import dstar  # noqa: E402
from scout.dstar import (FRAME_SYNC, PREAMBLE, Header, crc, decode, decode_header, encode,  # noqa: E402
                         find_headers, make_header, match_dstar)
from scout.listings import StoredListing  # noqa: E402

np = dstar.np
if np is not None:
    sys.path.insert(0, str(ROOT / "tools"))
    import dstar_limit  # noqa: E402
    from scout.sdr import fm_audio, iq_from_u8  # noqa: E402

HEADER = make_header(rpt1="KX0ABC B", rpt2="KX0ABC G", my="KX0ZZZ", my_suffix="5100")


def hard(bits):
    return [1.0 if b else -1.0 for b in bits]


class CodingTest(unittest.TestCase):
    def test_crc_check_value(self):
        # CRC RevEng catalogue, CRC-16/IBM-SDLC (X-25): check=0x906e.
        self.assertEqual(crc(b"123456789"), 0x906E)

    def test_header_layout(self):
        data = HEADER.to_bytes()
        self.assertEqual(len(data), 41)
        self.assertEqual(data[3:11], b"KX0ABC G")          # destination repeater (RPT2) first
        self.assertEqual(data[11:19], b"KX0ABC B")         # then departure repeater (RPT1)
        self.assertEqual(data[19:27], b"CQCQCQ  ")
        self.assertEqual(data[27:35], b"KX0ZZZ  ")
        self.assertEqual(data[35:39], b"5100")
        # P_FCS goes out low byte first, so the CRC over the whole header
        # leaves RFC 1662's good residue, 0xF0B8, before the final inversion.
        self.assertEqual(crc(data) ^ 0xFFFF, 0xF0B8)

    def test_all_zero_header_sends_the_scrambler_sequence(self):
        # Zeros code to zeros, so what's left is the x^7 + x^4 + 1 sequence
        # from all ones (Ap1.1), worked by hand from the spec's figure. It
        # repeats every 127 bits.
        sent = encode(bytes(41))
        self.assertEqual("".join(map(str, sent[:16])), "0000111011110010")
        self.assertEqual(sent[127:254], sent[:127])
        self.assertIn(1, sent[:127])

    def test_one_input_bit_lands_where_the_interleave_matrix_says(self):
        # Flag 1's LSB goes in first. G1 = 1 + D + D^2 and G2 = 1 + D^2 turn a
        # lone 1 into the pairs 11, 10, 11: coded bits 0, 1, 2, 4 and 5. The
        # Ap2.2 matrix sends coded bit k in row k % 24, column k // 24, rows
        # of 28 in order, so they go out 0, 28, 56, 112 and 140.
        lone = encode(b"\x01" + bytes(40))
        base = encode(bytes(41))
        self.assertEqual([j for j in range(660) if lone[j] != base[j]], [0, 28, 56, 112, 140])

    def test_round_trip(self):
        sent = encode(HEADER.to_bytes())
        self.assertEqual(len(sent), 660)
        got = Header.from_bytes(decode(hard(sent)))
        self.assertEqual(got, HEADER)
        self.assertTrue(got.crc_ok)
        self.assertEqual(got.rpt1, "KX0ABC B")

    def test_viterbi_corrects_scattered_errors(self):
        sent = encode(HEADER.to_bytes())
        received = list(sent)
        for j in range(5, 660, 66):                        # 10 errors
            received[j] ^= 1
        self.assertEqual(decode(hard(received)), HEADER.to_bytes())

    def test_interleaver_and_viterbi_correct_a_burst(self):
        sent = encode(HEADER.to_bytes())
        received = list(sent)
        for j in range(300, 324):                          # 24 bits in a row, as a fade would
            received[j] ^= 1
        self.assertEqual(decode(hard(received)), HEADER.to_bytes())

    def test_too_many_errors_fail_the_crc(self):
        sent = encode(HEADER.to_bytes())
        rng = random.Random(3)
        received = list(sent)
        for j in rng.sample(range(660), 120):
            received[j] ^= 1
        got = Header.from_bytes(decode(hard(received)))
        self.assertNotEqual(got.to_bytes(), HEADER.to_bytes())
        self.assertFalse(got.crc_ok)

    def test_wrong_fcs_fails_the_crc(self):
        self.assertFalse(replace(HEADER, fcs=HEADER.fcs ^ 1).crc_ok)
        self.assertFalse(Header.from_bytes(HEADER.to_bytes()[:-1] + b"\x00").crc_ok)

    def test_field_too_long(self):
        with self.assertRaises(ValueError):
            make_header(rpt1="KX0ABCDE B", rpt2="", my="KX0ZZZ")


def listing(id_: int, repeater: str | None, gateway: str | None = None) -> StoredListing:
    return StoredListing(callsign="KX0ABC", output_hz=145_190_000,
                         input_hz=144_590_000, icom_mode="DV" if repeater else "FM", tone_up=None,
                         tone_down=None, latitude=45.0, longitude=-122.0, position_exact=True,
                         location="Testville", county="Alpha", state="Oregon",
                         modes="DSTAR" if repeater else "FM", dstar_repeater=repeater,
                         dstar_gateway=gateway, id=id_)


class MatchTest(unittest.TestCase):
    ON_FREQUENCY = [listing(1, None), listing(2, "KX0ABC C", "KX0ABC G"), listing(3, "KX0ABC B", "KX0ABC G")]

    def test_local_traffic_names_the_repeater_in_rpt1(self):
        self.assertEqual(match_dstar(HEADER, self.ON_FREQUENCY).id, 3)

    def test_gateway_traffic_names_the_repeater_in_rpt2(self):
        h = make_header(rpt1="KX0ABC G", rpt2="KX0ABC B", my="KX0YYY")
        self.assertEqual(match_dstar(h, self.ON_FREQUENCY).id, 3)

    def test_local_only_header_with_blank_rpt2(self):
        h = make_header(rpt1="KX0ABC C", rpt2="", my="KX0YYY")
        self.assertEqual(match_dstar(h, self.ON_FREQUENCY).id, 2)

    def test_other_repeater_on_the_same_frequency(self):
        h = make_header(rpt1="KX0XYZ B", rpt2="KX0XYZ G", my="KX0YYY")
        self.assertIsNone(match_dstar(h, self.ON_FREQUENCY))

    def test_module_must_match(self):
        h = make_header(rpt1="KX0ABC A", rpt2="KX0ABC G", my="KX0YYY")
        self.assertIsNone(match_dstar(h, self.ON_FREQUENCY))

    def test_gateway_alone_confirms_nothing(self):
        h = make_header(rpt1="KX0ABC G", rpt2="", my="KX0YYY")
        self.assertIsNone(match_dstar(h, self.ON_FREQUENCY))

    def test_bad_crc_confirms_nothing(self):
        self.assertIsNone(match_dstar(replace(HEADER, fcs=HEADER.fcs ^ 0x8000), self.ON_FREQUENCY))

    def test_blank_header_fields_match_no_listing(self):
        h = make_header(rpt1="", rpt2="", my="KX0YYY")
        self.assertIsNone(match_dstar(h, [listing(4, "        ")] + self.ON_FREQUENCY))


def transmission(header: Header, rng) -> list[int]:
    """Bit sync, frame sync, the coded header, then 100 ms of stand-in voice frames."""
    return list(PREAMBLE + FRAME_SYNC) + encode(header.to_bytes()) + list(rng.integers(0, 2, 480))


def narrow(raw: bytes) -> bytes:
    return dstar.dstar_audio(iq_from_u8(raw), dstar_limit.FS, dstar_limit.CENTER, dstar_limit.FREQ)


@unittest.skipIf(np is None, "needs numpy")
class ModemTest(unittest.TestCase):
    """Whole transmissions as 8-bit IQ at 2.4 MS/s, through the real
    demodulation path. The Eb/N0 values sit about 4 dB above where 90% of
    headers decode (docs/dstar.md)."""

    def setUp(self):
        self.rng = np.random.default_rng(66)

    def test_header_through_dstar_audio(self):
        raw = dstar_limit.capture(transmission(HEADER, self.rng), ebn0_db=12, offset_hz=1_000, rng=self.rng)
        self.assertEqual(decode_header(narrow(raw), dstar.DSTAR_AUDIO_RATE), HEADER)

    def test_header_through_fm_audio(self):  # what scout.listen hands its confirmers today
        raw = dstar_limit.capture(transmission(HEADER, self.rng), ebn0_db=18, offset_hz=-3_000, rng=self.rng)
        audio = fm_audio(iq_from_u8(raw), dstar_limit.FS, dstar_limit.CENTER, dstar_limit.FREQ, 16_000)
        self.assertEqual(decode_header(audio, 16_000), HEADER)

    def test_inverted_discriminator(self):
        raw = dstar_limit.capture(transmission(HEADER, self.rng), ebn0_db=12, offset_hz=500, rng=self.rng)
        audio = -np.frombuffer(narrow(raw), dtype="<i2").astype(float)
        self.assertEqual(decode_header(audio, dstar.DSTAR_AUDIO_RATE), HEADER)

    def test_transmitter_clock_off_by_200_ppm(self):
        raw = dstar_limit.capture(transmission(HEADER, self.rng), ebn0_db=12, offset_hz=500, rng=self.rng,
                                  clock_ppm=200)
        self.assertEqual(decode_header(narrow(raw), dstar.DSTAR_AUDIO_RATE), HEADER)

    def test_two_transmissions_in_one_listen(self):
        other = make_header(rpt1="KX0XYZ B", rpt2="KX0XYZ G", my="KX0YYY")
        bits = transmission(other, self.rng) + [0] * 2400 + transmission(HEADER, self.rng)
        raw = dstar_limit.capture(bits, ebn0_db=14, offset_hz=500, rng=self.rng)
        heard = [h for h in find_headers(narrow(raw), dstar.DSTAR_AUDIO_RATE) if h.crc_ok]
        self.assertEqual(heard, [other, HEADER])

    def test_corrupted_header_is_heard_but_rejected(self):
        bad = replace(HEADER, fcs=HEADER.fcs ^ 0x0101)
        raw = dstar_limit.capture(transmission(bad, self.rng), ebn0_db=14, offset_hz=500, rng=self.rng)
        audio = narrow(raw)
        self.assertIsNone(decode_header(audio, dstar.DSTAR_AUDIO_RATE))
        self.assertIn(bad, list(find_headers(audio, dstar.DSTAR_AUDIO_RATE)))

    def test_noise_alone_gives_no_header(self):
        silent = dstar_limit.capture([0] * 9600, ebn0_db=-200, offset_hz=0, rng=self.rng)   # two seconds
        self.assertIsNone(decode_header(narrow(silent), dstar.DSTAR_AUDIO_RATE))

    def test_audio_too_short_for_a_header(self):
        self.assertIsNone(decode_header(b"", 16_000))
        raw = dstar_limit.capture(transmission(HEADER, self.rng)[:400], ebn0_db=20, offset_hz=0, rng=self.rng)
        self.assertIsNone(decode_header(narrow(raw)[:4000], dstar.DSTAR_AUDIO_RATE))

    def test_joining_mid_transmission_gives_no_header(self):
        voice = list(self.rng.integers(0, 2, 9600))       # two seconds of frames, no header
        raw = dstar_limit.capture(voice, ebn0_db=14, offset_hz=500, rng=self.rng)
        self.assertIsNone(decode_header(narrow(raw), dstar.DSTAR_AUDIO_RATE))


if __name__ == "__main__":
    unittest.main()
