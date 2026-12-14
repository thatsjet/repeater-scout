"""D-STAR radio header decoder (ISC-66): confirms a D-STAR repeater by the
callsigns in the header that starts every D-STAR transmission.

A DV transmission starts with 64 bits of bit sync (1010...), the 15-bit frame
sync 111011001010000, then the radio header: 3 flag bytes, the destination
repeater (RPT2), departure repeater (RPT1), companion (UR) and own (MY)
callsigns of 8 characters each, a 4-character MY suffix, and the 16-bit
P_FCS. Those 41 bytes go out least significant bit first through a rate 1/2,
constraint length 3 convolutional code (G1 = 1 + D + D^2, G2 = 1 + D^2, two
zero tail bits: 660 bits), the 24 x 28 interleaver, and the x^7 + x^4 + 1
scrambler seeded with all ones. The modulation is GMSK at 4800 bit/s, with a 1
as a positive frequency deviation.

The demodulator works on FM-discriminator audio: either the 16-bit PCM that
scout.sdr.fm_audio makes for every confirmer, or dstar_audio's, which cuts
the channel to D-STAR's width before the discriminator and decodes headers
about 4 dB weaker. It resamples to 10 samples per bit, finds the preamble
tail and frame sync by normalized correlation (which also gives the bit
timing and the polarity), takes the frequency offset and amplitude from that
same stretch, and feeds soft bits to a Viterbi decoder. Only a header whose
P_FCS checks counts.

Sources, all published prose or tables; no code was copied from any project:
  - JARL, "Digitalization Technology Standard for Amateur Radio" (D-STAR),
    English edition 6.0a: https://www.jarl.org/English/7_dstar/STD6_0_E.pdf
    4.1.1 (bit sync, frame sync, header fields, P_FCS polynomial),
    4.1.2 (voice packet frame), Ap1 (scrambler, LSB-first order, 1 is a
    positive deviation) and Ap2 (encoder figure, interleave matrix).
  - P. Loveall AE5PL, "D-STAR Uncovered":
    https://www.qsl.net/kb9mwr/projects/dv/dstar/DSTARUncovered.pdf
    (RPT1 and RPT2 use, and that repeaters must not alter the header).
  - RFC 1662, Appendix C (the reflected CRC-CCITT FCS-16: initial 0xFFFF,
    ones' complement, least significant octet first, good residue 0xF0B8).
  - G. Cook, CRC RevEng catalogue, CRC-16/IBM-SDLC (X-25): check 0x906E.
docs/dstar.md lists what the spec leaves open and what a real recording settles.

numpy does the demodulation (Debian's python3-numpy); the header coding and
the listing match run without it.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Iterable, Iterator, Sequence, TypeVar

try:
    import numpy as np
except ImportError:  # the coding chain and match_dstar don't need it; the demodulator does
    np = None

from scout.listings import Listing
from scout.sdr import _lowpass_decimate, fm_audio, iq_from_u8

BIT_RATE = 4800
DEVIATION_HZ = 1200            # GMSK is MSK shaped: modulation index 0.5, so +-1/4 of the bit rate
PREAMBLE = (1, 0) * 32         # bit sync, 64 bits as the standard
FRAME_SYNC = (1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0, 0)
HEADER_BYTES = 41
CHANNEL_BITS = 660             # (41 * 8 + 2 tail bits) * 2

_FIELDS = (("rpt2", 8), ("rpt1", 8), ("ur", 8), ("my", 8), ("my_suffix", 4))


def crc(data: bytes) -> int:
    """P_FCS: CRC-CCITT (x^16 + x^12 + x^5 + 1) processed least significant
    bit first (0x8408), starting from 0xFFFF and inverted at the end."""
    c = 0xFFFF
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = (c >> 1) ^ 0x8408 if c & 1 else c >> 1
    return c ^ 0xFFFF


@dataclass(frozen=True)
class Header:
    """A D-STAR radio header as heard. Callsign fields keep their padding:
    "KX0ABC B" is a repeater callsign with module B."""
    flags: bytes        # 3 bytes
    rpt2: str           # destination repeater, 8 characters
    rpt1: str           # departure repeater, 8 characters
    ur: str             # companion, 8 characters, such as "CQCQCQ  "
    my: str             # own callsign, 8 characters
    my_suffix: str      # 4 characters
    fcs: int            # P_FCS as received

    @property
    def crc_ok(self) -> bool:
        return crc(self.to_bytes()[:-2]) == self.fcs

    def to_bytes(self) -> bytes:
        body = self.flags + "".join(getattr(self, name) for name, _ in _FIELDS).encode("latin-1")
        return body + self.fcs.to_bytes(2, "little")

    @classmethod
    def from_bytes(cls, data: bytes) -> Header:
        fields, i = {}, 3
        for name, width in _FIELDS:
            fields[name] = data[i:i + width].decode("latin-1")
            i += width
        return cls(flags=data[:3], fcs=int.from_bytes(data[39:41], "little"), **fields)


def make_header(rpt1: str, rpt2: str, my: str, ur: str = "CQCQCQ", my_suffix: str = "",
                flags: bytes = b"\x00\x00\x00") -> Header:
    """A header to transmit, padded with spaces and with its P_FCS computed."""
    values = {"rpt2": rpt2, "rpt1": rpt1, "ur": ur, "my": my, "my_suffix": my_suffix}
    for name, width in _FIELDS:
        if len(values[name]) > width:
            raise ValueError(f"{name} {values[name]!r} is longer than {width} characters")
        values[name] = values[name].ljust(width)
    h = Header(flags=flags, fcs=0, **values)
    return Header(flags=flags, fcs=crc(h.to_bytes()[:-2]), **values)


# The convolutional encoder's trellis. State is (X1 << 1) | X2, X1 the newer bit.
# For each state and input bit: next state and the two outputs, G1 then G2.
def _branch(state: int, bit: int) -> tuple[int, int, int]:
    x1, x2 = state >> 1, state & 1
    return (bit << 1) | x1, bit ^ x1 ^ x2, bit ^ x2


_TRELLIS = tuple(tuple(_branch(s, b) for b in (0, 1)) for s in range(4))

# Ap2.2: encoded bit k sits at row k % 24, column k // 24 of the matrix, and the
# rows go out in order (12 rows of 28 bits, then 12 of 27).
_ORDER = tuple(c * 24 + r for r in range(24) for c in range(28) if c * 24 + r < CHANNEL_BITS)


def _scramble_sequence(n: int) -> tuple[int, ...]:
    reg = [1] * 7                     # reg[0] takes the feedback; taps at stages 4 and 7
    out = []
    for _ in range(n):
        fb = reg[3] ^ reg[6]
        out.append(fb)
        reg = [fb] + reg[:6]
    return tuple(out)


_SCRAMBLE = _scramble_sequence(CHANNEL_BITS)


def encode(data: bytes) -> list[int]:
    """41 header bytes (fields and P_FCS) to the 660 bits sent after the frame sync."""
    if len(data) != HEADER_BYTES:
        raise ValueError(f"a radio header is {HEADER_BYTES} bytes, not {len(data)}")
    bits = [(byte >> i) & 1 for byte in data for i in range(8)] + [0, 0]
    coded, state = [], 0
    for b in bits:
        state, g1, g2 = _TRELLIS[state][b]
        coded += (g1, g2)
    return [coded[k] ^ s for k, s in zip(_ORDER, _SCRAMBLE)]


def decode(soft: Sequence[float]) -> bytes:
    """660 received values (positive for a 1, larger for surer) to the 41
    header bytes the soft-decision Viterbi decoder finds likeliest. Bit
    errors it can't correct show up as a failed P_FCS."""
    coded = [0.0] * CHANNEL_BITS
    for j, (k, s) in enumerate(zip(_ORDER, _SCRAMBLE)):
        coded[k] = -soft[j] if s else soft[j]
    metric = [0.0, float("-inf"), float("-inf"), float("-inf")]
    history = []
    for t in range(0, CHANNEL_BITS, 2):
        r1, r2 = coded[t], coded[t + 1]
        new = [float("-inf")] * 4
        back = [(0, 0)] * 4
        for state in range(4):
            if metric[state] == float("-inf"):
                continue
            for bit in (0, 1):
                nxt, g1, g2 = _TRELLIS[state][bit]
                m = metric[state] + (r1 if g1 else -r1) + (r2 if g2 else -r2)
                if m > new[nxt]:
                    new[nxt], back[nxt] = m, (state, bit)
        metric = new
        history.append(back)
    bits, state = [], 0               # the two tail bits leave the encoder in state 0
    for back in reversed(history):
        state, bit = back[state]
        bits.append(bit)
    bits.reverse()
    return bytes(sum(bits[i * 8 + j] << j for j in range(8)) for i in range(HEADER_BYTES))


