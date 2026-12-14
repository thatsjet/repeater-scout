"""Voice IDs (ISC-16): transcribes a WAV file with whisper.cpp's whisper-cli.

tiny.en with 3 threads is the default: on the scout it transcribed a 30 s
clip in 3.8 s and left a core for the SDR (ISA Decisions, 2026-12-13).
Whisper always encodes a 30 s window, so a short ID costs about as much.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

WHISPER_DIR = Path.home() / "whisper.cpp"

# Whisper's notes for sounds that aren't words: [BLANK_AUDIO], (static), *beep*.
_NON_SPEECH = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*")


class WhisperUnavailable(Exception):
    """whisper-cli or its model isn't where the config says."""


class WhisperFailed(Exception):
    """whisper-cli ran but didn't produce a transcript."""


@dataclass(frozen=True)
class Whisper:
    binary: Path = WHISPER_DIR / "build" / "bin" / "whisper-cli"
    model: Path = WHISPER_DIR / "models" / "ggml-tiny.en.bin"
    threads: int = 3
    timeout_s: float = 60.0

    def command(self, wav: Path) -> list[str]:
        return [str(self.binary), "-m", str(self.model), "-t", str(self.threads), "-nt", "-l", "en",
                "-f", str(wav)]


def transcribe(wav: Path, whisper: Whisper = Whisper()) -> str:
    """What whisper heard in the WAV file, as one line; "" for no speech."""
    if not (whisper.binary.is_file() and os.access(whisper.binary, os.X_OK)):
        raise WhisperUnavailable(f"no whisper-cli at {whisper.binary}: build whisper.cpp there, "
                                 "or point Whisper.binary at it")
    if not whisper.model.is_file():
        raise WhisperUnavailable(f"no whisper model at {whisper.model}: download it with whisper.cpp's "
                                 "models/download-ggml-model.sh, or point Whisper.model at one")
    try:
        done = subprocess.run(whisper.command(wav), capture_output=True, text=True,
                              timeout=whisper.timeout_s)
    except subprocess.TimeoutExpired:
        raise WhisperFailed(f"whisper-cli took over {whisper.timeout_s:g} s on {wav.name}") from None
    if done.returncode != 0:
        tail = done.stderr.strip().splitlines()[-3:]
        raise WhisperFailed(f"whisper-cli exited {done.returncode} on {wav.name}: " + " | ".join(tail))
    return parse_transcript(done.stdout)


def parse_transcript(stdout: str) -> str:
    """whisper-cli -nt prints one line per segment on stdout (its logs go to
    stderr). Joins them and drops its notes for sounds that aren't words."""
    return " ".join(_NON_SPEECH.sub(" ", stdout).split())
