"""Audio as the decoders take it, and the DSP they share. Audio arrives as
16-bit signed mono PCM, as scout.sdr.fm_audio makes it."""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from operator import sub


@dataclass(frozen=True)
class Audio:
    samples: array          # typecode "h": 16-bit signed mono PCM
    rate: int               # samples per second, typically 16 000 or 24 000


def decimate(samples: Sequence[int], factor: int) -> list[float]:
    """Lowpasses with a 3-stage CIC (cascaded boxcars of `factor` samples) and
    keeps every factor-th sample. The integrators run in C through accumulate()
    and the combs run at the low rate. The CIC nulls land on every multiple of
    the new rate, where aliases would fold back to DC."""
    stages = 3
    y = samples
    for _ in range(stages):
        y = accumulate(y, initial=0)
    y = list(y)[::factor]
    for _ in range(stages):
        y = list(map(sub, y[1:], y[:-1]))
    gain = factor ** stages
    return [v / gain for v in y]


def goertzel(frame: Sequence[float], hz: float, rate: float) -> float:
    """|X(hz)|², the power of one frequency in the frame's DFT. A sinusoid of
    amplitude A that fills the frame gives (A·len(frame)/2)²."""
    c = 2 * math.cos(2 * math.pi * hz / rate)
    s1 = s2 = 0.0
    for v in frame:
        s1, s2 = v + c * s1 - s2, s1
    return s1 * s1 + s2 * s2 - c * s1 * s2