# The GMSK modem. It needs numpy.

def _need_numpy() -> None:
    if np is None:
        raise RuntimeError("the D-STAR demodulator needs numpy: sudo apt install python3-numpy")


def modulate(bits: Sequence[int], rate: float, bt: float = 0.5):
    """Unit-amplitude complex baseband GMSK at `rate` samples per second: a 1
    is +1200 Hz and a 0 is -1200 Hz, through a Gaussian filter of
    bandwidth-time product `bt`. For tests; Repeater Scout never transmits."""
    _need_numpy()
    fine = 32                                             # samples per bit before resampling
    nrz = np.repeat(2.0 * np.asarray(bits, dtype=float) - 1.0, fine)
    t = np.arange(-2 * fine, 2 * fine + 1) / fine         # in bits
    sigma = np.sqrt(np.log(2)) / (2 * np.pi * bt)
    g = np.exp(-t ** 2 / (2 * sigma ** 2))
    freq = np.convolve(nrz, g / g.sum(), "same") * DEVIATION_HZ
    phase = np.concatenate(([0.0], np.cumsum(freq) * 2 * np.pi / (BIT_RATE * fine)))
    n = int(len(bits) * rate / BIT_RATE)
    return np.exp(1j * np.interp(np.arange(n) * BIT_RATE * fine / rate, np.arange(len(phase)), phase))


