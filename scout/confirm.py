"""The confirmer: what one listen to one channel proves.

From the listen's IQ it makes FM audio and runs the CTCSS decoder, the CW
decoder and, when no CW callsign was read, whisper on any speech. For
listings that are D-STAR repeaters it also cuts the narrower D-STAR channel
and looks for headers. The callsigns and tone it found go through
scout.idconfirm.match, and only a confirmed listing comes back: an ambiguous
or frequency-only hearing confirms nothing. A listing whose ID matched but
whose output carried a tone it doesn't list is confirmed with its tone
blocked, so no tone is written for it.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from scout.idconfirm import callsign as callsign_module
from scout.idconfirm import ctcss, cw
from scout.idconfirm.audio import Audio
from scout.idconfirm.match import confirm
from scout.idconfirm.voice import Whisper, WhisperFailed, WhisperUnavailable, transcribe

log = logging.getLogger(__name__)
AUDIO_RATE = 16_000


@dataclass(frozen=True)
class Clip:
    """One listen: the raw IQ around one channel."""
    iq: object               # complex samples, as scout.sdr.iq_from_u8 returns
    sample_rate: int
    center_hz: int
    freq_hz: int


@dataclass(frozen=True)
class Confirmation:
    listing_id: int
    method: str              # cw, voice, ctcss or dstar
    value: str               # the callsign or tone heard
    tone_ok: bool = True     # False when the ID matched but the output's tone disagreed with the listing


# (one listen's IQ, the listings on that frequency) -> what it confirmed
Confirmer = Callable[[Clip, list], Awaitable[list[Confirmation]]]


def _is_dstar(listing) -> bool:
    return listing.icom_mode == "DV" or "DSTAR" in listing.modes.upper().split()


def analyse(clip: Clip, candidates: list, whisper: Whisper | None) -> list[Confirmation]:
    """The work, in a worker thread: decoders, whisper and matching."""
    from scout.dstar import find_headers, match_dstar
    from scout.sdr import DSTAR_AUDIO_RATE, dstar_audio, fm_audio
    found: list[Confirmation] = []
    dstar = [x for x in candidates if _is_dstar(x)]
    if dstar:
        narrow = dstar_audio(clip.iq, clip.sample_rate, clip.center_hz, clip.freq_hz)
        for header in find_headers(narrow, DSTAR_AUDIO_RATE):
            hit = match_dstar(header, dstar)
            if hit is not None and hit.id not in {c.listing_id for c in found}:
                found.append(Confirmation(hit.id, "dstar", header.rpt1.strip()))
    pcm = fm_audio(clip.iq, clip.sample_rate, clip.center_hz, clip.freq_hz, AUDIO_RATE)
    audio = Audio(array("h", pcm), AUDIO_RATE)
    tone = ctcss.detect(audio)
    calls: list[str] = []
    method = None
    keyed = cw.decode(audio)
    if keyed is not None:
        calls = callsign_module.extract(keyed)
        method = "cw" if calls else None
    if not calls and whisper is not None:
        try:
            calls = callsign_module.extract(_transcribe(pcm, whisper))
            method = "voice" if calls else None
        except (WhisperUnavailable, WhisperFailed) as e:
            log.debug("no voice ID: %s", e)
    match = confirm(clip.freq_hz, candidates, calls, tone)
    if match is not None and match.listing.id not in {c.listing_id for c in found}:
        if match.by_callsign:
            value = next((c for c in calls if callsign_module.base(c) == callsign_module.base(match.listing.callsign)),
                         calls[0])
            found.append(Confirmation(match.listing.id, method, value, tone_ok=match.tone_ok))
        else:
            found.append(Confirmation(match.listing.id, "ctcss", f"{tone:.1f}", tone_ok=match.tone_ok))
    return found


def _transcribe(pcm: bytes, whisper: Whisper) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "listen.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(AUDIO_RATE)
            w.writeframes(pcm)
        return transcribe(path, whisper)


def build(cfg) -> Confirmer:
    """The async confirmer the listener calls: (clip, candidates) -> [Confirmation]."""
    whisper = Whisper(binary=Path(cfg.paths.whisper_cli), model=Path(cfg.paths.whisper_model))

    async def confirmer(clip: Clip, candidates: list) -> list[Confirmation]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, analyse, clip, candidates, whisper)
    return confirmer
