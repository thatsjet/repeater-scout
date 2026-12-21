"""Measures where scout/dstar.py stops decoding headers, on synthetic signals
through the same path a real capture takes: GMSK at 2.4 MS/s with a frequency
offset, white noise, 8-bit IQ as rtl_tcp sends it, then either
scout.sdr.fm_audio at 16 kHz (--path fm) or scout.dstar.dstar_audio
(--path dstar), then decode_header.

  python3 tools/dstar_limit.py [--path dstar] [--trials 100] [--ebn0 6 8 10] [--offset 500]

For each Eb/N0 it prints the share of headers decoded with a good P_FCS, the
share with no sync found near the header, and the channel bit error rate
going into the Viterbi decoder where a sync was found. Eb/N0 is the signal's
energy per bit over the noise density across the 2.4 MHz capture. Needs numpy.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from scout import dstar  # noqa: E402
from scout.sdr import DSTAR_AUDIO_RATE, dstar_audio, fm_audio, iq_from_u8  # noqa: E402

FS = 2_400_000
CENTER, FREQ = 146_100_000, 146_000_000   # the channel sits 100 kHz off centre, as scout.listen tunes
NOISE_RMS = 0.25                          # complex noise rms in the 8-bit range, clear of clipping
PATHS = {
    "fm": lambda iq: (fm_audio(iq, FS, CENTER, FREQ, 16_000), 16_000),
    "dstar": lambda iq: (dstar_audio(iq, FS, CENTER, FREQ), DSTAR_AUDIO_RATE),
}


def capture(bits, ebn0_db: float, offset_hz: float, rng, clock_ppm: float = 0.0) -> bytes:
    """8-bit IQ bytes holding a quiet lead-in, the transmission, and a tail."""
    sig = dstar.modulate(bits, FS / (1 + clock_ppm * 1e-6))
    lead, tail = int(0.05 * FS), int(0.05 * FS)
    n = lead + len(sig) + tail
    x = np.zeros(n, dtype=complex)
    x[lead:lead + len(sig)] = sig
    t = np.arange(n) / FS
    amplitude = np.sqrt(10 ** (ebn0_db / 10) * dstar.BIT_RATE / FS) * NOISE_RMS
    x *= amplitude * np.exp(2j * np.pi * (FREQ - CENTER + offset_hz) * t)
    x += NOISE_RMS / np.sqrt(2) * (rng.normal(size=n) + 1j * rng.normal(size=n))
    out = np.empty(2 * n, dtype=np.uint8)
    out[0::2] = np.clip(np.round(127.5 + 127.5 * x.real), 0, 255)
    out[1::2] = np.clip(np.round(127.5 + 127.5 * x.imag), 0, 255)
    return out.tobytes()


def trial(path: str, ebn0_db: float, offset_hz: float, rng, clock_ppm: float = 0.0):
    """(decoded, channel bit errors, or None when no sync was found near the header)."""
    header = dstar.make_header("KX0ABC B", "KX0ABC G", f"KX0{rng.integers(100, 999)}")
    channel = dstar.encode(header.to_bytes())
    bits = list(dstar.PREAMBLE + dstar.FRAME_SYNC) + channel + list(rng.integers(0, 2, 480))
    audio, rate = PATHS[path](iq_from_u8(capture(bits, ebn0_db, offset_hz, rng, clock_ppm)))
    seen = []
    real_decode = dstar.decode
    dstar.decode = lambda soft: (seen.append(soft), real_decode(soft))[1]
    try:
        got = dstar.decode_header(audio, rate)
    finally:
        dstar.decode = real_decode
    errors = min((sum((s > 0) != b for s, b in zip(soft, channel)) for soft in seen), default=None)
    if errors is not None and errors > dstar.CHANNEL_BITS // 4:      # a sync somewhere else
        errors = None
    return got == header, errors


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--path", choices=sorted(PATHS), default="dstar")
    p.add_argument("--trials", type=int, default=100)
    p.add_argument("--ebn0", type=float, nargs="+", default=[5, 6, 7, 8, 9, 10, 12, 14])
    p.add_argument("--offset", type=float, default=500.0, help="carrier offset from the listing, Hz")
    p.add_argument("--clock-ppm", type=float, default=0.0, help="transmitter bit clock error")
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()
    rng = np.random.default_rng(args.seed)
    print(f"path {args.path}, {args.trials} trials per row, offset {args.offset:+.0f} Hz, "
          f"clock {args.clock_ppm:+.0f} ppm")
    print("Eb/N0 dB  decoded  no sync  channel BER")
    for ebn0 in args.ebn0:
        results = [trial(args.path, ebn0, args.offset, rng, args.clock_ppm) for _ in range(args.trials)]
        decoded = sum(ok for ok, _ in results)
        synced = [e for _, e in results if e is not None]
        ber = sum(synced) / (len(synced) * dstar.CHANNEL_BITS) if synced else float("nan")
        print(f"{ebn0:8.1f}  {decoded / args.trials:7.0%}  {(args.trials - len(synced)) / args.trials:7.0%}"
              f"  {ber:11.4f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