SPB = 10                                      # samples per bit the demodulator works at
_PREAMBLE_TAIL = 16                           # bits of bit sync the sync search also matches
_TEMPLATE = PREAMBLE[-_PREAMBLE_TAIL:] + FRAME_SYNC
SYNC_THRESHOLD = 0.6                          # normalized correlation that counts as a sync


def find_headers(audio, rate: int) -> Iterator[Header]:
    """Every header after a frame sync in FM-discriminator audio (16-bit PCM
    bytes, as scout.sdr.fm_audio returns, or an array), earliest first, with
    or without a good P_FCS."""
    _need_numpy()
    if isinstance(audio, (bytes, bytearray, memoryview)):
        x = np.frombuffer(audio, dtype="<i2").astype(float)
    else:
        x = np.asarray(audio, dtype=float)
    x = _resample(x, rate, BIT_RATE * SPB)
    if len(x) < (len(_TEMPLATE) + CHANNEL_BITS) * SPB:   # too short to hold a header
        return
    x = np.convolve(x, np.ones(SPB) / SPB, "same")       # average over one bit
    template = np.array(_TEMPLATE) * 2.0 - 1.0
    for start in _syncs(x, template):
        # The template's samples against its bits: the slope is the deviation
        # (negative when the polarity is inverted), the intercept the frequency offset.
        level, offset = np.polyfit(template, x[start:start + len(template) * SPB:SPB], 1)
        first = start + len(template) * SPB
        samples = x[first:first + CHANNEL_BITS * SPB:SPB]
        if len(samples) < CHANNEL_BITS:
            continue
        # Clipping at the nominal level keeps FM clicks from outvoting good bits.
        soft = np.clip((samples - offset) / level, -1.0, 1.0)
        yield Header.from_bytes(decode(soft.tolist()))


def decode_header(audio, rate: int) -> Header | None:
    """The first header in the audio whose P_FCS checks, or None."""
    return next((h for h in find_headers(audio, rate) if h.crc_ok), None)


CHANNEL_CUTOFF_HZ = 4_000
DSTAR_AUDIO_RATE = BIT_RATE * SPB


