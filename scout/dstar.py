"""D-STAR radio header decoder: confirms a D-STAR repeater by the
callsigns in the header that starts every D-STAR transmission.

find_headers() takes FM-discriminator audio, as scout.sdr.dstar_audio makes
it, and decodes the header after each frame sync. match_dstar() confirms a
listing only from a header whose P_FCS checks. docs/dstar.md gives the
receive chain step by step, the JARL standard and the other sources it
follows (no code was copied from any project), and its measured limits.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Iterable, Iterator, Sequence, TypeVar

import numpy as np

from scout.listings import Listing
from scout.sdr import DSTAR_AUDIO_RATE, dstar_audio, iq_from_u8

BIT_RATE = 4800
PREAMBLE = (1, 0) * 32         # bit sync, 64 bits as the standard
FRAME_SYNC = (1, 1, 1, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0, 0)
HEADER_BYTES = 41
CHANNEL_BITS = 660             # (41 * 8 + 2 tail bits) * 2

FIELDS = (("rpt2", 8), ("rpt1", 8), ("ur", 8), ("my", 8), ("my_suffix", 4))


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
        body = self.flags + "".join(getattr(self, name) for name, _ in FIELDS).encode("latin-1")
        return body + self.fcs.to_bytes(2, "little")

    @classmethod
    def from_bytes(cls, data: bytes) -> Header:
        fields, i = {}, 3
        for name, width in FIELDS:
            fields[name] = data[i:i + width].decode("latin-1")
            i += width
        return cls(flags=data[:3], fcs=int.from_bytes(data[39:41], "little"), **fields)


# The convolutional encoder's trellis. State is (X1 << 1) | X2, X1 the newer bit.
# For each state and input bit: next state and the two outputs, G1 then G2.
def _branch(state: int, bit: int) -> tuple[int, int, int]:
    x1, x2 = state >> 1, state & 1
    return (bit << 1) | x1, bit ^ x1 ^ x2, bit ^ x2


TRELLIS = tuple(tuple(_branch(s, b) for b in (0, 1)) for s in range(4))

# Ap2.2: encoded bit k sits at row k % 24, column k // 24 of the matrix, and the
# rows go out in order (12 rows of 28 bits, then 12 of 27).
ORDER = tuple(c * 24 + r for r in range(24) for c in range(28) if c * 24 + r < CHANNEL_BITS)


def _scramble_sequence(n: int) -> tuple[int, ...]:
    reg = [1] * 7                     # reg[0] takes the feedback; taps at stages 4 and 7
    out = []
    for _ in range(n):
        fb = reg[3] ^ reg[6]
        out.append(fb)
        reg = [fb] + reg[:6]
    return tuple(out)


SCRAMBLE = _scramble_sequence(CHANNEL_BITS)


def decode(soft: Sequence[float]) -> bytes:
    """660 received values (positive for a 1, larger for surer) to the 41
    header bytes the soft-decision Viterbi decoder finds likeliest. Bit
    errors it can't correct show up as a failed P_FCS."""
    coded = [0.0] * CHANNEL_BITS
    for j, (k, s) in enumerate(zip(ORDER, SCRAMBLE)):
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
                nxt, g1, g2 = TRELLIS[state][bit]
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


SPB = 10                                      # samples per bit the demodulator works at
_PREAMBLE_TAIL = 16                           # bits of bit sync the sync search also matches
_TEMPLATE = PREAMBLE[-_PREAMBLE_TAIL:] + FRAME_SYNC
SYNC_THRESHOLD = 0.6                          # normalized correlation that counts as a sync


def find_headers(audio, rate: int) -> Iterator[Header]:
    """Every header after a frame sync in FM-discriminator audio (16-bit PCM
    bytes, as scout.sdr.dstar_audio returns, or an array), earliest first,
    with or without a good P_FCS."""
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
    """Lists the headers in an IQ recording (rtl_sdr's 8-bit format), for
    checking the decoder against a real repeater. Noise and voice frames make
    a few false syncs a second, so headers with a bad P_FCS are only counted
    unless --all is given."""
    p = argparse.ArgumentParser(prog="python3 -m scout.dstar", description=main.__doc__)
    p.add_argument("recording", help="8-bit IQ file, as rtl_sdr writes")
    p.add_argument("--center", type=int, required=True, help="frequency the recording was tuned to, Hz")
    p.add_argument("--freq", type=int, required=True, help="the repeater's output frequency, Hz")
    p.add_argument("--rate", type=int, default=2_400_000, help="sample rate, default 2400000")
    p.add_argument("--all", action="store_true", help="also list headers with a bad P_FCS")
    args = p.parse_args(argv)
    with open(args.recording, "rb") as f:
        iq = iq_from_u8(f.read())
    headers = list(find_headers(dstar_audio(iq, args.rate, args.center, args.freq), DSTAR_AUDIO_RATE))
    for h in headers:
        if h.crc_ok or args.all:
            print(f"{'CRC ok ' if h.crc_ok else 'CRC bad'}  RPT1 {h.rpt1!r}  RPT2 {h.rpt2!r}  "
                  f"UR {h.ur!r}  MY {h.my!r}/{h.my_suffix!r}  flags {h.flags.hex()}")
    good = sum(h.crc_ok for h in headers)
    print(f"{good} header(s) with a good P_FCS, {len(headers) - good} sync(s) without")
    return 0


if __name__ == "__main__":
    sys.exit(main())
