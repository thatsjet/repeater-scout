"""Synthetic receiver audio for the idconfirm tests: tones, CW, noise and a
voice-like signal. Every signal is a list of floats in 16-bit PCM units;
pcm() turns their sum into Audio."""

from __future__ import annotations

import math
import random
import sys
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.idconfirm.audio import Audio  # noqa: E402

MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.", "/": "-..-.",
}


def pcm(*signals: list[float], rate: int) -> Audio:
    n = max(len(s) for s in signals)
    total = [0.0] * n
    for s in signals:
        for i, v in enumerate(s):
            total[i] += v
    return Audio(array("h", (max(-32768, min(32767, round(v))) for v in total)), rate)


def write_wav(audio: Audio, path: Path) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(audio.rate)
        w.writeframes(audio.samples.tobytes())


def tone(hz: float, seconds: float, rate: int, amp: float, phase: float = 0.0) -> list[float]:
    w = 2 * math.pi * hz / rate
    return [amp * math.sin(w * i + phase) for i in range(round(seconds * rate))]


def noise(seconds: float, rate: int, rms: float, rng: random.Random) -> list[float]:
    return [rng.gauss(0.0, rms) for _ in range(round(seconds * rate))]


def silence(seconds: float, rate: int) -> list[float]:
    return [0.0] * round(seconds * rate)


def voice(seconds: float, rate: int, rms: float, rng: random.Random, pitch_hz: float = 120.0,
          glide: float = 0.15, highpass: bool = False) -> list[float]:
    """A voice-like signal: syllables of a glottal pulse train with a gliding
    pitch, shaped by three formant resonators, with pauses between. glide is
    how far the pitch may wander within a syllable, as a fraction.

    Unfiltered, its pitch and low harmonics land in the CTCSS band: the worst
    case. highpass=True applies a 4th-order 300 Hz high-pass, as a repeater's
    transmit audio does to keep voice off its tone."""
    fs = 8000
    out: list[float] = []
    while len(out) < seconds * fs:
        n = int(rng.uniform(0.12, 0.35) * fs)
        p0 = pitch_hz * rng.uniform(1 - glide, 1 + glide)
        p1 = p0 * rng.uniform(1 - glide, 1 + glide)
        coeffs = []
        for f, bw in ((rng.uniform(300, 800), 90), (rng.uniform(900, 2300), 110), (2500 + rng.uniform(-200, 200), 150)):
            r = math.exp(-math.pi * bw / fs)
            coeffs.append((2 * r * math.cos(2 * math.pi * f / fs), -r * r))
        phase, tilt = 1.0, 0.0
        state = [[0.0, 0.0] for _ in coeffs]
        for i in range(n):
            pitch = p0 + (p1 - p0) * i / n
            phase += pitch / fs
            pulse = 1.0 if phase >= 1.0 else 0.0
            phase -= pulse
            tilt = pulse + 0.9 * tilt + rng.gauss(0.0, 0.02)
            v = tilt
            for k, (a1, a2) in enumerate(coeffs):
                y1, y2 = state[k]
                y = v + a1 * y1 + a2 * y2
                state[k] = [y, y1]
                v = y
            out.append(v * math.sin(math.pi * i / n) ** 0.5)
        pause = rng.uniform(0.3, 0.6) if rng.random() < 0.2 else rng.uniform(0.04, 0.2)
        out.extend([0.0] * int(pause * fs))
    out = out[:int(seconds * fs)] + [0.0]
    if highpass:
        out = _highpass_300(_highpass_300(out, fs), fs)
    scale = rms / math.sqrt(sum(v * v for v in out) / len(out))
    out = [v * scale for v in out]
    # Linear interpolation up to the receiver's rate: fine for a voice-band test signal.
    step = fs / rate
    return [out[j] + (out[j + 1] - out[j]) * (i * step - j)
            for i in range(round(seconds * rate)) if (j := int(i * step)) < len(out) - 1]


def _highpass_300(x: list[float], fs: int) -> list[float]:
    """2nd-order Butterworth high-pass at 300 Hz (RBJ cookbook biquad)."""
    w = 2 * math.pi * 300 / fs
    alpha = math.sin(w) / math.sqrt(2)
    cw_ = math.cos(w)
    a0 = 1 + alpha
    b0, b1, b2 = (1 + cw_) / 2 / a0, -(1 + cw_) / a0, (1 + cw_) / 2 / a0
    a1, a2 = -2 * cw_ / a0, (1 - alpha) / a0
    out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
    for v in x:
        y = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        out.append(y)
        x1, x2, y1, y2 = v, x1, y, y1
    return out


def cw(text: str, wpm: float, hz: float, rate: int, amp: float, rng: random.Random,
       jitter: float = 0.0, lead_s: float = 0.5, tail_s: float = 0.5) -> list[float]:
    """Keys a tone with `text` in Morse at `wpm` (PARIS timing). Each element
    and gap is stretched or shrunk by up to ±jitter, as a fraction. Edges are
    shaped over 4 ms the way a keyer's are."""
    unit = 1.2 / wpm
    timeline: list[tuple[bool, float]] = [(False, lead_s)]
    for w, word in enumerate(text.split()):
        if w:
            timeline.append((False, 7 * unit))
        for c, char in enumerate(word):
            if c:
                timeline.append((False, 3 * unit))
            for e, element in enumerate(MORSE[char]):
                if e:
                    timeline.append((False, unit))
                timeline.append((True, unit if element == "." else 3 * unit))
    timeline.append((False, tail_s))
    out: list[float] = []
    w = 2 * math.pi * hz / rate
    edge = int(0.004 * rate)
    for i, (on, dur) in enumerate(timeline):
        if 0 < i < len(timeline) - 1:
            dur *= 1 + rng.uniform(-jitter, jitter)
        n = round(dur * rate)
        if not on:
            out.extend([0.0] * n)
            continue
        start = len(out)
        for k in range(n):
            ramp = min(1.0, k / edge, (n - 1 - k) / edge)
            out.append(amp * ramp * math.sin(w * (start + k)))
    return out