def dstar_audio(iq, sample_rate: int, center_hz: int, freq_hz: int) -> bytes:
    """scout.sdr.fm_audio for a D-STAR channel: the same shift, filters and
    discriminator, then the channel cut to 4 kHz either side before the
    discriminator, and DSTAR_AUDIO_RATE (48 kHz) out from a 2.4 MS/s capture.
    Headers decode about 4 dB weaker than through fm_audio's 12.5 kHz
    channel, but the carrier must be within about 2 kHz of the listed
    frequency, where fm_audio's channel takes 8 kHz (docs/dstar.md)."""
    _need_numpy()
    t = np.arange(len(iq), dtype=np.float64) / sample_rate
    x = iq * np.exp(-2j * np.pi * (freq_hz - center_hz) * t).astype(np.complex64)
    stage1 = sample_rate // 240_000 or 1                    # to 240 kHz
    x = _lowpass_decimate(x, sample_rate, 100_000, stage1)
    rate = sample_rate // stage1
    stage2 = max(1, rate // DSTAR_AUDIO_RATE)                # to 48 kHz
    x = _lowpass_decimate(x, rate, 12_500, stage2)
    x = _lowpass_decimate(x, rate // stage2, CHANNEL_CUTOFF_HZ, 1)
    audio = np.angle(x[1:] * np.conj(x[:-1]))
    peak = float(np.max(np.abs(audio))) or 1.0
    return (np.clip(audio / peak * 0.9, -1, 1) * 32767).astype("<i2").tobytes()


def _resample(x, rate: int, out_rate: int):
    """Band-limited resampling through the FFT."""
    if rate == out_rate or len(x) == 0:
        return x
    n = int(round(len(x) * out_rate / rate))
    spectrum = np.fft.rfft(x)
    out = np.zeros(n // 2 + 1, dtype=complex)
    m = min(len(out), len(spectrum))
    out[:m] = spectrum[:m]
    return np.fft.irfft(out, n) * (n / len(x))


def _syncs(x, template) -> list[int]:
    """The sample of the template's first bit wherever the preamble tail and
    frame sync line up, either polarity, keeping the strongest within 8 bits."""
    t = template - template.mean()
    k = len(t)
    ncc = np.zeros(len(x))
    for phase in range(SPB):
        xs = x[phase::SPB]
        if len(xs) < k:
            continue
        corr = np.correlate(xs, t, "valid")
        s1 = np.convolve(xs, np.ones(k), "valid")
        s2 = np.convolve(xs * xs, np.ones(k), "valid")
        energy = np.sqrt(np.maximum(s2 - s1 * s1 / k, 1e-12) * float(t @ t))
        ncc[phase::SPB][:len(corr)] = corr / energy
    peaks = np.flatnonzero(np.abs(ncc) >= SYNC_THRESHOLD)
    taken: list[int] = []
    for i in peaks[np.argsort(-np.abs(ncc[peaks]))]:
        if all(abs(i - j) > 8 * SPB for j in taken):
            taken.append(int(i))
    return sorted(taken)


ListingT = TypeVar("ListingT", bound=Listing)


def _station(field: str) -> tuple[str, str]:
    """An 8-character D-STAR callsign field as (callsign, module)."""
    field = field.ljust(8)
    return field[:7].strip(), field[7].strip()


def match_dstar(header: Header, listings: Iterable[ListingT]) -> ListingT | None:
    """The listing a header confirms: one whose repeater callsign and module
    is the header's RPT1 (local traffic) or RPT2 (traffic the gateway sends
    to this repeater). Only a header with a good P_FCS confirms anything."""
    if not header.crc_ok:
        return None
    heard = {_station(header.rpt1), _station(header.rpt2)}
    for listing in listings:
        station = _station(listing.dstar_repeater or "")
        if station[0] and station in heard:
            return listing
    return None


def main(argv: list[str] | None = None) -> int:
    """Lists the headers in an IQ recording (rtl_sdr's 8-bit format), through
    both dstar_audio and fm_audio, for checking the decoder against a real
    repeater. Noise and voice frames make a few false syncs a second, so
    headers with a bad P_FCS are only counted unless --all is given."""
    p = argparse.ArgumentParser(prog="python3 -m scout.dstar", description=main.__doc__)
    p.add_argument("recording", help="8-bit IQ file, as rtl_sdr writes")
    p.add_argument("--center", type=int, required=True, help="frequency the recording was tuned to, Hz")
    p.add_argument("--freq", type=int, required=True, help="the repeater's output frequency, Hz")
    p.add_argument("--rate", type=int, default=2_400_000, help="sample rate, default 2400000")
    p.add_argument("--all", action="store_true", help="also list headers with a bad P_FCS")
    args = p.parse_args(argv)
    with open(args.recording, "rb") as f:
        iq = iq_from_u8(f.read())
    paths = (("dstar_audio", dstar_audio(iq, args.rate, args.center, args.freq), DSTAR_AUDIO_RATE),
             ("fm_audio", fm_audio(iq, args.rate, args.center, args.freq, 16_000), 16_000))
    for name, audio, rate in paths:
        headers = list(find_headers(audio, rate))
        for h in headers:
            if h.crc_ok or args.all:
                print(f"{name}: {'CRC ok ' if h.crc_ok else 'CRC bad'}  RPT1 {h.rpt1!r}  RPT2 {h.rpt2!r}  "
                      f"UR {h.ur!r}  MY {h.my!r}/{h.my_suffix!r}  flags {h.flags.hex()}")
        good = sum(h.crc_ok for h in headers)
        print(f"{name}: {good} header(s) with a good P_FCS, {len(headers) - good} sync(s) without")
    return 0


if __name__ == "__main__":
    sys.exit(main())
