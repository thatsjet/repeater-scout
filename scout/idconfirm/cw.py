"""CW: a repeater's Morse ID (ISC-15).

  1. Decimate to about 3 kHz, enough for keyed tones up to 1200 Hz.
  2. Find the keyed tone: Goertzel power every 20 Hz from 400 to 1200 Hz in
     32 ms frames, each frame's spectrum normalized so that loud voice can't
     outvote a quieter steady tone, then interpolate the peak.
  3. Build the on/off envelope: Goertzel power at that tone in 10 ms windows
     every 2.5 ms. Find the on and off levels, and switch halfway between
     them in amplitude, with 1 dB of hysteresis.
  4. Estimate the dot length: the length that best explains every mark as 1
     or 3 dots and every gap as 1, 3 or 7, in log terms, so jitter in a long
     element weighs no more than in a short one. Gaps resolve IDs that are all
     dots or all dashes. Noise shifts every edge alike, so the fit also finds
     that shift and takes it out.
  5. Repeat 3 and 4 with a window half a dot long, a filter matched to this
     ID's speed, treating any run under 0.4 dot as noise. This pass alone
     decides whether the timing is Morse at all.
  6. Read the elements into letters, digits and the slash.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from scout.idconfirm.audio import Audio, decimate, goertzel

MORSE = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E", "..-.": "F", "--.": "G", "....": "H",
    "..": "I", ".---": "J", "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O", ".--.": "P",
    "--.-": "Q", ".-.": "R", "...": "S", "-": "T", "..-": "U", "...-": "V", ".--": "W", "-..-": "X",
    "-.--": "Y", "--..": "Z", "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9", "-..-.": "/",
}
UNKNOWN = "*"            # a character that isn't in MORSE; it breaks a callsign

LOW_HZ, HIGH_HZ, STEP_HZ = 400, 1200, 20
SCAN_FRAME_S = 0.032
WINDOW_S, HOP_S = 0.010, 0.0025
MIN_RUN_S = 0.012        # shorter blips merge into their neighbors; a dot at 40 WPM is 30 ms
UNIT_RANGE_S = (0.030, 0.130)   # dot lengths searched: 40 down to 9 WPM
MIN_MARKS = 4
MIN_SEPARATION = 1.0     # on vs. off level, in log10 power: 10 dB
HYSTERESIS = 0.1         # either side of the threshold, in log10 power: 1 dB
# Mean |log(duration / nearest multiple of the dot)| on the second pass.
# Measured on synthetic audio: IDs with ±15% timing jitter, up to -9 dB SNR,
# reach 0.108; voice, 60 clips, starts at 0.152.
MAX_FIT_ERROR = 0.13
# A reading puts at least this share of the gaps inside characters. Every
# callsign does: one digit alone has four. The alias of an all-dot ID, a
# third of its dot length, reads every dot as a T and puts none there.
MIN_INSIDE_GAPS = 0.25


@dataclass(frozen=True)
class Cw:
    text: str            # "KX0ABC/R"; words split by spaces, UNKNOWN for an unreadable character
    tone_hz: float
    wpm: float


def decode(audio: Audio) -> Cw | None:
    """The Morse in the audio, or None when there's no keyed tone to read."""
    factor = max(1, int(audio.rate / 2700))
    rate = audio.rate / factor
    x = decimate(audio.samples, factor)
    tone_hz = _find_tone(x, rate)
    first = _elements(x, rate, tone_hz, WINDOW_S, MIN_RUN_S)
    if first is None:
        return None
    _, dot, _ = first
    second = _elements(x, rate, tone_hz, dot / 2, 0.4 * dot)
    if second is None or second[2] > MAX_FIT_ERROR:
        return None
    runs, unit, _ = second
    return Cw(_read(runs, unit), round(tone_hz, 1), round(1.2 / unit, 1))


def _elements(x: list[float], rate: float, hz: float, window_s: float,
              min_run_s: float) -> tuple[list[tuple[bool, float]], float, float] | None:
    """The keyed runs with the edge bias taken out, the dot length and the fit
    error, read through a window_s window with runs under min_run_s taken as
    noise. None when there's nothing keyed to fit."""
    runs = _runs(_envelope(x, rate, hz, window_s), min_run_s)
    if runs is None or sum(on for on, _ in runs) < MIN_MARKS:
        return None
    unit, bias, error = _fit(runs)
    if error == math.inf:
        return None
    return [(on, d - bias if on else d + bias) for on, d in runs], unit, error


def _fit(runs: list[tuple[bool, float]]) -> tuple[float, float, float]:
    """The dot length and edge bias that best explain the runs, and the mean
    |log error| left over. A threshold crossing in noise moves every edge
    alike: each mark comes out shorter by the same bias and each gap longer,
    or the reverse. The bias is the median residual of marks and in-word gaps
    against the dot length found, which is then found again."""
    raw_marks = [d for on, d in runs if on]
    raw_gaps = [d for on, d in runs if not on]

    def corrected(bias: float) -> tuple[list[float], list[float]]:
        return [max(d - bias, 1e-3) for d in raw_marks], [max(d + bias, 1e-3) for d in raw_gaps]

    bias = 0.0
    unit, error = _fit_unit(*corrected(bias))
    for _ in range(2):
        if error == math.inf:
            break
        marks, gaps = corrected(bias)
        residuals = [d - _nearest(m, unit) * unit for d, m in zip(raw_marks, marks)]
        residuals += [_nearest(g, unit) * unit - d for d, g in zip(raw_gaps, gaps) if g < 5 * unit]
        bias = max(-0.4 * unit, min(0.4 * unit, statistics.median(residuals)))
        unit, error = _fit_unit(*corrected(bias))
    return unit, bias, error


