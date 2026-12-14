"""CTCSS: the subaudible tone on a repeater's output (ISC-17).

The audio is decimated to about 1 kHz and cut into 1 s frames, and a Goertzel
filter measures all 50 standard tones in each. The tone with the most power
summed over the frames is reported when all of these hold:

  - it carries a fair share of the band's power, and twice any other tone's;
  - it is the strongest tone in at least half the frames;
  - its measured frequency is within 1 Hz of the standard tone;
  - it is a spectral line: 1.5 Hz either side of its peak, the power falls
    below a quarter of the peak (a steady sinusoid falls to 0.045).

Voice fails the last test. Its pitch harmonics glide from syllable to syllable
and its syllables start and stop, which spreads their power over several Hz,
even for a speaker whose pitch sits on a standard tone.
"""

from __future__ import annotations

from dataclasses import dataclass

from scout.idconfirm.audio import Audio, decimate, goertzel

# The 50 tones of the EIA list as Icom radios offer them, in Hz.
TONES = (67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2,
         110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2,
         165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5,
         206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1)

FRAME_S = 1.0          # resolves the closest pair, 67.0 and 69.3 Hz: the neighbor sits 19 dB down
MIN_FRAMES = 2
MIN_SHARE = 0.02       # of the band's power; white noise's strongest tone held under 0.01 in tests
MIN_CLEARANCE = 2.0    # over the next strongest tone, so two tones heard at once give no tone
MIN_VOTES = 0.5        # share of frames in which the tone is the strongest
MAX_OFFSET_HZ = 1.0    # measured frequency vs. the standard tone (ISC-17's tolerance)
SIDE_HZ = 1.5
MAX_SIDE = 0.25        # side power over peak power, for a spectral line


@dataclass(frozen=True)
class Ctcss:
    tone: float            # the standard tone, such as 100.0
    hz: float              # the frequency measured, such as 100.04
    confidence: float      # share of the 1 s frames in which this tone was the strongest, 0.5 to 1


def detect(audio: Audio) -> Ctcss | None:
    """The CTCSS tone in the audio, or None when there's no tone, or less than
    2 s of sound to tell."""
    factor = max(1, round(audio.rate / 1000))
    rate = audio.rate / factor
    x = decimate(audio.samples, factor)
    n = round(FRAME_S * rate)
    frames = []
    for i in range(0, len(x) - n + 1, n):
        mean = sum(x[i:i + n]) / n
        frame = [v - mean for v in x[i:i + n]]
        if any(frame):
            frames.append(frame)
    if len(frames) < MIN_FRAMES:
        return None

    powers = [[goertzel(f, t, rate) for t in TONES] for f in frames]
    summed = [sum(column) for column in zip(*powers)]
    best, second = sorted(range(len(TONES)), key=summed.__getitem__, reverse=True)[:2]
    energy = sum(v * v for f in frames for v in f)
    confidence = sum(max(range(len(TONES)), key=p.__getitem__) == best for p in powers) / len(frames)
    if (2 * summed[best] / (n * energy) < MIN_SHARE or summed[best] < MIN_CLEARANCE * summed[second]
            or confidence < MIN_VOTES):
        return None

    tone = TONES[best]
    hz = _peak(frames, tone, rate)
    if abs(hz - tone) > MAX_OFFSET_HZ:
        return None
    peak = sum(goertzel(f, hz, rate) for f in frames)
    side = max(sum(goertzel(f, hz + d, rate) for f in frames) for d in (-SIDE_HZ, SIDE_HZ))
    if side > MAX_SIDE * peak:
        return None
    return Ctcss(tone, round(hz, 2), round(confidence, 2))


def _peak(frames: list[list[float]], tone: float, rate: float) -> float:
    """Where the frames' summed power peaks within 1.5 Hz of the standard
    tone: scanned 0.1 Hz apart, then interpolated with a parabola."""
    offsets = [k / 10 for k in range(-15, 16)]
    power = [sum(goertzel(f, tone + d, rate) for f in frames) for d in offsets]
    i = max(range(1, len(power) - 1), key=power.__getitem__)
    a, b, c = power[i - 1], power[i], power[i + 1]
    denom = a - 2 * b + c
    shift = 0.5 * (a - c) / denom if denom else 0.0
    return tone + offsets[i] + 0.1 * shift