def _nearest(d: float, unit: float) -> int:
    """1 or 3: whichever multiple of the dot d is closer to, in log terms."""
    return 1 if d < math.sqrt(3) * unit else 3


def _find_tone(x: list[float], rate: float) -> float:
    n = round(SCAN_FRAME_S * rate)
    freqs = list(range(LOW_HZ, HIGH_HZ + 1, STEP_HZ))
    score = [0.0] * len(freqs)
    for i in range(0, len(x) - n + 1, n):
        frame = x[i:i + n]
        p = [goertzel(frame, f, rate) for f in freqs]
        total = sum(p)
        if total:
            for k, v in enumerate(p):
                score[k] += v / total
    k = max(range(len(freqs)), key=score.__getitem__)
    if 0 < k < len(freqs) - 1:
        a, b, c = score[k - 1], score[k], score[k + 1]
        denom = a - 2 * b + c
        if denom:
            return freqs[k] + STEP_HZ * 0.5 * (a - c) / denom
    return float(freqs[k])


def _envelope(x: list[float], rate: float, hz: float, window_s: float) -> list[float]:
    """log10 power at hz, one value per hop."""
    w, hop = round(window_s * rate), HOP_S * rate
    return [math.log10(goertzel(x[round(i * hop):round(i * hop) + w], hz, rate) + 1e-9)
            for i in range(int((len(x) - w) / hop))]


def _runs(env: list[float], min_run_s: float) -> list[tuple[bool, float]] | None:
    """Alternating (on, seconds) runs, without the open-ended first and last
    off runs; None when the envelope doesn't split into two clear levels. A
    run shorter than min_run_s merges into its neighbors, shortest first, so
    a dip in a mark heals before anything else moves."""
    if not env:
        return None
    on_level, off_level = _levels(env)
    if on_level - off_level < MIN_SEPARATION:
        return None
    # Halfway between the levels in amplitude, not in log power. A window w long
    # ramps each edge over w, so a threshold at a fraction a of the on amplitude
    # stretches every mark and shrinks every gap by w(1 - 2a): none at a half.
    threshold = 2 * math.log10((10 ** (on_level / 2) + 10 ** (off_level / 2)) / 2)
    state, runs = False, [[False, 0]]
    for v in env:
        if (v < threshold - HYSTERESIS) if state else (v > threshold + HYSTERESIS):
            state = not state
            runs.append([state, 0])
        runs[-1][1] += 1
    min_hops = min_run_s / HOP_S
    while len(runs) > 2:
        i = min(range(1, len(runs) - 1), key=lambda k: runs[k][1])
        if runs[i][1] >= min_hops:
            break
        runs[i - 1][1] += runs[i][1] + runs[i + 1][1]
        del runs[i:i + 2]
    runs = runs[1:] if not runs[0][0] else runs
    runs = runs[:-1] if runs and not runs[-1][0] else runs
    return [(on, n * HOP_S) for on, n in runs]


def _levels(values: list[float]) -> tuple[float, float]:
    """The on and off levels: the most common value on each side of Otsu's
    split, the threshold that maximizes the variance between the two classes.
    A class's mean would sit below its level: the window's ramps at each edge
    fill much of the on class."""
    lo, hi = min(values), max(values)
    bins = 64
    width = (hi - lo) / bins or 1.0
    hist = [0] * bins
    for v in values:
        hist[min(bins - 1, int((v - lo) / width))] += 1
    centers = [lo + (k + 0.5) * width for k in range(bins)]
    total, total_sum = len(values), sum(h * c for h, c in zip(hist, centers))
    best, split, count, acc = -1.0, 0, 0, 0.0
    for k in range(bins - 1):
        count += hist[k]
        acc += hist[k] * centers[k]
        if count == 0 or count == total:
            continue
        m0, m1 = acc / count, (total_sum - acc) / (total - count)
        between = count * (total - count) * (m0 - m1) ** 2
        if between > best:
            best, split = between, k
    if best < 0:
        return lo, lo
    off = max(range(split + 1), key=hist.__getitem__)
    on = max(range(split + 1, bins), key=hist.__getitem__)
    return centers[on], centers[off]


def _fit_unit(marks: list[float], gaps: list[float]) -> tuple[float, float]:
    """The dot length that best explains the durations, and the mean
    |log error| of that explanation. Gaps longer than a word space count as one."""
    def error(unit: float) -> float:
        e = sum(min(abs(math.log(d / (k * unit))) for k in (1, 3)) for d in marks)
        e += sum(min(abs(math.log(min(d, 7 * unit) / (k * unit))) for k in (1, 3, 7)) for d in gaps)
        return e / (len(marks) + len(gaps))
    lo, hi = UNIT_RANGE_S
    units = [u for u in (lo * 1.01 ** k for k in range(int(math.log(hi / lo) / math.log(1.01)) + 1))
             if sum(d < 2 * u for d in gaps) >= MIN_INSIDE_GAPS * len(gaps)]
    if not units:
        return hi, math.inf
    unit = min(units, key=error)
    return unit, error(unit)


def _read(runs: list[tuple[bool, float]], unit: float) -> str:
    text, symbol = [], ""
    for on, d in runs:
        if on:
            symbol += "." if d < 2 * unit else "-"
            continue
        if d < 2 * unit:
            continue
        text.append(MORSE.get(symbol, UNKNOWN))
        symbol = ""
        if d >= 5 * unit:
            text.append(" ")
    if symbol:
        text.append(MORSE.get(symbol, UNKNOWN))
    return "".join(text).strip()
